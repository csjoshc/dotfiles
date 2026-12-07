#!/usr/bin/env python3
"""qwen-38: serve the local Qwen3.8 model as an inference endpoint.

  qwen-38            start the local inference server
  qwen-38 up         start the server in the background and wait until it is healthy; the full TUI
                     picks it from /models as llamacpp/qwen-38 (its flags have no model option)
  qwen-38 stop       stop the server this command started
  qwen-38 status     tier, files, and whether the server answers
  qwen-38 pull       download and verify the model files for this machine
  qwen-38 plan       print the tier chosen for this machine's memory
  qwen-38 check      print one problem line per missing piece (binary, files); exit 1 if any (dt)
  qwen-38 install    Windows: install the pinned native PolyStrata runtime
  qwen-38 install-server  Linux/WSL fallback: install the pinned llama.cpp CUDA build (Mac uses Homebrew)
  qwen-38 connect URL    save a private Tailscale Serve endpoint and apply it to installed clients
  qwen-38 disconnect     remove the remote providers from installed clients
  qwen-38 endpoint       print the configured inference endpoint
  qwen-38 has-model      exit 0 only when this host has the model files for its hardware tier

The model id, port and context come from llm/provider.json, which harnesslib merges into the agent
renders as opencode.provider, so the server and clients cannot disagree. Tiers and pins are in llm/models.json: the Mac keeps the whole model
in unified memory, an NVIDIA box (WSL2 on Windows) lets llama.cpp spill a few expert layers to RAM, and both
run the same 128k context.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "lib"))
from qwen_endpoint import endpoint_path, read_endpoint, write_endpoint  # noqa: E402

CONFIG = json.loads((REPO / "llm/models.json").read_text(encoding="utf-8"))
PROVIDER = json.loads((REPO / "llm/provider.json").read_text(encoding="utf-8"))
ALIAS, MODEL = next(iter(PROVIDER["models"].items()))
URL = PROVIDER["settings"]["baseURL"]
PORT = urlparse(URL).port
CONTEXT = MODEL["limit"]["context"]
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "local-llm"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "local-llm"
PIDFILE = STATE / f"{ALIAS}.pid"
LOGFILE = STATE / f"{ALIAS}.log"


def nvidia_smi() -> str | None:
    # WSL puts the Windows driver's tools here, and not always on PATH.
    return shutil.which("nvidia-smi") or next((p for p in ("/usr/lib/wsl/lib/nvidia-smi",) if Path(p).is_file()), None)


def host_info() -> dict | None:
    """Host kind plus RAM and VRAM in GB; None where no tier can run (no unified memory, no NVIDIA GPU)."""
    if sys.platform == "darwin":
        return {"host": "mac", "ram": int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True)) / 2**30}
    smi = nvidia_smi()
    if sys.platform != "linux" or not smi:
        return None
    meminfo = Path("/proc/meminfo").read_text()
    ram = int(next(line.split()[1] for line in meminfo.splitlines() if line.startswith("MemTotal:"))) / 2**20
    try:
        vram = max(int(v) for v in subprocess.check_output(
            [smi, "--query-gpu=memory.total", "--format=csv,noheader,nounits"], text=True).split()) / 1024
    except (subprocess.CalledProcessError, ValueError):
        return None
    return {"host": "cuda", "ram": ram, "vram": vram}


def pick_tier(info: dict | None) -> dict | None:
    """The largest tier this host fits, merged with its model's files."""
    if not info:
        return None
    fits = [t for t in CONFIG["tiers"] if t["host"] == info["host"] and info["ram"] >= t["min_ram_gb"]
            and info.get("vram", 0) >= t.get("min_vram_gb", 0)]
    best = max(fits, key=lambda t: (t.get("min_vram_gb", 0), t["min_ram_gb"]), default=None)
    return {**CONFIG["models"][best["use"]], **best} if best else None


def needed(tier: dict) -> dict:
    return {n: tier["files"][n] for n in (tier["model"], tier.get("mtp"), tier["template"]) if n}


def tier_dir(tier: dict) -> Path:
    return DATA / tier["repo"].replace("/", "--") / tier["revision"][:12]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 22), b""):
            digest.update(chunk)
    return digest.hexdigest()


def present(tier: dict) -> bool:
    return all((tier_dir(tier) / n).is_file() and (tier_dir(tier) / n).stat().st_size == m["size"]
               for n, m in needed(tier).items())


