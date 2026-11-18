"""codex delivery: `codex queue` files a message in a thread's own queue. A TUI that has the thread
open runs it as a turn, at once when idle and after the turn when busy; a thread no TUI has open keeps
it until it is resumed. Checked against codex-cli 0.169.0, with and without its shared server."""

from __future__ import annotations

import os
import shutil
import subprocess


def alive() -> bool:
    """The queue outlives every TUI, so the CLI being installed is as close as it gets to a
    thread being reachable."""
    return shutil.which("codex") is not None


def post(session_id: str, text: str, home: str | None) -> None:
    """Raises OSError when codex doesn't take it: no CLI, no such thread, or no answer in time.
    `home` is the CODEX_HOME the session runs in, where its queue is; the server's own environment
    is that of whichever session started it."""
    binary = shutil.which("codex")
    if not binary:
        raise OSError("codex isn't installed")
    env = {name: value for name, value in os.environ.items() if name != "CODEX_HOME"}
    if home:
        env["CODEX_HOME"] = home
    try:
        run = subprocess.run([binary, "queue", "--thread", session_id, "--message", text], env=env,
                             stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise OSError("codex queue gave no answer") from None
    if run.returncode:
        raise OSError(run.stderr.strip() or f"codex queue exited {run.returncode}")
