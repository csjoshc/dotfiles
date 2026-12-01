"""What the av server writes: the actions of a board's tasks, the one `bd` call each fix in Needs
attention runs, and the merge of a pull request a task tracks.

Every write the server makes goes through this module (and the `runs` and `acp` modules it calls), and
the routes package only routes and checks who asks. A press names a verb and a bead id the project's tracker
holds, and nothing else a page wrote reaches a call: a Start may name a harness of acp's table, which is
checked against it, a Trust and start the folder the panel showed, and an Allow or a Deny the permission
request the card showed, each compared and never run. Two presses carry text the user typed in av's panel,
and they alone, a Reply and a New task: messages.py says how each reaches a call.

A task's actions (`ACTIONS`) run only in the states that offer them: before anything runs, the task's
state is read as the board computes it (board.collect, then board.task_state and board.actions), and a
press the state does not offer is refused with the state named, so a stale page runs nothing.

- Start and Trust and start set the task in progress only while it is open (`--if-status open`: a
  second press finds it started and does nothing), make its worktree (runs), record the run, write the
  brief to the task's subject and start its agent there in the background (acp). The session is
  recorded and the task's subject bound to it, so av requests on the task reach the agent. A worktree
  that cannot be made sets the task back to open; a start that fails leaves the worktree and the run,
  and the task shows Failed. An agent whose session bd will not record is stopped at once, since no press
  could reach it: the task shows Stopped, and Resume starts a fresh one.
- Copy attach command hands the task's session over to the harness's own TUI in whatever terminal the
  user pastes it in: the server's agent is released before the answer, so one process writes the session
  at a time, and the answer is the command, `(cd '<worktree>' && <the row's resume command>)`, which the
  panel puts on the clipboard. The hand-off is recorded (board.TERMINAL, "copied", or "cut" when it cut a
  turn, whose command then hands the TUI handoff.CONTINUE_TEXT) and the task shows
  Handed to a terminal until Resume takes it back. A Reply reaches the TUI through the harness's own
  delivery (deliver, harness.py), since no agent of the server holds the session. Where the row has no
  resume command, a press is refused with the reason the board shows (board.no_terminal). No terminal
  tab is opened: terminal.py is kept for a later button.
- Stop ends the agent; the task shows Stopped. Resume continues its session in its harness, the
  worktree brought back from its branch when it was removed; when the conversation cannot be
  continued a fresh agent is briefed from the task's notes and its changes, and the answer says so.
- Try again starts a failed start again, or sends a failed turn's message again.
- Request review starts a reviewer agent of the default harness on the task's pull request, in a
  worktree of its own detached at the pull's head; when its turn ends the reviewer is ended, the
  worktree removed and the task's agent told to fix the findings (act/review.py).
- Allow and Deny, Reply, View changes and New task: messages.py says what each does.
- Cancel, from the panel's Confirm alone, stops the agent, closes the task's open pull request, removes
  its worktree unless files there are not committed or a process still works in it (`_using`), keeps its
  branch, and closes the task with board.CANCEL_REASON; a plan's epic closes its live tickets with it first
  (plans.cancelling), and its Cancel dialog names them. Reopen opens it again, its worktree brought back when it
  has a run, and a plan's epic the tickets closed with that reason (plans.reopened).

While an agent runs, its task's update time moves once an hour (`HEARTBEAT`), so the sweep's
stale-claim rule never releases a task whose agent is alive.

A fix of Needs attention (`_CALLS`) is one bd call, undone by bd itself, which is why one press runs it.

A merge is not undone, and has its own route: landing.py says what is checked before gh's merge call
and what is cleaned up after it.

A press whose call ran brings the project's board page up to date before it answers (`show`), so
the open board shows it with no watcher running: the server's directory watch reloads the page.

Four moments of a task's life are told to listeners (hooks.py): an agent's status change, a task's end
at a Cancel or a merge, a Reopen, and a look at the board, which the code that looks hands to `settle`.
Each feature keeps its listeners in a module of its own, and the lists are filled once, at the end of
this module.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib.act import autocontinue, behind, hooks, owed, plans, review, sent, takeback
from avlib.act.handoff import COPIED, hand_off
from avlib.act.hooks import settle
from avlib.act.landing import MERGE_TIMEOUT, fast_forward, merge, merge_plan, register_passkey
from avlib.act.lifecycle import (
    HEARTBEAT,
    RESUME_TEXT,
    START_WAIT,
    USERS_SHOWN,
    cancel,
    cancel_plan,
    reattach,
    reopen,
    resume,
    start,
    start_plan,
    stop,
    try_again,
    using,
)
from avlib.act.messages import DETAILS_CAP, TITLE_CAP, answer, create, create_plan, reply, view_changes
from avlib.act.press import (
    FETCH_TIMEOUT,
    MISMATCH,
    NOT_OPEN,
    SAID_CAP,
    TIMEOUT,
    Answer,
    Press,
    Refused,
    ask,
    beads,
    offered,
    show,
)

# What other code reads as `act.<name>`: the public names defined below, and those the modules of this
# package define, re-exported.
__all__ = [
    "ACTIONS",
    "Answer",
    "COPIED",
    "DETAILS_CAP",
    "FETCH_TIMEOUT",
    "HEARTBEAT",
    "MERGE_TIMEOUT",
    "MISMATCH",
    "NOT_OPEN",
    "REASON",
    "RESUME_TEXT",
    "Refused",
    "SAID_CAP",
    "START_WAIT",
    "TIMEOUT",
    "TITLE_CAP",
    "USERS_SHOWN",
    "cancel_plan",
    "create",
    "create_plan",
    "fast_forward",
    "merge",
    "merge_plan",
    "reattach",
    "register_passkey",
    "reply",
    "settle",
    "start_plan",
    "step",
    "using",
    "view_changes",
]

# bd wants a reason with a close; a press types none.
REASON = "Closed from the board"

# The fixes of Needs attention, each one bd call on one bead.
_CALLS: dict[str, Callable[[str], list[str]]] = {
    "close": lambda bead: ["bd", "close", bead, "--reason", REASON],
    "reclaim": lambda bead: ["bd", "reclaim", "--id", bead],
    # A task in progress that carries no lease is one bd's reclaim never takes: its status and its
    # assignee are set back, whoever is named on it.
    "release": lambda bead: ["bd", "update", bead, "--status", "open", "--assignee", "", "--force"],
}
# A task's actions this module runs, by the board's action words (board.ACTIONS). Merge has its own route.
ACTIONS = ("start", "trust_start", "stop", "resume", "try_again", "allow", "deny", "cancel", "reopen", "terminal", "review")

# The most characters a step's bead and the permission request of an Allow or a Deny may hold: the
# caps a board's shell cut a press to, kept where every post is checked. A longer one is refused
# before the tracker is read. A verb needs none: only a verb of the table is taken.
_BEAD_CAP = 200
_REQUEST_CAP = 200


def step(project: Path, verb: Any, bead: Any, harness: Any = None, folder: Any = None,
         changed: Callable[[Path], None] | None = None, request: Any = None) -> Answer:
    """Run `verb` on `bead` in `project`, and answer what came of it. Raises Refused, having run
    nothing, for a verb that is neither a task's action nor a fix, and for a bead that is not, whole,
    an id the tracker holds: bd resolves part of an id and reads a leading dash as a flag, so it is
    handed neither. A task's action is refused too when the task's state does not offer it now
    (`_action`). `harness` is the one a Start chose (else the task's own), `folder` the one a Trust and
    start showed, `request` the id of the permission request an Allow or a Deny answers; no other press
    reads them. `changed` is told the project when an agent's status changes (the server refreshes the
    board on it).
    A bead or a request over its cap (`_BEAD_CAP`, `_REQUEST_CAP`) is refused as one the tracker does
    not hold or the card did not show.
    A release is refused on a bead that is not in progress or that carries a lease: it sets a task's
    status back whoever is named on it, which would open a closed one again, and a claim with a lease
    is bd's reaper's to take, once its worker is gone.
    A tool that refuses, is missing or runs out of time is an answer, not an exception. Once a call
    was made the board page is refreshed, before the answer."""
    if not isinstance(verb, str) or (verb not in _CALLS and verb not in ACTIONS):
        raise Refused(f"a step is one of: {', '.join((*_CALLS, *ACTIONS))}")
    held = beads(project) if isinstance(bead, str) and len(bead) <= _BEAD_CAP else None
    if held is None or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    if verb in ACTIONS:
        if not all(value is None or isinstance(value, str) for value in (harness, folder)):
            raise Refused("a harness and a folder are names")
        if verb in ("allow", "deny") and not (isinstance(request, str) and 0 < len(request) <= _REQUEST_CAP):
            raise Refused("an Allow or a Deny names the permission request the card showed")
        asked = request if verb in ("allow", "deny") else None
        return _action(project, Press(verb, bead, harness or None, folder, changed or show, asked))
    if verb == "release" and held[bead].get("status") != "in_progress":
        raise Refused(f"{bead} is not in progress: there is nothing to release")
    if verb == "release" and held[bead].get("lease_expires_at"):
        raise Refused(f"{bead} is claimed with a lease: bd reclaim takes it once the lease is dead")
    try:
        status, said = ask(project, _CALLS[verb](bead))
    finally:
        show(project)
    return Answer(status == 0, said)


# The presses that send the task something: each starts the continue's count again.
_SENDS = ("resume", "try_again", "allow", "deny")


def _action(project: Path, press: Press) -> Answer:
    issue, data = offered(project, press.bead, press.verb)
    try:
        answer = _RUN[press.verb](project, issue, data, press)
    finally:
        show(project)
    if answer.done and press.verb in _SENDS:
        autocontinue.reset(project, press.bead)
    return answer


_RUN: dict[str, Callable[[Path, dict, dict, Press], Answer]] = {
    "start": start,
    "trust_start": start,
    "stop": stop,
    "resume": resume,
    "try_again": try_again,
    "allow": answer,
    "deny": answer,
    "cancel": cancel,
    "reopen": reopen,
    "terminal": hand_off,
    "review": review.request_review,
}

# The listeners of each moment hooks.py tells, in the order they are told. Each list is filled in place: hooks
# tells whatever its list holds when the moment comes.
hooks.STATUS[:] = [sent.status, review.status, autocontinue.status]
hooks.ENDED[:] = [review.ended, behind.ended, plans.ended, owed.ended, sent.ended]
hooks.REOPENED[:] = [plans.reopened, owed.reopened]
hooks.LOOKED[:] = [takeback.looked, owed.looked]
