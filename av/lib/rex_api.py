"""Rex integration via the app's own CLI: `rex` on PATH inside a pane, else the app
bundle's binary (rex/cli.sh finds it the same way). API calls go through
`rex --autostart=false api call <method> <json>` — documented in the Rex server API —
which never starts a server that isn't running."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

_BUNDLE = (
    Path.home() / "Library/Application Support/com.superlogical.rex/RexServer"
    "/Versions/Current/Rex Server.app/Contents/MacOS/rex"
)


def binary() -> str:
    found = shutil.which("rex")
    if found:
        return found
    if _BUNDLE.is_file():
        return str(_BUNDLE)
    raise RuntimeError("rex CLI not found; open the Rex app once")


def _run(args: list[str], timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run([binary(), *args], capture_output=True, text=True, timeout=timeout)


def api_call(method: str, args: dict[str, Any] | None = None) -> Any:
    proc = _run(["--autostart=false", "api", "call", method, json.dumps(args or {})])
    if proc.returncode != 0:
        raise RuntimeError(f"rex api call {method}: {proc.stderr.strip()}")
    return json.loads(proc.stdout)


def block() -> str | None:
    return os.environ.get("REX_BLOCK")


def session() -> str | None:
    return os.environ.get("REX_SESSION")


def split_above(blk: str, label: str, cmd: list[str]) -> None:
    """A terminal split 35% above the caller's pane, focus staying put (ah's layout)."""
    proc = _run(
        ["split", "--block", blk, "--split", "above", "--ratio", "35", "--focus=false", "--label", label, "--", *cmd]
    )
    if proc.returncode != 0:
        raise RuntimeError(f"rex split: {proc.stderr.strip()}")


def _window_of(sess: str, blk: str) -> str:
    view = api_call("session.view", {"session_id": sess})
    for window in view.get("windows", []):
        if blk in window.get("blocks", []):
            return window["id"]
    raise RuntimeError(f"no tab in {sess} holds block {blk}")


def float_over(sess: str, blk: str, label: str, cmd: list[str]) -> None:
    """A floating terminal over most of the tab holding `blk`; closes when cmd exits.
    Rex runs the command through a login shell, so PATH goes along explicitly."""
    window = _window_of(sess, blk)
    api_call(
        "session.new_layer",
        {
            "session_id": sess,
            "window_id": window,
            "bounds": [0.05, 0.05, 0.9, 0.9],
            "focus": True,
            "layout": {
                "block": {
                    "flavor": "com.superlogical.terminal.shell",
                    "label": label,
                    "options": {
                        "cwd": os.getcwd(),
                        "path_prepend": os.environ.get("PATH", "").split(":"),
                        "command": cmd,
                    },
                }
            },
        },
    )