def curl_resume(url: str, dest: Path) -> None:
    """Resumable download that survives what killed the first pull: curl exit 92 (an HTTP/2 stream reset
    after 38 minutes) and a connection that hangs after a network switch (no speed for 60 s aborts it)."""
    for attempt in range(1, 9):
        try:
            subprocess.run(["curl", "-fL", "-C", "-", "--speed-limit", "10000", "--speed-time", "60",
                            "-o", str(dest), url], check=True)
            return
        except subprocess.CalledProcessError as exc:
            print(f"curl exit {exc.returncode}; retry {attempt}/8", file=sys.stderr)
            time.sleep(5)
    sys.exit(f"download failed after 8 attempts: {url}")


def download(tier: dict, name: str, meta: dict) -> None:
    dest = tier_dir(tier) / name
    part = dest.with_name(name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == meta["size"] and sha256(dest) == meta["sha256"]:
        print(f"ok       {name}")
        return
    if not (part.is_file() and part.stat().st_size == meta["size"]):
        url = f"https://huggingface.co/{tier['repo']}/resolve/{tier['revision']}/{name}"
        curl_resume(url, part)
    if sha256(part) != meta["sha256"]:
        part.unlink()
        sys.exit(f"{name}: sha256 mismatch; removed the partial file, run pull again")
    os.replace(part, dest)
    print(f"pulled   {name}")


# An http_proxy in the environment would send the loopback probe to the proxy, so up() would start a
# second server on a port that is already taken.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def probe(base: str) -> str | None:
    """None when the endpoint answers /health with 200, else the failure reason."""
    try:
        with OPENER.open(f"{base.removesuffix('/v1')}/health", timeout=2) as response:
            return None if response.status == 200 else f"HTTP {response.status}"
    except (urllib.error.URLError, OSError) as exc:
        return str(getattr(exc, "reason", exc))


def healthy(base: str = URL) -> bool:
    return probe(base) is None


def is_windows_wsl() -> bool:
    return sys.platform == "linux" and bool(os.environ.get("WSL_INTEROP"))


def is_llama_alias() -> bool:
    return Path(sys.argv[0]).name == "qwen-38-llama"


def windows_runtime(argv: list[str]) -> int:
    try:
        script = subprocess.check_output(["wslpath", "-w", str(REPO / "llm/windows_local_llm.ps1")],
                                         text=True, timeout=10).strip()
        if argv and argv[0] in {"install", "pull", "up", "check", "has-model", "auto-up"}:
            tier = pick_tier(host_info())
            model = tier_dir(tier) / tier["model"] if tier else None
            if model and model.is_file():
                windows_model = subprocess.check_output(["wslpath", "-w", str(model)], text=True, timeout=10).strip()
                argv = [*argv, "-ModelPath", windows_model]
        timeout = 1800 if argv and argv[0] in {"install", "pull", "install-server"} else 240
        command = ["pwsh.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script]
        result = subprocess.run([*command, *argv], check=False, timeout=timeout)
        unreachable = result.returncode == 0 and argv and argv[0] in {"up", "status", "auto-up"} and not healthy()
        if unreachable and argv[0] == "auto-up":
            status = subprocess.run([*command, "status"], check=False, timeout=10, capture_output=True, text=True)
            unreachable = status.returncode == 0 and (status.stdout or "").startswith("PolyStrata up")
        if unreachable:
            print("Windows server is unreachable from WSL; check that mirrored networking is active.", file=sys.stderr)
            return 1
        return result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"Windows local model command failed: {exc}", file=sys.stderr)
        return 1


def server_dir() -> Path | None:
    pin = CONFIG["servers"].get("cuda")
    return DATA / "llama.cpp" / pin["tag"] / f"llama-{pin['tag']}" if pin and sys.platform == "linux" else None


def server_bin() -> str | None:
    """The pinned CUDA build on Linux, else llama-server from PATH (Homebrew on a Mac)."""
    pinned = server_dir() and server_dir() / "llama-server"
    return str(pinned) if pinned and pinned.is_file() else shutil.which("llama-server")


def server_cmd(tier: dict) -> list[str]:
    root, sampling = tier_dir(tier), CONFIG["sampling"]
    return [
        server_bin() or "llama-server", "-m", str(root / tier["model"]),
        # Multi-token-prediction head: speculative decoding without a second full model. A tier tight on
        # memory leaves it out: its extra GB costs more in spilled experts than it gains.
        *(["--spec-type", "draft-mtp", "--spec-draft-model", str(root / tier["mtp"])] if tier.get("mtp") else []),
        # The repo's agentic template; the GGUF's embedded one mangles tool calls and code whitespace.
        "--jinja", "--chat-template-file", str(root / tier["template"]),
        "--alias", ALIAS, "--host", "127.0.0.1", "--port", str(PORT),
        # One slot gives the whole context to one agent; q8_0 KV halves its memory (1.6 GiB at 128k, so
        # keeping it in VRAM is cheap); the tier's args place the weights.
        "-c", str(CONTEXT), "-np", "1", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0", *tier["args"],
        "--temp", str(sampling["temp"]), "--top-p", str(sampling["top_p"]), "--top-k", str(sampling["top_k"]),
        "--min-p", str(sampling["min_p"]), "--repeat-penalty", str(sampling["repeat_penalty"]),
        # Unloads the weights after idle time, so a server left running holds no memory.
        "--sleep-idle-seconds", str(CONFIG["idle_seconds"]),
    ]


def need_tier() -> dict:
    tier = pick_tier(host_info())
    if not tier:
        sys.exit("no local model tier fits this machine (a Mac with 24 GB, or Linux/WSL with an NVIDIA GPU of "
                 "12 GB VRAM and 24 GB RAM)")
    return tier


def need_files() -> dict:
    tier = need_tier()
    if not present(tier):
        sys.exit("model files missing; run: qwen-38 pull")
    return tier


def install_server() -> None:
    pin = CONFIG["servers"]["cuda"]
    if sys.platform != "linux":
        sys.exit("install-server is for Linux/WSL; on a Mac: brew install llama.cpp")
    if not nvidia_smi():
        sys.exit("no nvidia-smi: in WSL, install the NVIDIA Windows driver; there is no Linux driver to add")
    root = DATA / "llama.cpp" / pin["tag"]
    if (root / f"llama-{pin['tag']}" / "llama-server").is_file():
        return print("ok       llama-server " + pin["tag"])
    root.mkdir(parents=True, exist_ok=True)
    for name, meta in pin["assets"].items():
        archive = root / name
        url = f"https://github.com/ggml-org/llama.cpp/releases/download/{pin['tag']}/{name}"
        curl_resume(url, archive)
        if sha256(archive) != meta["sha256"]:
            archive.unlink()
            sys.exit(f"{name}: sha256 mismatch; removed it, run install-server again")
        with tarfile.open(archive) as tar:
            tar.extractall(root, filter="data")
    # The CUDA runtime libraries sit beside the binaries, where their $ORIGIN rpath finds them.
    for lib in root.glob("cudart-*/*"):
        shutil.copy2(lib, root / f"llama-{pin['tag']}" / lib.name)
    print("installed llama-server " + pin["tag"])


def up() -> None:
    if healthy():
        return
    tier = need_files()
    if not server_bin():
        sys.exit("llama-server not found; run: qwen-38 install-server (Linux) or brew install llama.cpp (Mac)")
    STATE.mkdir(parents=True, exist_ok=True)
    with LOGFILE.open("ab") as log:
        proc = subprocess.Popen(server_cmd(tier), stdout=log, stderr=log, stdin=subprocess.DEVNULL,
                                start_new_session=True)
    PIDFILE.write_text(str(proc.pid))
    print(f"starting llama-server (pid {proc.pid}, log {LOGFILE})", file=sys.stderr)
    # The weights are mmapped, so a cold start can take a minute.
    for _ in range(180):
        if proc.poll() is not None:
            sys.exit(f"llama-server exited with {proc.returncode}; see {LOGFILE}")
        if healthy():
            return
        time.sleep(1)
    sys.exit(f"llama-server not healthy after 180 s; see {LOGFILE}")


def is_ours(pid: int) -> bool:
    """A pidfile outlives a reboot, and its pid may now be someone else's process."""
    out = subprocess.run(["ps", "-p", str(pid), "-o", "comm="], capture_output=True, text=True, check=False)
    return "llama-server" in out.stdout


def stop() -> None:
    try:
        pid = int(PIDFILE.read_text())
        if not is_ours(pid):
            raise ProcessLookupError
        os.kill(pid, signal.SIGTERM)
    except (FileNotFoundError, ValueError, ProcessLookupError):
        print("not running (no live pid from this command)")
    else:
        print("stopped")
    PIDFILE.unlink(missing_ok=True)


def status() -> int:
    try:
        endpoint = read_endpoint(Path.home(), URL)
    except ValueError as exc:
        return print(exc, file=sys.stderr) or 1
    if endpoint != URL:
        reason = probe(endpoint)
        detail = "" if reason is None else f"  ({reason})"
        print(f"server   {'up' if reason is None else 'down'}  {endpoint}  model={ALIAS}{detail}")
        return 0 if reason is None else 1
    info = host_info()
    tier = pick_tier(info)
    print("host     " + (" ".join(f"{k}={v:.0f}" if k != "host" else v for k, v in info.items())
                         if info else "unsupported (needs a Mac or Linux with an NVIDIA GPU)"))
    print(f"tier     {tier['name']}" if tier else "tier     none")
    if tier:
        print(f"files    {'present' if present(tier) else 'missing (qwen-38 pull)'}  {tier_dir(tier)}")
    print(f"binary   {server_bin() or 'missing (qwen-38 install-server, or brew install llama.cpp)'}")
    print(f"server   {'up' if healthy() else 'down'}  {URL}  model={ALIAS}  context={CONTEXT}")
    return 0 if healthy() else 1


def check() -> int:
    tier, problems = pick_tier(host_info()), []
    if not tier:
        problems.append("DRIFT    no local model tier fits this machine")
    elif not present(tier):
        problems.append("MISSING  model files; run qwen-38 pull")
    if not server_bin():
        problems.append("MISSING  llama-server; qwen-38 install-server (Linux) or brew install llama.cpp (Mac)")
    print("\n".join(problems))
    return 1 if problems else 0


def has_model() -> bool:
    tier = pick_tier(host_info())
    return bool(tier and present(tier))


def apply_endpoint(path: Path) -> int:
    # The endpoint record is llm's and the render is harness's; no smaller seam exists.
    # Installed name, not a checkout path: the record is the home endpoint's, linked in at bootstrap.
    try:
        env = {**os.environ, "PATH": str(Path.home() / ".local/bin") + os.pathsep + os.environ.get("PATH", "")}
        result = subprocess.run(["harness-apply", "codex.provider", "opencode.provider", "omp.provider"],
                                check=False, timeout=30, env=env)
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"endpoint selection changed at {path}; provider apply failed: {exc}", file=sys.stderr)
        return 1
    if result.returncode:
        print(f"endpoint selection changed at {path}; rerun dt up harness after resolving the apply errors", file=sys.stderr)
    return result.returncode


