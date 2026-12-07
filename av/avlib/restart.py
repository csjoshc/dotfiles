"""The version of the server's code, and the start of the process that takes over from a running one.

A server restarts itself when its code on disk is no longer the code it runs (server.restart_when_idle).
It keeps its three listening sockets open and hands them to the next process, which binds nothing, so
there is no moment with no listener; and it goes on serving until the next process has said on a pipe
that it serves. /health cannot say that: with the sockets shared, either process may answer it.
A next process that exits, says why it cannot serve, or says nothing in time changes nothing for the old one.
"""

from __future__ import annotations

import hashlib
import os
import select
import socket
import subprocess
import sys
import time
from pathlib import Path

AV = Path(__file__).resolve().parents[1]

# Seconds the next process has to say that it serves. It imports the code and opens no port, which takes
# well under a second; a longer wait is a start that hangs.
PATIENCE = 10.0
# What the next process writes on the pipe once it serves. Any other line is why it does not.
SERVING = "serving"


def _files(root: Path) -> list[Path]:
    """The Python files a server loads: av.py and the modules of avlib, those of its packages included.
    The client files are read from disk on every request, so a change there needs no restart.
    board/plans.py also imports lib/plan_reasons.py from beside av/, read once at load, so a change
    there is a new version too; a tree copied without lib/ keeps the av-only digest."""
    files = [root / "av.py", *sorted((root / "avlib").rglob("*.py"))]
    beside = root.parent / "lib" / "plan_reasons.py"
    if beside.is_file():
        files.append(beside)
    return files


def version(root: Path = AV) -> str:
    """A digest of the content of `_files(root)`: av.py, the avlib modules, and lib/plan_reasons.py beside
    `root` when present, each file with its name. A file that is only touched leaves it as it was.
    Raises OSError when a file cannot be read."""
    digest = hashlib.sha256()
    for path in _files(root):
        held = path.read_bytes()
        digest.update(f"{path.relative_to(root, walk_up=True)}\0{len(held)}\0".encode() + held)
    return digest.hexdigest()[:16]


# What on_disk() last found: the files' names, times and sizes, and the version they had.
_SEEN: tuple[object, str] | None = None


def on_disk() -> str | None:
    """The version of the code on disk now, read again only when a file's time or size changed, so asking
    every second costs a stat per file. None when it cannot be read: a pull is rewriting it."""
    global _SEEN
    try:
        stats = [(str(path), found.st_mtime_ns, found.st_size) for path in _files(AV) for found in (path.stat(),)]
        if _SEEN is None or _SEEN[0] != stats:
            _SEEN = (stats, version())
    except OSError:
        return None
    return _SEEN[1]


def start(listening: list[socket.socket]) -> str | None:
    """Start the next server process on the listening sockets of this one, and wait until it says it
    serves: None then. Otherwise the reason it does not, as one line, with that process stopped.
    It gets this process's environment and log, and a session of its own, so it outlives this one."""
    hears, says = os.pipe()
    kept = [held.fileno() for held in listening]
    command = [sys.executable, str(AV / "av.py"), "server", "run", "--listening", *map(str, kept), "--ready", str(says)]
    try:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, pass_fds=[*kept, says], start_new_session=True)
    except OSError as e:
        os.close(hears)
        return f"the next process did not start: {e}"
    finally:
        os.close(says)
    with os.fdopen(hears, "rb") as pipe:
        said = _line(pipe.fileno(), time.monotonic() + PATIENCE)
    if said == SERVING:
        return None
    if said is None:
        child.kill()
        child.wait()
        return f"the next process said nothing in {PATIENCE:g} s and was stopped"
    try:
        status = child.wait(2)  # it closed the pipe, so it is on its way out
    except subprocess.TimeoutExpired:
        child.kill()
        status = child.wait()
    return said or f"the next process exited with status {status} before it served"


def _line(pipe: int, until: float) -> str | None:
    """The first line written on a pipe: "" when it closed with nothing written, None when `until` passed first."""
    held = b""
    while b"\n" not in held:
        if not select.select([pipe], [], [], max(0.0, until - time.monotonic()))[0]:
            return None
        more = os.read(pipe, 4096)
        if not more:
            break
        held += more
    return held.split(b"\n", 1)[0].decode(errors="replace").strip()


def say(pipe: int, line: str) -> None:
    """What the next process tells the one that started it: SERVING, or why it does not serve."""
    with os.fdopen(pipe, "wb") as out:
        out.write(line.replace("\n", " ").encode() + b"\n")
