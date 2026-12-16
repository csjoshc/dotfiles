"""Four moments of a task's life, each an ordered list of listeners and the function that tells it. A feature
adds what it does at a moment as a listener in a module of its own, and this module puts the listeners in
their lists, in order, the first time a list is read or a moment is told, so the presses that reach a moment
are not edited for each feature. Wiring waits for first use because listener modules import this one:
importing them at load time would close a cycle through a half-loaded module, and an import
that reached only refresher would leave the lists empty.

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

`STATUS` listeners run on one thread kept by press.py, one change after another in the order they were
told, so the callback acp called returns at once and no agent's messages wait on a listener (press.py says
why one thread). lifecycle tells a change there, without reading this module, and this module registers the
getter press reads for the listeners it tells (`press.set_status_listeners`). A change told through press
before this module was imported is kept and delivered once the getter is registered.

Each function reads its list by name when it tells, so a test adds a listener by replacing the list on this
module. Reading a list that is not wired yet wires it first (the module `__getattr__` below), so importing
this module alone, or through refresher alone, still registers every listener this module wires.
The split rule: hooks wires every listener whose module does not import hooks; landing registers review's
listeners (`STATUS`, `ENDED`) through `register` below, because review's import of hooks was the
hooks/review back-edge cycle. The landing-first invariant: a new entry that can tell a hooks list must
import landing - via server/board_posts in production - before any tell, or review's listeners are
absent from its lists. There is no wire-up step for the listeners hooks owns; landing's registration
of review's is the one exception, made at landing's import. `register` inserts at its index in
registration order (a later same-index registration sits before an earlier one), dedupes a listener
already in the list, and drops - with a printed naming, never silently - a registration into a list
a caller replaced, which is told as it stands.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from avlib.act import press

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
# The list objects `_wire` itself filled, by name: `register` merges only into these, so a
# list a caller replaced is never touched.
_FILLED: dict[str, list[Any]] = {}
_PENDING: list[tuple[str, int, Any]] = []

# press.py tells the STATUS list through the getter it reads each time, so a test that replaces
# hooks.STATUS is the list told. Press calls this getter at runtime: an edge back to hooks,
# inverted through press.set_status_listeners, not a static press import of this module.
press.set_status_listeners(lambda: _listeners("STATUS"))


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
            from avlib.act import autocontinue, behind, owed, plans, sent, takeback

            filled: dict[str, list[Any]] = {
                "STATUS": [sent.status, autocontinue.status],
                "ENDED": [behind.ended, plans.ended, owed.ended, sent.ended],
                "REOPENED": [plans.reopened, owed.reopened],
                "LOOKED": [takeback.looked, owed.looked],
            }
            for name in _NAMES:
                if not globals()[name]:
                    # Fill in place, never by assignment: holders of this list object (the globals
                    # entry setdefault made, and _FILLED's identity check in register) must see the
                    # filled contents; a fresh list would strand them on the empty one.
                    globals()[name][:] = filled[name]
                    _FILLED[name] = globals()[name]
            _WIRED = True
            _apply_pending()
        finally:
            _WIRING = False


def _apply_pending() -> None:
    """Merge pending registrations into the lists `_wire` filled, once wired, in order. A list a
    caller set is not in `_FILLED` (or no longer is that object), so its registration is dropped -
    and named on stdout, the convention press.tell uses for a failed listener, because a dropped
    review listener would otherwise vanish without trace."""
    if not _WIRED:
        return
    pending, _PENDING[:] = _PENDING[:], []
    for name, index, listener in pending:
        listeners = _FILLED.get(name)
        if listeners is None or globals().get(name) is not listeners:
            print(f"av: hooks.register of {listener!r} for {name} was dropped: {name} was replaced, "
                  "so the replacement list is told as it stands", flush=True)
            continue
        assert listeners is not None
        if listener not in listeners:
            listeners.insert(index, listener)


def register(name: str, index: int, listener: Callable[..., Any]) -> None:
    """Put in the `name` list a listener this module does not wire (landing's review listeners),
    at `index`. Wires first, so the merge lands in an already-filled list, never a bare one;
    a caller-set list is left untouched and the registration is dropped with a printed naming
    (see `_apply_pending`). Registrations apply in order, each at its index, so a later
    same-index registration sits before an earlier one; registering a listener already in the
    list is a no-op."""
    if name not in _NAMES:
        raise ValueError(f"no hooks list {name!r}")
    with _WIRE_LOCK:
        _PENDING.append((name, index, listener))
        _wire()  # applies pending itself when it wires; the call below covers the already-wired path
        _apply_pending()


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


def task_ended(project: Path, issue: dict, how: str, kept: str) -> list[str]:
    """Tell the `ENDED` listeners, and answer their sentences for the press's answer."""
    return press.tell("ENDED", _listeners("ENDED"), project, issue, how, kept)


def task_reopened(project: Path, issue: dict) -> list[str]:
    """Tell the `REOPENED` listeners, and answer their sentences for the press's answer."""
    return press.tell("REOPENED", _listeners("REOPENED"), project, issue)


def settle(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """Tell the `LOOKED` listeners of a look at the board of `project`."""
    press.tell("LOOKED", _listeners("LOOKED"), project, data, changed)
