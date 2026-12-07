"""Taking back a conversation that was handed to a terminal: the listener of a look at the board (`looked`),
put in its list (hooks.py) by act/__init__.py.

A task handed off by Copy attach command (its marker `copied` or `cut`) is watched at each look, while the
board offers Resume on it: the task is live, and no agent of this server holds it.

- A process has its working directory in the task's worktree (`procs.users`, the check Resume and the
  clean-up make), and it is not one the agent the hand-off released left running: the command was pasted
  there, and the marker becomes `attached`, in one write.
- The marker is `attached` and no process is there: the terminal's agent ended. The marker is forgotten, then
  the conversation is continued as a Resume press continues it, with `TERMINAL_ENDED_TEXT`.

What the released agent left running is no terminal: a child of it that outlives it is in the worktree at the
press, before anything is pasted, and its end would read as a terminal's. The hand-off knows which agent it
released, and the processes of the group or the session that agent led mark nothing (`handoff.pasted`). That
is kept in the server's memory alone, so a hand-off made before a restart is marked by no process and is not
taken back: the board shows it handed to a terminal until a Resume press.

A command never pasted changes nothing, however long. A task taken through `av tb` (`taken`) is left alone:
its session's process need not work in the worktree, so its end is not seen. Processes that cannot be listed
change nothing, and neither does a task the board offers no Resume on: one that is closed, or one its own
agent runs, whose process in the worktree is no terminal. A Cancel and a merge's clean-up forget the hand-off
before they do anything else (lifecycle.py, landing.py), so a look that comes while one runs finds nothing to
take back.

The marker is forgotten before the resume, since the terminal is gone whatever the resume answers: a resume
that is refused leaves the task as any refused Resume does, and is not tried again by itself. A marker bd will
not forget starts nothing, and the next look tries again. What came of a take-back is said in the log.

A take-back runs on a thread of its own, so a look never waits for an agent's session, and one runs at a
time for a task (`_TAKING`). Each write is made on the task as the tracker holds it then (`_handed`), not as
the look read it: a Resume press, a take, a Cancel or a merge may have come since, and two looks may have read
the same hand-off.

Of the act modules it imports handoff, lifecycle and press.
"""

from __future__ import annotations

import threading
from collections.abc import Callable
from pathlib import Path

from avlib import board, procs, runs
from avlib.act import handoff, lifecycle, press

# What the agent is told when the board takes its conversation back by itself.
TERMINAL_ENDED_TEXT = "The terminal session on this task ended. Continue the task where you left off."
# What a Copy attach command marks a hand-off with, until a terminal is seen to have taken it up.
_COPIED = (runs.COPIED, runs.CUT)

_LOCK = threading.Lock()
# (project, bead) of each take-back that runs now: a second one for the task stops at once.
_TAKING: set[tuple[str, str]] = set()


def looked(project: Path, data: dict, changed: Callable[[Path], None]) -> None:
    """The server looked at the board: mark each hand-off a terminal has taken up, and start the take-back of
    each whose terminal ended."""
    # One listing of the processes serves every hand-off of the look; a take-back lists again on its own thread.
    with procs.one_listing():
        for issue in data["issues"]:
            marker, bead = runs.marker(issue), issue["id"]
            if marker not in (*_COPIED, runs.ATTACHED):
                continue
            users = _users(issue, data)
            if users is None:
                continue
            if marker != runs.ATTACHED:
                # What the released agent left running there is no terminal (`handoff.pasted`). The processes
                # were listed before the task is read again: an agent a Resume started since is found on that
                # read, and its process is not taken for a terminal.
                if handoff.pasted(project, bead, users) and _handed(project, bead, _COPIED):
                    runs.mark(project, bead, runs.TERMINAL, runs.ATTACHED)
            elif not users:
                threading.Thread(target=_take_back, args=(project, bead, changed), daemon=True).start()


def _users(issue: dict, data: dict) -> list[tuple[str, int]] | None:
    """The processes that work in a handed-off task's worktree, or None when nothing may follow from them: the
    board offers no Resume on the task, or they cannot be listed."""
    run = runs.read(issue)
    if run is None or "resume" not in board.actions(issue, data):
        return None
    users = procs.users(Path(run.worktree))
    return None if isinstance(users, str) else users


def _handed(project: Path, bead: str, markers: tuple[str, ...]) -> tuple[dict, runs.Run] | None:
    """The task and its run as the tracker holds them now, while its hand-off still reads one of `markers` and
    the board still offers Resume on it; None when it does not, or the tracker gave no answer."""
    try:
        issue, _ = press.offered(project, bead, "resume")
    except press.Refused:
        return None
    run = runs.read(issue)
    return (issue, run) if run is not None and runs.marker(issue) in markers else None


def _take_back(project: Path, bead: str, changed: Callable[[Path], None]) -> None:
    """Forget the hand-off of `bead` and continue its conversation, when the task read now is still attached
    with no process in its worktree. `changed` is asked once the marker is forgotten, whatever the resume
    answered, as a press refreshes the board after its call."""
    key = (str(project), bead)
    with _LOCK:
        if key in _TAKING:
            return
        _TAKING.add(key)
    try:
        found = _handed(project, bead, (runs.ATTACHED,))
        if found is None or procs.users(Path(found[1].worktree)) != []:
            return
        issue, run = found
        if refused := runs.forget(project, bead, [runs.TERMINAL]):
            print(f"av: {bead}: its terminal ended, but its hand-off could not be forgotten ({refused.said}): "
                  "nothing was resumed, and the next look tries again", flush=True)
            return
        try:
            answer = lifecycle.continue_session(project, issue, run, TERMINAL_ENDED_TEXT, changed)
            print(f"av: {bead}: its terminal ended, so the board took its conversation back. {answer.said}", flush=True)
        finally:
            changed(project)
    finally:
        with _LOCK:
            _TAKING.discard(key)
