#!/usr/bin/env python3
"""qwen-40: serve an abliterated Qwen4 model as a private inference endpoint.

  qwen-40            start the pinned native Windows server
  qwen-40 up         start the server and wait until it is healthy
  qwen-40 stop       stop the server this command started
  qwen-40 status     pin, shard files and endpoint health
  qwen-40 pull       download and verify both GGUF shards
  qwen-40 plan       print the pinned model, engine and endpoint
  qwen-40 check      print one problem line per missing piece; exit 1 if any
  qwen-40 install    install the pinned PolyStrata runtime on Windows
  qwen-40 endpoint   print the configured endpoint

Pins live in llm/qwen40.json. Nothing here reads llm/models.json or llm/provider.json, so
qwen-38 and its clients keep working while this endpoint runs on its own port.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PIN = json.loads((REPO / "llm/qwen40.json").read_text(encoding="utf-8"))
ALIAS = PIN["alias"]
PORT = PIN["port"]
CONTEXT = PIN["context"]
URL = f"http://127.0.0.1:{PORT}/v1"
MODEL = PIN["model"]
ENGINE = PIN["engine"]
DATA = Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "local-llm" / "qwen40"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "local-llm" / "qwen40"
SHARD_DIR = Path("models") / f"{MODEL['repo'].replace('/', '--')}@{MODEL['revision'][:12]}"


def windows_data_root() -> Path:
    cmd = Path("/mnt/c/Windows/System32/cmd.exe")
    raw = subprocess.check_output([str(cmd), "/c", "echo %LOCALAPPDATA%"], text=True, timeout=10).strip()
    return Path(subprocess.check_output(["wslpath", "-u", raw], text=True, timeout=10).strip())


def model_dir() -> Path:
    # The engine is a native Windows CUDA program. Keep its weights on NTFS so it never has to
    # hash or stream 27 GB through the WSL UNC mount at startup.
    root = windows_data_root() if Path("/mnt/c/Windows/System32/cmd.exe").is_file() else DATA
    return root / "local-llm" / "qwen40" / SHARD_DIR
# A proxy in the environment would send the loopback probe through the proxy.
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 22), b""):
            digest.update(chunk)
    return digest.hexdigest()


def present() -> bool:
    root = model_dir()
    return all(
        (root / shard["name"]).is_file()
        and (root / shard["name"]).stat().st_size == shard["size"]
        and sha256(root / shard["name"]) == shard["sha256"]
        for shard in MODEL["shards"]
    )


def curl_resume(url: str, dest: Path) -> None:
    for attempt in range(1, 9):
        try:
            subprocess.run(["curl", "-fL", "-C", "-", "--speed-limit", "10000", "--speed-time", "60",
                            "-o", str(dest), url], check=True)
            return
        except subprocess.CalledProcessError as exc:
            print(f"curl exit {exc.returncode}; retry {attempt}/8", file=sys.stderr)
            time.sleep(5)
    sys.exit(f"download failed after 8 attempts: {url}")


def pull() -> None:
    root = model_dir()
    root.mkdir(parents=True, exist_ok=True)
    for shard in MODEL["shards"]:
        dest, part = root / shard["name"], root / (shard["name"] + ".part")
        if dest.is_file() and dest.stat().st_size == shard["size"] and sha256(dest) == shard["sha256"]:
            print(f"ok       {shard['name']}")
            continue
        if not (part.is_file() and part.stat().st_size == shard["size"]):
            url = f"https://huggingface.co/{MODEL['repo']}/resolve/{MODEL['revision']}/{shard['name']}"
            curl_resume(url, part)
        if sha256(part) != shard["sha256"]:
            part.unlink()
            sys.exit(f"{shard['name']}: sha256 mismatch; removed the partial file, run pull again")
        os.replace(part, dest)
        print(f"pulled   {shard['name']}")


def probe(base: str = URL) -> str | None:
    """None when /health answers 200, else the failure reason."""
    try:
        with OPENER.open(f"{base.removesuffix('/v1')}/health", timeout=2) as response:
            return None if response.status == 200 else f"HTTP {response.status}"
    except (urllib.error.URLError, OSError) as exc:
        return str(getattr(exc, "reason", exc))


def windows_powershell() -> str:
    found = shutil.which("pwsh.exe")
    if found:
        return found
    installed = Path("/mnt/c/Program Files/PowerShell/7/pwsh.exe")
    if installed.is_file():
        return str(installed)
    sys.exit("pwsh.exe not found: install PowerShell 7 on Windows")


def windows(argv: list[str]) -> int:
    try:
        script = subprocess.check_output(["wslpath", "-w", str(REPO / "llm/windows_qwen40.ps1")],
                                         text=True, timeout=10).strip()
        source_dir = subprocess.check_output(["wslpath", "-w", str(model_dir())], text=True, timeout=10).strip()
        command = [windows_powershell(), "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                   *argv, "-SourceDir", source_dir]
        timeout = 3600 if argv and argv[0] == "install" else 240
        result = subprocess.run(command, check=False, timeout=timeout)
        if argv and argv[0] in {"up", "status"} and result.returncode == 0 and probe() is not None:
            print("qwen-40 is unreachable from WSL; check mirrored networking", file=sys.stderr)
            return 1
        return result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"qwen-40 Windows command failed: {exc}", file=sys.stderr)
        return 1


def is_windows_wsl() -> bool:
    # Some WSL sessions expose the interop sockets but never export WSL_INTEROP.
    return sys.platform == "linux" and (bool(os.environ.get("WSL_INTEROP"))
                                        or any(Path("/run/WSL").glob("*_interop")))


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else "up"
    if cmd == "endpoint":
        print(URL)
        return 0
    if not is_windows_wsl():
        return print("qwen-40 runs on Windows through WSL", file=sys.stderr) or 1
    if cmd == "pull":
        if not present():
            pull()
        else:
            print("shards present")
        return 0
    if cmd not in {"install", "up", "stop", "status", "check", "plan"}:
        return print("usage: qwen-40 [up|stop|status|pull|plan|check|install|endpoint]", file=sys.stderr) or 2
    return windows([cmd])


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
