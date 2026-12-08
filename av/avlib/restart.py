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


# --- what the board is told of a restart, and how often a refused version is tried again -----------

# Seconds a version whose start failed waits before it is tried again. Without a bound it was dropped
# for the life of the process, and a fix committed under the same digest was never picked up.
RETRY = 30.0

# The version a start last failed on, and the monotonic time it may be tried again from.
_REFUSED: tuple[str, float] | None = None

# What a board shows of a restart: "idle" (nothing to do), "pending" (wanted, held by work in
# flight) or "failed" (the last start's reason), the version it is about and a failure's reason.
_NOTICE: dict[str, str] = {"state": "idle", "version": "", "reason": ""}


def notice() -> dict[str, str]:
    """The restart as the board shows it: its state, the version it is about, a failure's reason."""
    return dict(_NOTICE)


def waiting(version: str) -> None:
    """A restart onto `version` is wanted but held: a request or an agent's turn is in flight."""
    _NOTICE.update(state="pending", version=version, reason="")


def failed(version: str, reason: str) -> None:
    """The start onto `version` failed: keep its reason for the board, and leave that version alone
    until RETRY has passed, so the same code is tried again instead of being dropped forever."""
    global _REFUSED
    _NOTICE.update(state="failed", version=version, reason=reason)
    _REFUSED = (version, time.monotonic() + RETRY)


def settled() -> None:
    """Nothing waits to restart: this process runs the code on disk, or a start onto it succeeded."""
    _NOTICE.update(state="idle", version="", reason="")


def may_try(version: str, now: float | None = None) -> bool:
    """Whether a start onto `version` may be tried now: at once, unless it failed within RETRY. The
    refusal is forgotten once it has passed, so the next look tries that version again."""
    global _REFUSED
    if _REFUSED is None or _REFUSED[0] != version:
        return True
    if (time.monotonic() if now is None else now) < _REFUSED[1]:
        return False
    _REFUSED = None
    return True


# The versions that served recently, one file per version under this directory of the state dir,
# holding the epoch second it last served. Two processes serve at once during a handover, so a page
# can come from one version and its data from another: the board and `av threads` name that skew.
SERVED = "served"
# Seconds a version counts as serving: a handover is over in far less, and a page kept open is not
# another version's page.
SERVED_WINDOW = 300.0


def record_served(state: Path, version: str, now: float | None = None) -> None:
    """Note in `state` that `version` served. A directory that cannot be written is no reason to stop
    serving, so an OSError here is ignored."""
    folder = state / SERVED
    when = time.time() if now is None else now
    try:
        folder.mkdir(parents=True, exist_ok=True)
        (folder / version).write_text(str(when))
    except OSError:
        pass


def served_versions(state: Path, now: float | None = None, within: float = SERVED_WINDOW) -> list[str]:
    """The versions that served within `within` seconds of now, oldest name first. A version past the
    window is dropped as it is read, so the directory stays as small as the handovers that made it."""
    folder = state / SERVED
    when = time.time() if now is None else now
    try:
        paths = list(folder.iterdir())
    except OSError:
        return []
    kept: list[str] = []
    for path in paths:
        try:
            served = float(path.read_text())
        except (OSError, ValueError):
            continue
        if when - served <= within:
            kept.append(path.name)
        else:
            try:
                path.unlink()
            except OSError:
                pass
    return sorted(kept)
