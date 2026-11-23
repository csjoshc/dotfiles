"""A task's session handed to a terminal (Copy attach command): `_terminal` releases the server's agent,
records the hand-off and answers the command `_attach` builds, which the panel puts on the clipboard.

It tells the take-back (takeback.py) what the released agent left running from a terminal a pasted command
started (`pasted`): that agent led a process group and a session, each hand-off keeps which agent it released
(`_RELEASED`), and a listing of a worktree's processes says who leads each (`Process`, which lifecycle.py's
listing makes through `process`).

Of the act modules it imports only press.
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path

from avlib import acp, board, runs
from avlib.act.press import Answer, Refused, _Press, _run_of, _worktree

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
# The agent each hand-off released, by (project, bead): the pid acp.release answered, which led a process group
# and a session (acp._spawn), so what that agent left running is told from a terminal by them. 0 for a
# hand-off that released none. Kept in this process alone: a hand-off an earlier server made names none here.
_RELEASED: dict[tuple[str, str], int] = {}


class Process(tuple[str, int]):
    """A process as a listing of a worktree's processes names it, (name, pid), which also says who leads it:
    `leaders` is (its process group, its session), None when the system would not say, the process having
    ended since it was listed. A listing of plain (name, pid) pairs, as a test gives one, says of no process
    who leads it."""

    leaders: tuple[int, int] | None

    def __new__(cls, name: str, pid: int, leaders: tuple[int, int] | None) -> Process:
        made = super().__new__(cls, (name, pid))
        made.leaders = leaders
        return made


def process(name: str, pid: int) -> Process:
    """The process `pid` for a listing, with who leads it as the system says now."""
    try:
        return Process(name, pid, (os.getpgid(pid), os.getsid(pid)))
    except OSError:  # it ended since it was listed
        return Process(name, pid, None)


def pasted(project: Path, bead: str, users: list[tuple[str, int]]) -> bool:
    """Whether one of `users`, the processes that work in the worktree of the handed-off `bead`, may be what a
    pasted command started. What the agent the hand-off released left running is not: a process of the group
    or the session that agent led, or one that ended before the system said who leads it, which the next look
    asks again. And none is one when this server does not know which agent was released, the hand-off being
    an earlier server's: what that agent left cannot be told from a terminal then."""
    agent = _RELEASED.get((str(project), bead))
    if agent is None:
        return False
    return any(not isinstance(user, Process) or (user.leaders is not None and agent not in user.leaders) for user in users)


def _attach(run: runs.Run, row: acp.Harness, prompt: str = "") -> str:
    """The command that takes the task's session up in a terminal: into the worktree, quoted for a POSIX shell,
    then the row's resume command, in a subshell. "" when the session id is not one a shell would read as one word.
    A row's `{prompt}` word takes `prompt`, quoted as one shell word, and is left out when there is none.
    The subshell keeps the user's own shell out of the worktree once the TUI quits: a shell left there would make
    the clean-up after Merge keep the worktree (_using)."""
    if not _SESSION_ID.fullmatch(run.session):
        return ""
    resume = " ".join(
        shlex.quote(run.session if word == "{session}" else prompt if word == "{prompt}" else word)
        for word in row.resume or ()
        if word != "{prompt}" or prompt
    )
    return "(cd '" + run.worktree.replace("'", "'\\''") + "' && " + resume + ")"


def _release(project: Path, issue: dict, session: str) -> acp.Refusal | None:
    """Release the agent this server holds on `session`, and note which agent the hand-off released
    (`_RELEASED`): before the hand-off is recorded, so a look that finds the record finds its agent too. A
    press that makes the hand-off and holds no agent notes that it released none, unless an earlier press of
    the same hand-off released one; one that copies the command of an earlier hand-off again notes nothing.
    None, or why the agent was not released."""
    key = (str(project), issue["id"])
    if acp.holds(session):
        pid = acp.release(session)
        if isinstance(pid, acp.Refusal):
            return pid
        _RELEASED[key] = pid
    elif not board.handed(issue):
        _RELEASED.setdefault(key, 0)
    return None


def _terminal(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Copy attach command: release the server's agent, record the hand-off, and answer the command alone,
    which the panel puts on the clipboard. A task handed off already gets the same command again, read from
    its marker: `cut` carries the continue prompt, any other value the plain command."""
    bead = press.bead
    why = board.no_terminal(issue, data)
    if why:
        raise Refused(why)
    run = _run_of(issue)
    if isinstance(run, Answer):
        return run
    if not run.session:
        return Answer(False, f"Nothing to copy: the agent on {bead} has no session yet.")
    marker = runs.marker(issue)
    if marker:
        cut = marker == CUT
    else:
        # Read before release: after it the agent is gone from the table.
        cut = (acp.status(run.session) or {}).get("status") in _TURN
    command = _attach(run, acp.HARNESSES[run.harness or board.harness(issue)], CONTINUE_TEXT if cut else "")
    if not command:
        return Answer(False, f"Nothing to copy: the session id of {bead} is not one a shell can be given.")
    restored = _worktree(project, run)
    if isinstance(restored, Answer):
        return restored
    if held := _release(project, issue, run.session):
        return Answer(False, f"Nothing to copy: its agent was not released: {held.said}.")
    if not board.handed(issue):
        refused = runs.mark(project, bead, runs.TERMINAL, CUT if cut else COPIED)
        if refused:
            # An unrecorded hand-off would leave the task Stopped while a TUI may write the session: a Resume would add a second writer.
            return Answer(False, f"The hand-off could not be recorded ({refused.said}), so nothing was copied; Resume continues it.")
    return Answer(True, command)
