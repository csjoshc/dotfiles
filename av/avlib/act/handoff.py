"""A task's session handed to a terminal (Copy attach command): `_terminal` releases the server's agent,
records the hand-off and answers the command `_attach` builds, which the panel puts on the clipboard.
Of the act modules it imports only press.
"""

from __future__ import annotations

import re
import shlex
from pathlib import Path

from avlib import acp, board, runs
from avlib.act.press import Answer, Refused, _Press, _run_of, _worktree

# A session id an attach command may name: the ids the harnesses give (UUIDs, `thread-...`), never a word a shell reads.
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
# What a Copy attach command marks the run with: the record's own value, under the name act has for it.
COPIED = runs.COPIED


def _attach(run: runs.Run, row: acp.Harness) -> str:
    """The command that takes the task's session up in a terminal: into the worktree, quoted for a POSIX shell,
    then the row's resume command, in a subshell. "" when the session id is not one a shell would read as one word.
    A row's `{prompt}` word is left out: the hand-off carries no first prompt.
    The subshell keeps the user's own shell out of the worktree once the TUI quits: a shell left there would make
    the clean-up after Merge keep the worktree (_using)."""
    if not _SESSION_ID.fullmatch(run.session):
        return ""
    resume = " ".join(shlex.quote(run.session if word == "{session}" else word) for word in row.resume or () if word != "{prompt}")
    return "(cd '" + run.worktree.replace("'", "'\\''") + "' && " + resume + ")"


def _terminal(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Copy attach command: release the server's agent, record the hand-off, and answer the command alone,
    which the panel puts on the clipboard. A task handed off already gets the same command again."""
    bead = press.bead
    why = board.no_terminal(issue, data)
    if why:
        raise Refused(why)
    run = _run_of(issue)
    if isinstance(run, Answer):
        return run
    if not run.session:
        return Answer(False, f"Nothing to copy: the agent on {bead} has no session yet.")
    command = _attach(run, acp.HARNESSES[run.harness or board.harness(issue)])
    if not command:
        return Answer(False, f"Nothing to copy: the session id of {bead} is not one a shell can be given.")
    restored = _worktree(project, run)
    if isinstance(restored, Answer):
        return restored
    if acp.holds(run.session) and isinstance(pid := acp.release(run.session), acp.Refusal):
        return Answer(False, f"Nothing to copy: its agent was not released: {pid.said}.")
    if not board.handed(issue):
        refused = runs.mark(project, bead, runs.TERMINAL, COPIED)
        if refused:
            # An unrecorded hand-off would leave the task Stopped while a TUI may write the session: a Resume would add a second writer.
            return Answer(False, f"The hand-off could not be recorded ({refused.said}), so nothing was copied; Resume continues it.")
    return Answer(True, command)
