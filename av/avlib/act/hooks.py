"""Four moments of a task's life, each an ordered list of listeners and the function that tells it. A feature
adds what it does at a moment as a listener in a module of its own, and this module puts the listeners in
their lists, in order, the first time a list is read or a moment is told, so the presses that reach a moment
are not edited for each feature. Wiring waits for first use because listener modules import this one (some
through press and lifecycle): importing them at load time would close a cycle through a half-loaded module,
and an import that reached only refresher or lifecycle would leave the lists empty.

- `STATUS`, told by `status_changed(project, key, status)`: an agent's status changed, and the board's refresh
  was asked. `key` is the name acp holds the agent under: the bead, or `<bead>:review` for a reviewer. `status`
  is what acp held for it at the change, or None when the task has no agent now.
- `ENDED`, told by `task_ended(project, issue, how, kept)`: a Cancel closed the task (`how` is "cancel"), or a
  merge merged and its clean-up and fast-forward ran ("merge"). `kept` says why the worktree stayed: "process"
  (a process works in it, or the processes could not be listed), "files" (it holds files that are not
  committed), "agent" (after a merge, its agent would not end), or "" (it is gone, the task had none, or git
  refused, which the press's own sentence says).
- `REOPENED`, told by `task_reopened(project, issue)`: a Reopen opened the task again.
- `LOOKED`, told by `settle(project, data, changed)`: the server looked at a board, and `data` is what the look
  shaped. `changed` asks for the board's refresh, as a press's does.

`issue` is the bead's row as the press read it. The sentences an `ENDED` or a `REOPENED` listener answers are
added to the press's answer, after its own.

A listener that raises is named in the log and adds nothing: the listeners after it are still told, and the
press answers as without it.

`STATUS` listeners run on one thread kept here, one change after another in the order they were told, so the
callback acp called returns at once and no agent's messages wait on a listener. A thread for each change could
hand two changes of one task over out of order. That one thread serves every task: a listener that waits, on
gh or on a session, starts a thread of its own. acp does not pass the status, so two changes told at nearly
the same moment can both carry the later one: a listener acts on the status it is given, and reads again
before it writes.

Each function reads its list by name when it tells, so a test adds a listener by replacing the list on this
module. Reading a list that is not wired yet wires it first (the module `__getattr__` below), so importing
this module alone, or through refresher or lifecycle alone, still registers every listener.
There is no wire-up step for a composition root to forget, and no entrypoint may be made to
call one: the entrypoints that tell hooks directly reach a composition root only sometimes.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

# Bare annotations, no values yet: `_wire` fills these lists at first use and `__getattr__`
# below answers a read of one that is not wired. A value here would defeat that read.
STATUS: list[Callable[[Path, str, dict | None], None]]
ENDED: list[Callable[[Path, dict, str, str], list[str]]]
REOPENED: list[Callable[[Path, dict], list[str]]]
LOOKED: list[Callable[[Path, dict, Callable[[Path], None]], None]]

_NAMES = ("STATUS", "ENDED", "REOPENED", "LOOKED")
_WIRE_LOCK = threading.RLock()
_WIRED = False
_WIRING = False

# The status changes not told yet, oldest first, and the one thread that tells them, started at the first.
_CHANGES: queue.SimpleQueue[tuple[Path, str, dict | None]] = queue.SimpleQueue()
_TELLER: threading.Thread | None = None
_START = threading.Lock()


def _wire() -> None:
    """Put each feature's listeners in their lists, once, in the order they are told.

    Runs at the first access or telling of a list, not at import: by then the module whose
    import reached this one has finished loading, so the imports below complete instead of
    closing a cycle through a half-loaded press or lifecycle. A list a caller already
    replaced (a test's listener) is left as it is; an empty one is filled in place.
    """
    global _WIRED, _WIRING
    with _WIRE_LOCK:
        if _WIRED or _WIRING:
            return
        _WIRING = True
        try:
            for name in _NAMES:
                globals().setdefault(name, [])
            # link-ok: reading a list must register its listeners; first use only, to avoid the press/lifecycle cycle.
            from avlib.act import autocontinue, behind, owed, plans, review, sent, takeback

            filled: dict[str, list[Any]] = {
                "STATUS": [sent.status, review.status, autocontinue.status],
                "ENDED": [review.ended, behind.ended, plans.ended, owed.ended, sent.ended],
                "REOPENED": [plans.reopened, owed.reopened],
                "LOOKED": [takeback.looked, owed.looked],
            }
            for name in _NAMES:
                if not globals()[name]:
                    globals()[name][:] = filled[name]
            _WIRED = True
        finally:
            _WIRING = False


def __getattr__(name: str) -> Any:
    """A list not wired yet: wire it, then answer it. A list a caller set is in globals and never reaches here."""
    if name in _NAMES:
        _wire()
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _listeners(name: str) -> Sequence[Callable[..., Any]]:
    """The list `name` as it stands now, wired first: each telling reads it by name, so a replacement is the list told."""
    _wire()
    return globals()[name]


def _tell(name: str, listeners: Sequence[Callable[..., Any]], *args: Any) -> list[str]:
    """Tell each of `listeners`, the list `name`, in order, and answer the sentences they answered."""
    said: list[str] = []
    for listener in listeners:
        try:
            said += listener(*args) or []
        except Exception as e:  # a listener's failure is not the press's, nor the next listener's
            where = f"{getattr(listener, '__module__', '?')}.{getattr(listener, '__qualname__', listener)}"
            print(f"av: a listener of {name} failed ({where}): {e!r}", flush=True)
    return said


def status_changed(project: Path, key: str, status: dict | None) -> None:
    """Have the `STATUS` listeners told, on the one thread and after every change told before this one."""
    global _TELLER
    _CHANGES.put((project, key, status))
    with _START:
        if _TELLER is None:
            _TELLER = threading.Thread(target=_tell_changes, daemon=True)
            _TELLER.start()


def _tell_changes() -> None:
    while True:
        change = _CHANGES.get()
        _tell("STATUS", _listeners("STATUS"), *change)


def task_ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """Tell the `ENDED` listeners, and answer their sentences for the press's answer."""
    return _tell("ENDED", _listeners("ENDED"), project, issue, how, kept)


def task_reopened(project: Path, issue: dict) -> list[str]:
    """Tell the `REOPENED` listeners, and answer their sentences for the press's answer."""
    return _tell("REOPENED", _listeners("REOPENED"), project, issue)


def settle(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """Tell the `LOOKED` listeners of a look at the board of `project`."""
    _tell("LOOKED", _listeners("LOOKED"), project, data, changed)
