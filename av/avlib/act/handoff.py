"""A task's session handed to a terminal (Copy attach command): `hand_off` records the hand-off, releases
the server's agent and answers the command `_attach` builds, which the panel puts on the clipboard.
`reclaim` forgets a hand-off that was never pasted, once it is older than `runs.HANDOFF_AGED`.

It tells the take-back (takeback.py) what the released agent left running from a terminal a pasted command
started (`pasted`): that agent led a process group and a session, each hand-off keeps which agent it released
(`_RELEASED`), and a listing of a worktree's processes says who leads each (`procs.Process`).

Of the act modules it imports only press.
"""

from __future__ import annotations

import re
import shlex
from datetime import UTC, datetime
from pathlib import Path

from avlib import procs, runs
from avlib.acp import harnesses, supervisor
from avlib.act.press import Answer, Press, Refused, bring_back, run_of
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


def _release(project: Path, issue: dict, session: str) -> supervisor.Refusal | None:
    """Release the agent this server holds on `session`, and note which agent the hand-off released
    (`_RELEASED`): after the hand-off is recorded, so a look between the two finds the record with no
    released agent and marks nothing attached (a delay, never a false take-back). A
    press that makes the hand-off and holds no agent notes that it released none, unless an earlier press of
    the same hand-off released one; one that copies the command of an earlier hand-off again notes nothing.
    None, or why the agent was not released."""
    key = (str(project), issue["id"])
    if supervisor.holds(session):
        pid = supervisor.release(session)
        if isinstance(pid, supervisor.Refusal):
            return pid
        _RELEASED[key] = pid
    elif not state.handed(issue):
        _RELEASED.setdefault(key, 0)
    return None


def _recorded(project: Path, bead: str) -> None:
    """The marker outlives a restart: when it was written is kept beside it, so an aged hand-off can
    be named. A failure here changes nothing the press did."""
    if late := runs.hand_off(project, bead, datetime.now(UTC).isoformat()):
        print(f"av: {bead}: when it was handed off was not kept ({late.said})", flush=True)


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


def _record_then_release(project: Path, issue: dict, run: runs.Run, cut: bool) -> Answer | None:
    """Record the hand-off, then release the agent it is of; an Answer says what stopped it, the command
    being one the caller answers to copy by hand. The record comes first: a command bd would not record
    is one the panel may never copy, so its agent stays held."""
    bead = issue["id"]
    written = not state.handed(issue)
    if written:
        refused = runs.mark(project, bead, runs.TERMINAL, CUT if cut else COPIED)
        if refused:
            # An unrecorded hand-off would leave the task Stopped while a TUI may write the session: a Resume would add a second writer.
            return Answer(False, f"The hand-off could not be recorded ({refused.said}), so nothing was copied and its agent is still held.")
        _recorded(project, bead)
    held = _release(project, issue, run.session)
    if held is None:
        return None
    if written and (kept := runs.forget(project, bead, [runs.TERMINAL, runs.HANDOFF_AT])):
        # The task would read handed with its agent still running: two writers on one session.
        print(f"av: {bead}: its agent was not released and its hand-off could not be forgotten ({kept.said})", flush=True)
    return Answer(False, f"Nothing was copied: its agent was not released: {held.said}.")


def hand_off(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Copy attach command: record the hand-off, release the server's agent, and answer the command alone,
    which the panel puts on the clipboard. A task handed off already gets the same command again, read from
    its marker: `cut` carries the continue prompt, any other value the plain command.

    A hand-off that could not be recorded or released leaves its agent held, and the answer carries the
    command to copy by hand."""
    bead = press.bead
    why = state.no_terminal(issue, data)
    if why:
        raise Refused(why)
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    if not run.session:
        return Answer(False, f"Nothing to copy: the agent on {bead} has no session yet.")
    marker = runs.marker(issue)
    if marker:
        cut = marker == CUT
    else:
        # Read before release: after it the agent is gone from the table.
        cut = (supervisor.status(run.session) or {}).get("status") in _TURN
    command = _attach(run, harnesses.HARNESSES[run.harness or state.harness(issue)], CONTINUE_TEXT if cut else "")
    if not command:
        return Answer(False, f"Nothing to copy: the session id of {bead} is not one a shell can be given.")
    restored = bring_back(project, run)
    if isinstance(restored, Answer):
        return restored
    stopped = _record_then_release(project, issue, run, cut)
    if stopped:
        # Only a command with no agent behind it may be pasted: a held session would get a second writer.
        if supervisor.holds(run.session):
            return stopped
        return Answer(False, f"{stopped.said} The command, to copy by hand: {command}")
    return Answer(True, command)
