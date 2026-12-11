"""Refreshing a board on the server: one look at it at a time, coalesced, and what the last look read.

`refresh` is the one way a board is refreshed: the server's rounds, a press (act.press.show) and
`changed` all call it. `changed` is what an agent's status change calls (acp's on_change): it is handed
to act with a step, a Reply and a reattach, and it is the `changed` every look tells the LOOKED
listeners, so a listener's ask for a refresh is coalesced whoever looked. What a look read is kept
where it outlives the process: the snapshot file names the collect, `board.joined` keeps that collect
while the file says the same text, and `attended` derives each board from it plus its marks and runs.
There is no in-memory seen set: a restarted server reads the same boards it read before.
"""

from __future__ import annotations

import threading
from pathlib import Path

# Through the owning submodules: tests replace `live.refresh`, `inputs.collect` and `live.watch_running` there.
from avlib.act import hooks
from avlib.board import inputs, joined, live, repos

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
        if live.watch_running(project):
            if seen:
                _look(project)
            return False
        if live.refresh(project, seen=lambda data: hooks.settle(project, data, changed)) is None:
            raise OSError("bd gave no answer")
        return True
    except Exception as e:  # whatever it is, the next change or round refreshes it again
        print(f"av: the board of {project} was not refreshed: {e!r}", flush=True)
        return False


def _look(project: Path) -> None:
    """Look at a board whose own watcher writes its pages: read what a refresh reads, write no page,
    and tell the look listeners. One that cannot be read is said in the log, and tells no one."""
    try:
        got = inputs.collect(project)
        if got is None:
            raise OSError("bd gave no answer")
        hooks.settle(project, got[1], changed)
    except Exception as e:  # whatever it is, the next round looks again
        print(f"av: the board of {project} was not looked at: {e!r}", flush=True)


def attended() -> list[Path]:
    """The boards among av's pages that are attended, derived from what a refresh persists: the marks
    and runs in the tracker say whether a task has an agent this server holds or a conversation handed
    to a terminal. No look of this process is remembered, so a restarted server names the boards it
    named before. A board whose tracker cannot be read is not attended this round and is said in the
    log, as `_look` says one it could not read."""
    found = []
    for project in repos.registered():
        try:
            got = joined.collected(project)
            if got is None:
                raise OSError("bd gave no answer")
        except Exception as e:  # whatever it is, the next round looks again
            print(f"av: the board of {project} was not looked at: {e!r}", flush=True)
            continue
        if live.attended(got[1]):
            found.append(project)
    return found
