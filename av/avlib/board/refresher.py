"""Refreshing a board on the server: one look at it at a time, coalesced, and what the last look read.

`refresh` is the one way a board is refreshed: the server's rounds, a press (act.press.show) and
`changed` all call it. `changed` is what an agent's status change calls (acp's on_change): it is handed
to act with a step, a Reply and a reattach, and it is the `changed` every look tells the LOOKED
listeners, so a listener's ask for a refresh is coalesced whoever looked. What a look read is kept
(`_SEEN`, by the `looked` listener), so `attended` names the boards a look of this server's found
attended.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

# Through the package: tests replace `board.refresh`, `board.collect` and `board.watch_running` there.
from avlib import board
from avlib.act import hooks

# Projects whose board an agent's change is refreshing, and those changed again meanwhile.
_REFRESHING: set[Path] = set()
_AGAIN: set[Path] = set()
_REFRESH = threading.Lock()


def changed(project: Path) -> None:
    """An agent's status in `project` changed (acp's on_change): refresh its board at once, on a thread of
    its own, so the agent's messages are read meanwhile. Changes during a refresh make one more, not one
    each. A board whose watcher runs is left to it: the watcher asks for statuses every two seconds."""
    with _REFRESH:
        if project in _REFRESHING:
            _AGAIN.add(project)
            return
        _REFRESHING.add(project)
    threading.Thread(target=_refreshes, args=(project,), daemon=True).start()


def _refreshes(project: Path) -> None:
    while True:
        refresh(project)
        with _REFRESH:
            if project not in _AGAIN:
                _REFRESHING.discard(project)
                return
            _AGAIN.discard(project)


def refresh(project: Path, *, seen: bool = False) -> bool:
    """The server's one way to refresh a board: as `av board` does — bd, the sweep's safe fixes, the
    pages — unless the board's own watcher runs, which asks for statuses every two seconds and writes
    the pages. With `seen` such a board is still looked at: what a refresh reads is read, and no page is
    written. What a look read is told to the LOOKED listeners, with `changed`. Whether the pages were
    written; one that cannot be read is said in the log."""
    try:
        if board.watch_running(project):
            if seen:
                _look(project)
            return False
        if board.refresh(project, seen=lambda data: hooks.settle(project, data, changed)) is None:
            raise OSError("bd gave no answer")
        return True
    except Exception as e:  # whatever it is, the next change or round refreshes it again
        print(f"av: the board of {project} was not refreshed: {e!r}", flush=True)
        return False


def _look(project: Path) -> None:
    """Look at a board whose own watcher writes its pages: read what a refresh reads, write no page,
    and tell the look listeners. One that cannot be read is said in the log, and tells no one."""
    try:
        got = board.collect(project)
        if got is None:
            raise OSError("bd gave no answer")
        hooks.settle(project, got[1], changed)
    except Exception as e:  # whatever it is, the next round looks again
        print(f"av: the board of {project} was not looked at: {e!r}", flush=True)


# What the server's last look at each board read, kept by `looked`: whether a board is attended is
# said of the last one, and a board it has not refreshed yet is not attended.
_SEEN: dict[Path, dict] = {}


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """A `LOOKED` listener: keep what the server's look at `project`'s board read."""
    _SEEN[project] = data


def attended() -> list[Path]:
    """The boards among av's pages a look of this server's found attended. What a look read of a
    board no longer registered is dropped: no round looks at it again, so nothing keeps it."""
    registered = board.registered()
    # The keys are walked on a copy: a look on another thread can add a board's first entry meanwhile.
    for project in [project for project in list(_SEEN) if project not in registered]:
        del _SEEN[project]
    return [project for project in registered if project in _SEEN and board.attended(_SEEN[project])]
