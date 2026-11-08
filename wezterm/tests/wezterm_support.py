"""WezTerm binary lookup shared by test modules that do not need a POSIX pty."""
import os
import shutil
import subprocess
from pathlib import Path

WEZ = Path(__file__).resolve().parents[1]
WEZTERM = os.environ.get("WEZTERM_TEST_BIN") or shutil.which("wezterm") or "/Applications/WezTerm.app/Contents/MacOS/wezterm"


def show_keys(config_dir: Path, frontend: str) -> str:
    env = {k: v for k, v in os.environ.items() if not k.startswith("WEZTERM_")}
    if frontend:
        env["WEZTERM_FRONTEND"] = frontend
    run = subprocess.run([WEZTERM, "--config-file", str(config_dir / "wezterm.lua"), "show-keys"],
                         env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=60,
                         stdin=subprocess.DEVNULL)
    return run.stdout + run.stderr
