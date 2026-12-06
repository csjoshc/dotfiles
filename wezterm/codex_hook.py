"""Codex PermissionRequest hook on Mac: flag the pane waiting, only from a proven foreground non-daemon TUI.

Codex runs hooks in its shared background server unless the TUI was started with --no-daemon, and that
server's WEZTERM_PANE and ITERM_SESSION_ID name the pane it started in, not the pane that asks.
wsl/codex_notify.py holds the same rule for tmux on WSL.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / "wsl"))
sys.path.insert(0, str(ROOT.parent / "herdr"))
import procinfo  # noqa: E402 - isolated hook entry point
from codex_notify import local_mode  # noqa: E402
from program_clone_lease import process  # noqa: E402

LIMIT = 4 * 1024 * 1024


def owned(pid: int) -> bool:
    """Whether `pid` descends from a local-mode Codex TUI that holds the foreground of its own terminal."""
    leader = tty = None
    for _ in range(32):
        if pid <= 1:
            return False
        fields = process(pid)
        if leader is None and fields.tty != "0":
            leader, tty = fields.tpgid, fields.tty
        if pid == leader:
            return fields.tty == tty and local_mode(procinfo.argv(pid))
        pid = fields.ppid
    return False


def handle(payload: bytes) -> None:
    try:
        event = json.loads(payload) if len(payload) <= LIMIT else None
        if isinstance(event, dict) and event.get("hook_event_name") == "PermissionRequest" and owned(os.getpid()):
            # The installed router, so a tmux pane reaches the tmux backend, not the GUI one. By absolute path:
            # a Codex hook's PATH may lack ~/.local/bin, and a missing link is the OSError no-op below.
            subprocess.run([str(Path.home() / ".local/bin/wezterm-notify"), "waiting"], stdin=subprocess.DEVNULL,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False, timeout=3)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError):
        pass  # Optional status must never block a permission request or answer it.


if __name__ == "__main__":
    handle(sys.stdin.buffer.read(LIMIT + 1))
