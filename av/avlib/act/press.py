"""What every press shares: the one place the act modules start a process (`_run`, read by the others as `call`, and `_bd` over it),
what a call said, cut for the page (`ask`), the task and the run a press acts on (`beads`, `task`,
`offered`, `run_of`, `bring_back`), the refresh that follows a call (`show`), and what a press is and
answers (`Press`, `Answer`, `Refused`). The other act modules start a process only through here, as
`press.call(...)` or through `ask`, never through a name of their own, so a test that replaces `_run`
or `_bd` on this module replaces it for every press. Of the act modules it imports hooks alone, which
imports none itself.
"""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from avlib import board, core, pulls, runs
from avlib.act import hooks

TIMEOUT = 15  # seconds bd is given, and git to compare two commits it holds
FETCH_TIMEOUT = 30  # seconds a fetch is given: push_gate.py's, for the same network call
SAID_CAP = 500  # characters of bd's, git's or gh's answer that reach the page
MISMATCH = 13  # what bd exits with when `update --if-status` found another status, having written nothing
# What a stale Allow or Deny is told: the card it was pressed on is gone.
NOT_OPEN = "Nothing answered: the permission request you saw is no longer open"


class Refused(ValueError):
    """Nothing was written: the verb is not in the table, the tracker holds no such bead, the bead tracks
    no pull request gh can read, or a merge names no number."""


@dataclass(frozen=True)
class Answer:
    done: bool  # whether bd did it
    said: str  # what bd printed, or why it gave no answer


def _run(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one call in the project: its exit status and what it printed, its errors when it refused.
    The one place this module starts a process, and what tests replace. It raises what subprocess
    does; `step` and `merge` answer that."""
    # core.run replaces bytes that are not text: a diff of a file that is not UTF-8 is shown, not an exception.
    return core.run(argv, timeout, cwd=project)


def call(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """`_run`, for the other act modules: the binding tests replace stays the private one."""
    return _run(project, argv, timeout)


def _bd(project: Path, argv: list[str]) -> tuple[int, str]:
    """One bd call of a step. Tests of the steps replace this, as they replace board.inputs._bd."""
    return _run(project, argv, TIMEOUT)


def beads(project: Path) -> dict[str, dict]:
    """The project's beads by id, from the tracker's export, read as the board reads it."""
    exported = board.export(project)
    try:
        rows = [json.loads(line) for line in (exported or "").splitlines() if line.strip()]
        return {row["id"]: row for row in rows if row.get("_type", "issue") == "issue"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def show(project: Path, merged: bool = False) -> None:
    """Bring the project's board page up to date after a call that ran, whatever it answered: one
    refresh, as the board's watcher makes it, the sweep's fixes included. After a merge call the
    pulls the board keeps for a minute are dropped first, so gh is asked what became of the pull.
    The call is done by now and its answer is not this function's to change: a tracker that cannot be
    read, a page that cannot be written and anything a refresh raises all leave the page as it was."""
    try:
        if merged:
            board.page_path(project).with_name(pulls.CACHE).unlink(missing_ok=True)
        board.refresh(project, seen=lambda data: hooks.settle(project, data, show))
    except Exception:  # whatever it is: the next refresh tries again
        pass


@dataclass(frozen=True)
class Press:
    verb: str
    bead: str
    harness: str | None  # the harness a Start chose
    folder: str | None  # the folder a Trust and start showed
    changed: Callable[[Path], None]
    request: str | None = None  # the id of the permission request an Allow or a Deny answers, as the card showed it


def ask(project: Path, argv: list[str], timeout: float = TIMEOUT) -> tuple[int, str]:
    """One bd or gh call of a press: its exit status and what it said, cut for the page. A tool that
    cannot be started or does not answer is status -1 and says why."""
    try:
        status, printed = _bd(project, argv) if argv[0] == "bd" else _run(project, argv, timeout)
    except subprocess.TimeoutExpired:
        return -1, f"{argv[0]} did not answer within {timeout:g} seconds"
    except OSError as e:
        return -1, f"{argv[0]} could not be started: {e.strerror or e}"
    said = printed.strip()[:SAID_CAP]
    return status, said or ("" if status == 0 else f"{argv[0]} refused and said nothing")


def task(project: Path, bead: str) -> tuple[dict, dict]:
    """(the bead's row, the board's data) as a refresh reads them now. Raises Refused when the tracker
    cannot be read or no longer holds the bead."""
    got = board.collect(project)
    if got is None:
        raise Refused("the project's tracker could not be read")
    issue = next((i for i in got[1]["issues"] if i["id"] == bead), None)
    if issue is None:
        raise Refused("the project's tracker holds no such bead")
    return issue, got[1]


def offered(project: Path, bead: str, verb: str) -> tuple[dict, dict]:
    """`task`, once the task's state is found to offer `verb`. Start and Trust and start are one press:
    which of them runs is the chosen harness's trust to say. Raises Refused naming the state."""
    issue, data = task(project, bead)
    asked = {"start", "trust_start"} if verb in ("start", "trust_start") else {verb}
    if not asked & set(board.actions(issue, data)):
        state = board.state_word(board.task_state(issue, data))
        if verb in ("allow", "deny"):
            raise Refused(f"{NOT_OPEN}; {bead} is {state} now")
        raise Refused(f"{bead} is {state} now; {board.ACTIONS[verb][0]} is not one of its actions")
    return issue, data


def bring_back(project: Path, run: runs.Run) -> str | Answer:
    """The task's worktree brought back from its branch when it was removed: "" when it was there, a
    sentence saying it was brought back, or the Answer that it could not be."""
    if Path(run.worktree).exists():
        return ""
    back = runs.restore(project, run)
    if isinstance(back, runs.Refusal):
        return Answer(False, f"Its worktree could not be brought back from {run.branch}: {back.said}")
    return f"Its worktree was brought back on {run.branch}. "


def run_of(issue: dict) -> runs.Run | Answer:
    run = runs.read(issue)
    return run if run else Answer(False, f"{issue['id']} was not started from the board: it has no run to act on.")


# Temporary: the names the old act modules used, until they move to the new ones.
_Press = Press
_held = beads
_said = ask
_show = show
_task = task
_offered = offered
_run_of = run_of
_worktree = bring_back
