"""Four moments of a task's life, each an ordered list of listeners and the function that tells it. A feature
adds what it does at a moment as a listener in a module of its own, and act/__init__.py puts the listeners in
their lists, in order, so the presses that reach a moment are not edited for each feature.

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
module. It imports no act module.
"""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

STATUS: list[Callable[[Path, str, dict | None], None]] = []
ENDED: list[Callable[[Path, dict, str, str], list[str]]] = []
REOPENED: list[Callable[[Path, dict], list[str]]] = []
LOOKED: list[Callable[[Path, dict, Callable[[Path], None]], None]] = []

# The status changes not told yet, oldest first, and the one thread that tells them, started at the first.
_CHANGES: queue.SimpleQueue[tuple[Path, str, dict | None]] = queue.SimpleQueue()
_TELLER: threading.Thread | None = None
_START = threading.Lock()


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
        _tell("STATUS", STATUS, *change)


def task_ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """Tell the `ENDED` listeners, and answer their sentences for the press's answer."""
    return _tell("ENDED", ENDED, project, issue, how, kept)


def task_reopened(project: Path, issue: dict) -> list[str]:
    """Tell the `REOPENED` listeners, and answer their sentences for the press's answer."""
    return _tell("REOPENED", REOPENED, project, issue)


def settle(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """Tell the `LOOKED` listeners of a look at the board of `project`."""
    _tell("LOOKED", LOOKED, project, data, changed)
