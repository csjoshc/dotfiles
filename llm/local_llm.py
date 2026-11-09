#!/usr/bin/env python3
"""qwen-38: run the local Qwen3.8 model on llama.cpp and use it from opencode.

  qwen-38 [ARGS...]  start the server if it is down, then run `opencode mini` on it (ARGS go to opencode)
  qwen-38 up         start the server in the background and wait until it is healthy; the full TUI
                     picks it from /models as llamacpp/qwen-38 (its flags have no model option)
  qwen-38 stop       stop the server this command started
  qwen-38 status     tier, files, and whether the server answers
  qwen-38 pull       download and verify the model files for this machine
  qwen-38 plan       print the tier chosen for this machine's memory
  qwen-38 check      print one problem line per missing piece (binary, files); exit 1 if any (dt)

The model id, port and context come from the opencode provider entry in harness/managed.json, so the
server and opencode cannot disagree. Tiers and pins are in llm/models.json.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parent.parent
CONFIG = json.loads((REPO / "llm/models.json").read_text(encoding="utf-8"))
PROVIDER = json.loads((REPO / "harness/managed.json").read_text(encoding="utf-8"))["opencode"]["provider"]
ALIAS, MODEL = next(iter(PROVIDER["models"].items()))
URL = PROVIDER["settings"]["baseURL"]
PORT = urlparse(URL).port
CONTEXT = MODEL["limit"]["context"]
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "local-llm"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "local-llm"
PIDFILE = STATE / f"{ALIAS}.pid"
LOGFILE = STATE / f"{ALIAS}.log"


def memory_gb() -> float | None:
    """Unified memory on Apple silicon; the only platform bootstrap sets this up on."""
    if sys.platform != "darwin":
        return None
    return int(subprocess.check_output(["sysctl", "-n", "hw.memsize"], text=True)) / 2**30


def pick_tier(gb: float | None) -> dict | None:
    if gb is None:
        return None
    fits = [t for t in CONFIG["tiers"] if gb >= t["min_gb"]]
    return max(fits, key=lambda t: t["min_gb"], default=None)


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
               for n, m in tier["files"].items())


def download(tier: dict, name: str, meta: dict) -> None:
    dest = tier_dir(tier) / name
    part = dest.with_name(name + ".part")
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and dest.stat().st_size == meta["size"] and sha256(dest) == meta["sha256"]:
        print(f"ok       {name}")
        return
    if not (part.is_file() and part.stat().st_size == meta["size"]):
        url = f"https://huggingface.co/{tier['repo']}/resolve/{tier['revision']}/{name}"
        # -C - resumes an interrupted download from the .part file.
        subprocess.run(["curl", "-fL", "--retry", "5", "-C", "-", "-o", str(part), url], check=True)
    if sha256(part) != meta["sha256"]:
        part.unlink()
        sys.exit(f"{name}: sha256 mismatch; removed the partial file, run pull again")
    os.replace(part, dest)
    print(f"pulled   {name}")


def healthy() -> bool:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as response:
            return response.status == 200
    except (urllib.error.URLError, OSError):
        return False


def server_cmd(tier: dict) -> list[str]:
    root, sampling = tier_dir(tier), CONFIG["sampling"]
    return [
        "llama-server", "-m", str(root / tier["model"]),
        # Multi-token-prediction head: speculative decoding without a second full model.
        "--spec-type", "draft-mtp", "--spec-draft-model", str(root / tier["mtp"]),
        # The repo's agentic template; the GGUF's embedded one mangles tool calls and code whitespace.
        "--jinja", "--chat-template-file", str(root / tier["template"]),
        "--alias", ALIAS, "--host", "127.0.0.1", "--port", str(PORT),
        # One slot gives the whole context to one agent; q8_0 KV halves its memory; every layer on Metal.
        "-c", str(CONTEXT), "-np", "1", "-ngl", "99", "-fa", "on", "-ctk", "q8_0", "-ctv", "q8_0",
        "--temp", str(sampling["temp"]), "--top-p", str(sampling["top_p"]), "--top-k", str(sampling["top_k"]),
        "--min-p", str(sampling["min_p"]), "--repeat-penalty", str(sampling["repeat_penalty"]),
        # Unloads the weights after idle time, so a server left running holds no memory.
        "--sleep-idle-seconds", str(CONFIG["idle_seconds"]),
    ]


def need_tier() -> dict:
    tier = pick_tier(memory_gb())
    if not tier:
        sys.exit(f"no local model tier fits this machine (needs a Mac with at least "
                 f"{min(t['min_gb'] for t in CONFIG['tiers'])} GB)")
    return tier


def need_files() -> dict:
    tier = need_tier()
    if not present(tier):
        sys.exit("model files missing; run: qwen-38 pull")
    return tier


def up() -> None:
    if healthy():
        return
    tier = need_files()
    if not shutil.which("llama-server"):
        sys.exit("llama-server not found; brew install llama.cpp")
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


def stop() -> None:
    try:
        os.kill(int(PIDFILE.read_text()), signal.SIGTERM)
    except (FileNotFoundError, ValueError, ProcessLookupError):
        print("not running (no live pid from this command)")
    else:
        print("stopped")
    PIDFILE.unlink(missing_ok=True)


def status() -> int:
    gb, tier = memory_gb(), pick_tier(memory_gb())
    print(f"memory   {gb:.0f} GB" if gb else "memory   unknown (Mac only)")
    print(f"tier     {tier['name']}" if tier else "tier     none")
    if tier:
        print(f"files    {'present' if present(tier) else 'missing (qwen-38 pull)'}  {tier_dir(tier)}")
    print(f"binary   {shutil.which('llama-server') or 'missing (brew install llama.cpp)'}")
    print(f"server   {'up' if healthy() else 'down'}  {URL}  model={ALIAS}  context={CONTEXT}")
    return 0 if healthy() else 1


def check() -> int:
    tier, problems = pick_tier(memory_gb()), []
    if not tier:
        problems.append("DRIFT    no local model tier fits this machine")
    elif not present(tier):
        problems.append("MISSING  model files; run qwen-38 pull")
    if not shutil.which("llama-server"):
        problems.append("MISSING  llama-server; brew install llama.cpp")
    print("\n".join(problems))
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    if cmd == "plan":
        tier = need_tier()
        print(f"{tier['name']}\n{tier['repo']}@{tier['revision']}")
    elif cmd == "pull":
        tier = need_tier()
        for name, meta in tier["files"].items():
            download(tier, name, meta)
    elif cmd == "up":
        up()
    elif cmd == "stop":
        stop()
    elif cmd == "check":
        return check()
    elif cmd == "status":
        return status()
    else:
        opencode = shutil.which("opencode") or sys.exit("opencode not found")
        up()
        os.execv(opencode, [opencode, "mini", "-m", f"{PROVIDER['id']}/{ALIAS}", *argv])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