def connect(url: str) -> int:
    try:
        path = write_endpoint(Path.home(), url)
    except (OSError, ValueError) as exc:
        return print(f"cannot save endpoint: {exc}", file=sys.stderr) or 1
    endpoint = read_endpoint(Path.home(), URL)
    print(f"saved    {endpoint}")
    if (reason := probe(endpoint)) is not None:
        print(f"warning  {endpoint} did not answer /health ({reason}); "
              "check `tailscale serve status` on the host", file=sys.stderr)
    return apply_endpoint(path)


def disconnect() -> int:
    path = endpoint_path(Path.home())
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        return print(f"cannot remove endpoint: {exc}", file=sys.stderr) or 1
    print(f"removed remote endpoint; local provider remains {URL}")
    return apply_endpoint(path)


def main(argv: list[str]) -> int:
    windows_commands = {"", "up", "stop", "status", "install", "pull", "plan", "check", "has-model", "auto-up",
                       "install-server"}
    delegate = is_windows_wsl() and not is_llama_alias() and (not argv or argv[0] in windows_commands)
    if delegate and argv and argv[0] in {"status", "auto-up"}:
        try:
            delegate = read_endpoint(Path.home(), URL) == URL
        except ValueError:
            pass
    if delegate:
        if argv and argv[0] == "install-server":
            argv = ["install"]
        return windows_runtime(argv or ["up"])
    if (is_windows_wsl() and is_llama_alias() and argv
            and argv[0] in {"up", "status", "auto-up"}):
        result = windows_runtime(["fallback-check", argv[0]])
        if result:
            return result
    cmd = argv[0] if argv else ""
    if cmd == "model-path" and len(argv) == 1:
        tier = need_tier()
        model = tier_dir(tier) / tier["model"]
        if not model.is_file():
            return print("model file missing; run qwen-38-llama pull", file=sys.stderr) or 1
        print(model)
        return 0
    if cmd == "plan":
        tier = need_tier()
        print(f"{tier['name']}\n{tier['repo']}@{tier['revision']}")
    elif cmd == "pull":
        tier = need_tier()
        for name, meta in needed(tier).items():
            download(tier, name, meta)
    elif cmd == "up":
        up()
    elif cmd == "stop":
        stop()
    elif cmd == "install-server":
        install_server()
    elif cmd == "check":
        return check()
    elif cmd == "has-model":
        return 0 if has_model() else 1
    elif cmd == "endpoint":
        try:
            print(read_endpoint(Path.home(), URL))
        except ValueError as exc:
            return print(exc, file=sys.stderr) or 1
    elif cmd == "connect" and len(argv) == 2:
        return connect(argv[1])
    elif cmd == "disconnect" and len(argv) == 1:
        return disconnect()
    elif cmd == "auto-up" and len(argv) == 1:
        if has_model():
            up()
    elif cmd == "status":
        return status()
    else:
        if cmd not in ("", "up") or len(argv) > 1:
            return print("usage: qwen-38 [up|stop|status|install|pull|plan|check|has-model|connect URL|disconnect|endpoint]",
                         file=sys.stderr) or 2
        up()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
