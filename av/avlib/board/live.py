"""Keeping a board live: `refresh` applies the sweep's safe fixes and writes the snapshot again when
the tracker moved, `watch` is the loop that calls it, one per board, and `ensure_watcher` starts
that loop as a process of its own unless one holds the board's lock (`watch_running`). The loop and
`ensure_watcher` read `refresh` and `watch_running` here: replacing one on the package reaches act/press.py
and the server, not them. Of the board's modules it imports only paths, state, inputs and repos.
"""

from __future__ import annotations

import fcntl
import os
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import IO

from avlib import sweep
from avlib.board import inputs
from avlib.board.inputs import collect
from avlib.board.paths import _DIR, lock_path, page_path, snapshot_path
from avlib.board.repos import RECORD
from avlib.board.state import handed

POLL = 2.0  # seconds between bd reads in the watcher
IDLE = 30 * 60.0  # seconds without a change or an `av board` before the watcher ends


def _write(path: Path, text: str) -> None:
    """Swapped in whole: the server never reads half a page. The watcher and a press both write
    pages, so each write takes its own temp name; a shared one let one writer swap the other's away."""
    if not path.exists() or path.read_text() != text:
        handle, name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".part")
        part = Path(name)
        try:
            with os.fdopen(handle, "w") as out:
                out.write(text)
            os.replace(part, path)
        except BaseException:
            part.unlink(missing_ok=True)
            raise


def _fixed(project: Path, path: Path, now: datetime | None) -> tuple[str, dict] | None:
    """`collect`, with the sweep's safe fixes applied first: the tracker as they left it. It is read
    again after the fixes, which is what tells a release that happened from one bd only accepted, and
    once more after the notes on what was released. A fix bd refuses stays a finding and is tried on
    the next refresh."""

    def run(argv: list[str]) -> bool:
        return inputs._fix(project, argv)

    got = collect(project, path, now)
    applied = sweep.apply(got[1]["findings"], run) if got is not None else []
    if not applied:
        return got
    got = collect(project, path, now)
    if got is not None and sweep.note_released(applied, got[1], run):
        got = collect(project, path, now)
    return got


def refresh(project: Path, path: Path | None = None, now: datetime | None = None,
            seen: Callable[[dict], None] | None = None) -> Path | None:
    """Apply the sweep's safe fixes, then write the snapshot when it moved, beside the page file the
    page registry names the repo's board by (`RECORD`). `now` is `collect`'s. `seen` is handed the
    shaped data of a refresh that read the tracker, whether the snapshot moved or not, and never when
    bd gave no answer. It is called last, once the page file and the snapshot are written: it may
    refresh the board again, and this refresh must not write over that. What it raises is the caller's."""
    path = path or page_path(project)
    # Before the snapshot is compared: the snapshot is of the tracker as the fixes left it.
    got = _fixed(project, path, now)
    if got is None:
        return None
    text, data = got
    snapshot = snapshot_path(path)
    # A page file an older av wrote as the board's HTML becomes the record without a change in the tracker.
    if not path.exists() or path.read_text() != RECORD or text != (snapshot.read_text() if snapshot.exists() else ""):
        _pages(path, text)
    if seen:
        seen(data)
    return path


def _pages(path: Path, text: str) -> None:
    """Write the page file's record, then the snapshot `text` that says the board is current."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # The ticket and month pages an older av wrote beside the board: the client draws both now.
    for old in (*path.parent.glob("spec-*.html"), *path.parent.glob("done-*.html")):
        old.unlink()
    _write(path, RECORD)
    # Last: a snapshot says the board is current, so a write that failed above is done again.
    snapshot_path(path).write_text(text)


def attended(data: dict) -> bool:
    """Whether the board a look shaped `data` of is attended: a task with a run has an agent this
    server holds, or its conversation was handed to a terminal and not taken back."""
    runs, agents = data.get("runs", {}), data.get("agents", {})
    return any(agents.get(i["id"]) or handed(i) for i in data.get("issues", []) if i["id"] in runs)


def _mtime(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _locked(held: IO[str]) -> bool:
    try:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


@contextmanager
def _gated(top: Path) -> Iterator[None]:
    """Held while the board's lock is tried. A look at the lock (`watch_running`) takes it for a moment, and
    a watcher that tried it then would find the board taken and leave; under this gate the two take turns."""
    lock = lock_path(top)
    with lock.with_name(lock.name + ".gate").open("a") as gate:
        fcntl.flock(gate, fcntl.LOCK_EX)
        yield


def watch(project: Path, poll: float = POLL, idle: float = IDLE) -> None:
    """The detached refresh loop `av board` leaves behind, one per board: it holds the lock for its
    life. It ends with the page file, or once the data and `av board` have both been quiet for `idle`:
    the registry keeps a page's row for weeks after its tab closed and only the server knows who is
    subscribed, so nothing a second process can read says whether the board is still open."""
    path, lock = page_path(project), lock_path(project)
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("a") as held:
        with _gated(project):
            taken = _locked(held)
        if not taken:
            return
        lock.touch()
        while path.exists() and time.time() - max(_mtime(lock), _mtime(snapshot_path(path))) < idle:
            try:
                refresh(project, path)
            # One bd answer that does not parse, or a file gone mid-read: the next poll reads again.
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as err:
                print(f"av board: refresh failed: {err!r}", file=sys.stderr, flush=True)
            time.sleep(poll)


def watch_running(top: Path) -> bool:
    """Whether a watcher holds the board's lock; a pid file would read a reused pid as one."""
    try:
        # The lock is let go before the gate is.
        with _gated(top), lock_path(top).open("a") as held:
            return not _locked(held)
    except OSError:
        return False


def ensure_watcher(top: Path) -> None:
    lock_path(top).parent.mkdir(parents=True, exist_ok=True)
    # `av board` was run: a watcher that is there counts its idle time from now.
    lock_path(top).touch()
    if watch_running(top):
        return
    import runtime  # av/runtime.py, beside av.py, which put av/ on the path

    with (top.joinpath(*_DIR) / "watch.log").open("a") as log:
        # On the server's interpreter (runtime.interpreter), so its bd and gh reads match the server's.
        subprocess.Popen(
            [runtime.interpreter(), str(Path(__file__).resolve().parents[2] / "av.py"), "board", "--watch", str(top)],
            cwd=top,
            stdout=log,
            stderr=log,
            start_new_session=True,
        )
