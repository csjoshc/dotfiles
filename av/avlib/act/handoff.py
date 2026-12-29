"""The browser copies a run reference before confirming the handoff. The CLI resolves it only
after release. Direct callers and Open get the resume command or link after the same release.
Open answers no link where the hand-off could not be recorded or its agent not released: a link launched
then would open a second writer on a held session.
`reclaim` forgets a hand-off that was never pasted, once it is older than `runs.HANDOFF_AGED`.

It tells the take-back (takeback.py) what the released agent left running from a terminal a pasted command
started (`pasted`): that agent led a process group and a session, each hand-off keeps which agent it released
(`_RELEASED`), and a listing of a worktree's processes says who leads each (`procs.Process`).

Of the act modules it imports only press.
"""

from __future__ import annotations

import re
import shlex
import weakref
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from avlib import procs, runs
from avlib.acp import harnesses, supervisor
from avlib.act.press import Answer, Press, Refused, beads, bring_back, claim, named, offered, release, run_of, show
from avlib.board import state

# A session id an attach command may name: the ids the harnesses give (UUIDs, `thread-...`), never a word a shell reads.
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
# What a Copy attach command marks the run with: the record's own values, under the names act has for them.
COPIED = runs.COPIED
CUT = runs.CUT
# The prompt a copied command hands the TUI when the hand-off cut a turn: the terminal it opens in
# picks the turn up instead of showing a conversation that stopped mid-way.
CONTINUE_TEXT = "Continue where you left off."
# The statuses of a held agent whose turn a release would cut; an idle, starting or failed agent has none.
_TURN = ("working", "waiting")
# The agent each hand-off released, by (project, bead): the pid supervisor.release answered, which led a process group
# and a session (supervisor._spawn), so what that agent left running is told from a terminal by them. 0 for a
# hand-off that released none. Kept in this process alone: a hand-off an earlier server made names none here.
_RELEASED: dict[tuple[str, str], int] = {}


def pasted(project: Path, bead: str, users: list[tuple[str, int]]) -> bool:
    """Whether one of `users`, the processes that work in the worktree of the handed-off `bead`, may be what a
    pasted command started. What the agent the hand-off released left running is not: a process of the group
    or the session that agent led, or one that ended before the system said who leads it, which the next look
    asks again. And none is one when this server does not know which agent was released, the hand-off being
    an earlier server's: what that agent left cannot be told from a terminal then."""
    agent = _RELEASED.get((str(project), bead))
    if agent is None:
        return False
    return any(not isinstance(user, procs.Process) or (user.leaders is not None and agent not in user.leaders) for user in users)


def _attach(run: runs.Run, row: harnesses.Harness, prompt: str = "") -> str:
    """The command that takes the task's session up in a terminal: into the worktree, quoted for a POSIX shell,
    then the row's resume command, in a subshell. "" when the session id is not one a shell would read as one word.
    A row's `{prompt}` word takes `prompt`, quoted as one shell word, and is left out when there is none.
    The subshell keeps the user's own shell out of the worktree once the TUI quits: a shell left there would make
    the clean-up after Merge keep the worktree (procs.users)."""
    if not _SESSION_ID.fullmatch(run.session):
        return ""
    resume = " ".join(
        shlex.quote(run.session if word == "{session}" else prompt if word == "{prompt}" else word)
        for word in row.resume or ()
        if word != "{prompt}" or prompt
    )
    return "(cd '" + run.worktree.replace("'", "'\\''") + "' && " + resume + ")"


def _end_copy(session, owner):
    if owner is None:
        return supervisor.release(session)
    expected = owner()
    if expected is None:
        return supervisor.Refusal("the session owner changed")
    return supervisor.release(session, expected=expected)


def _release(project: Path, issue: dict, session: str, owner=None) -> supervisor.Refusal | None:
    """Release the agent this server holds on `session`, and note which agent the hand-off released
    (`_RELEASED`): after the hand-off is recorded, so a look between the two finds the record with no
    released agent and marks nothing attached (a delay, never a false take-back). A
    press that makes the hand-off and holds no agent notes that it released none, unless an earlier press of
    the same hand-off released one; one that copies the command of an earlier hand-off again notes nothing.
    None, or why the agent was not released."""
    key = (str(project), issue["id"])
    if supervisor.holds(session):
        pid = _end_copy(session, owner)
        if isinstance(pid, supervisor.Refusal):
            return pid
        _RELEASED[key] = pid
    elif not state.handed(issue):
        _RELEASED.setdefault(key, 0)
    return None


def _aged(issue: dict, now: datetime | None = None) -> bool:
    """Whether a handed-off task's command has gone unpasted long enough to reclaim: `runs.HANDOFF_AGED`
    since its hand-off was recorded. A task with no time on record counts as aged, so one from before
    the time was kept is not left handed forever."""
    age = runs.handoff_age(issue, now)
    return age is None or age >= runs.HANDOFF_AGED


def reclaim(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Reclaim a hand-off that was never pasted: forget its marker and its time, so the board holds
    the task again and Copy attach command makes a fresh one. Refused while it is younger than
    `runs.HANDOFF_AGED`, since a terminal may still be about to take the command it copied, and while
    anything works in its worktree, which may be that terminal before a look marks it."""
    bead = press.bead
    if runs.marker(issue) not in (COPIED, CUT):
        return Answer(False, f"{bead} is not waiting on a copied command: a terminal has it, or took it.")
    if not _aged(issue):
        return Answer(False, f"The hand-off on {bead} is not old enough to reclaim: copy its command again, or Resume it.")
    run = runs.read(issue)
    users = procs.users(Path(run.worktree)) if run else []
    if isinstance(users, str):
        return Answer(False, f"Nothing was reclaimed: {users}.")
    if users:
        # A terminal may be there before the next look marks it: reclaim only what nothing works in.
        return Answer(False, "Nothing was reclaimed: a process still works in its worktree; quit it there first.")
    if refused := runs.forget(project, bead, [runs.TERMINAL, runs.HANDOFF_AT]):
        return Answer(False, f"Its hand-off could not be forgotten ({refused.said}), so it stays handed to a terminal.")
    return Answer(True, f"The hand-off on {bead} was reclaimed: the board holds it again.")


def _begin(project: Path, issue: dict, cut: bool):
    bead = issue["id"]
    if runs.marks(issue).get(runs.HANDOFF_AT):
        if failed := runs.forget(project, bead, [runs.HANDOFF_AT]):
            return failed
    return runs.mark(project, bead, runs.TERMINAL, CUT if cut else COPIED)


def _publish(project: Path, bead: str, at: str) -> Answer | None:
    # Publish the clipboard reference only after the session has no writer.
    if runs.hand_off(project, bead, at or datetime.now(UTC).isoformat()):
        return Answer(False, "Could not enable the attach command. Resume from the board.")
    return None


def _record_then_release(project: Path, issue: dict, run: runs.Run, cut: bool, word: str = "copied", *, at="", owner=None) -> Answer | None:
    """Record the hand-off, then release the agent it is of; an Answer says what stopped it, in `word`'s
    terms (copied, opened). The record comes first: a command bd would not record
    is one the panel may never copy, so its agent stays held."""
    bead = issue["id"]
    written = not state.handed(issue)
    if written:
        refused = _begin(project, issue, cut)
        if refused:
            # An unrecorded hand-off would leave the task Stopped while a TUI may write the session: a Resume would add a second writer.
            return Answer(False, f"The hand-off could not be recorded ({refused.said}), so nothing was {word} and its agent is still held.")
    held = _release(project, issue, run.session, owner)
    if held is None:
        return _publish(project, bead, at) if written else None
    if written and (kept := runs.forget(project, bead, [runs.TERMINAL, runs.HANDOFF_AT])):
        # The task would read handed with its agent still running: two writers on one session.
        print(f"av: {bead}: its agent was not released and its hand-off could not be forgotten ({kept.said})", flush=True)
    return Answer(False, f"Nothing was {word}: its agent was not released: {held.said}.")


def _command(run: runs.Run, row: harnesses.Harness, cut: bool, bead: str) -> str | Answer:
    """The copied command for `run`: "" from `_attach` is a session id no shell may be given."""
    command = _attach(run, row, CONTINUE_TEXT if cut else "")
    if not command:
        return Answer(False, f"Nothing to copy: the session id of {bead} is not one a shell can be given.")
    return command


def _hand_off(project: Path, issue: dict, data: dict, press: Press,
              render: Callable[[runs.Run, harnesses.Harness, bool, str], str | Answer],
              opened: bool = False) -> Answer:
    """Record the hand-off, release the server's agent, and answer what `render` makes of the run: the
    command for Copy attach command, the link for Open. A task handed off already is handed off again
    by neither: its marker says whether its turn was cut (`cut` carries the continue prompt/word), and
    an agent still held is released before either answer, so neither answer can open a second writer.

    A hand-off that could not be recorded or released leaves its agent held. Neither action returns a launch command on failure."""
    bead = press.bead
    why = state.no_terminal(issue, data)
    if why:
        raise Refused(why)
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    if not run.session:
        return Answer(False, f"Nothing to {'open' if opened else 'copy'}: the agent on {bead} has no session yet.")
    marker = runs.marker(issue)
    if marker:
        cut = marker == CUT
    else:
        # Read before release: after it the agent is gone from the table.
        cut = (supervisor.status(run.session) or {}).get("status") in _TURN
    row = harnesses.HARNESSES[run.harness or state.harness(issue)]
    rendered = render(run, row, cut, bead)
    if isinstance(rendered, Answer):
        return rendered
    restored = bring_back(project, run)
    if isinstance(restored, Answer):
        return restored
    stopped = _record_then_release(project, issue, run, cut, "opened" if opened else "copied")
    if stopped:
        return stopped
    return Answer(True, rendered)


def hand_off(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Copy attach command: hand the session to a terminal and answer the command alone, which the
    panel puts on the clipboard."""
    return _hand_off(project, issue, data, press, _command)


def open_in_terminal(project: Path, issue: dict, data: dict, press: Press,
                     render: Callable[[runs.Run, harnesses.Harness, bool, str], str | Answer]) -> Answer:
    """Open: the same hand-off, answered with what `render` makes of the run (the av-attach link, supplied
    by landing's dispatch so this module reads no attach module), so the terminal it opens is the only
    writer. Where the hand-off cannot land, no link is answered."""
    return _hand_off(project, issue, data, press, render, opened=True)


# One outstanding copy per task. A newer prepare supersedes a lost clipboard response.
_COPIES: dict[tuple[Path, str], tuple] = {}


def clipboard(project: Path, task: object, copy: object) -> dict:
    bead = named(task)
    if not claim(project, bead, "terminal"):
        raise Refused("Another copy is in progress.")
    try:
        issue, data = offered(project, bead, "terminal")
        return _copy(project, issue, data, copy)
    finally:
        release(project, bead, "terminal")


def _resumable(issue: dict, data: dict) -> runs.Run:
    run = runs.read(issue)
    if not run or not _SESSION_ID.fullmatch(run.session) or state.no_terminal(issue, data):
        raise Refused("No resumable session. Refresh the card.")
    return run


def _identity(session):
    agent = supervisor.holding(session)
    return weakref.ref(agent) if agent else _no_owner


def _copy(project: Path, issue: dict, data: dict, copy: object) -> dict:
    bead = issue["id"]
    run = _resumable(issue, data)
    key = project, bead
    owner = _identity(run.session)
    if state.handed(issue):
        return _recopy(project, issue, copy, run)
    if copy == "prepare":
        at = datetime.now(UTC).isoformat()
        _COPIES[key] = (at, run, owner)
        return {"done": True, "said": runs.attach_command(str(project), bead, run, at), "confirm": at}
    if _COPIES.get(key) != (copy, run, owner):
        raise Refused("The session changed. Retry Copy.")
    del _COPIES[key]
    try:
        return _confirm(project, issue, run, copy, owner)
    finally:
        show(project)


def _recopy(project: Path, issue: dict, copy: object, run: runs.Run) -> dict:
    at = runs.marks(issue).get(runs.HANDOFF_AT)
    if copy != "prepare" or not at or supervisor.holds(run.session) or runs.marker(issue) not in (COPIED, CUT):
        raise Refused("Check the existing handoff before copying again.")
    return {"done": True, "said": runs.attach_command(str(project), issue["id"], run, at)}


def _no_owner():
    return None


def _check_writers(run: runs.Run, owner) -> None:
    users = procs.users(Path(run.worktree))
    if isinstance(users, str):
        raise Refused(f"Cannot check for another writer: {users}")
    agent = owner()
    pid = agent.process.pid if agent else None
    for user in procs.blockers(users):
        if user[1] != pid and pid not in (getattr(user, "leaders", None) or ()):
            raise Refused("Quit the other session first: another writer is in the worktree.")


def _confirm(project, issue, run, at, owner):
    restored = bring_back(project, run)
    if isinstance(restored, Answer):
        raise Refused(restored.said)
    _check_writers(run, owner)
    cut = (supervisor.status(run.session) or {}).get("status") in _TURN
    stopped = _record_then_release(project, issue, run, cut, at=at, owner=owner)
    return {"done": stopped is None, "said": stopped.said if stopped else ""}


def _ticket_run(issue: dict, ticket: str) -> runs.Run | None:
    at = runs.marks(issue).get(runs.HANDOFF_AT)
    run = runs.read(issue)
    return run if run and at and runs.attach_id(run, at) == ticket else None


def still_handed(project: Path, bead: str, ticket: str) -> bool:
    # Entering the worktree can make the watcher mark this very paste attached.
    issue = beads(project).get(named(bead), {})
    return runs.marker(issue) in (COPIED, CUT, runs.ATTACHED) and _ticket_run(issue, ticket) is not None


def pasted_command(project: Path, bead: str, ticket: str) -> tuple[Path, str] | None:
    """Resolve only the confirmed run. Reclaim, resume and a new run invalidate the command."""
    issue = beads(project).get(named(bead), {})
    marker = runs.marker(issue)
    run = _ticket_run(issue, ticket)
    if not run or marker not in (CUT, COPIED):
        return None
    row = harnesses.HARNESSES.get(state.harness(issue))
    if not row or not row.resume:
        return None
    command = _attach(run, row, CONTINUE_TEXT if marker == CUT else "")
    return (Path(run.worktree), command) if command else None
