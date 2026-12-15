"""What every press shares: the one place the act modules start git or gh (`call`; bd is started by
avlib.tracker), what a call said, cut for the page (`ask`), the task and the run a press acts on
(`beads`, `task`, `offered`, `run_of`, `bring_back`), the refresh that follows a call (`show`), what a
press is and answers (`Press`, `Answer`, `Refused`), and the one thread that tells a task's status
changes (`status_changed`, `tell`). The other act modules start a process only through here, as
`press.call(...)` or through `ask`, so a test that replaces `call` on this module and `tracker.run`
replaces every process a press starts. Of the act modules it imports none: the refresh a press asks for
(`show`) is wired in by landing, the dispatch that runs presses, and the status listeners are wired in
by hooks through `set_status_listeners`. Press owns `status_changed`, the thread that tells changes and
`tell` itself; hooks only registers the getter press calls to read the STATUS list. That registration
is a runtime edge from press back to hooks - inverted through the setter, not removed - but statically
press imports no sibling and recompiles with none of them.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import core, passkey, runs, tracker
from avlib.board import inputs
from avlib.board import state as board_state

TIMEOUT = tracker.TIMEOUT  # seconds bd is given, and git to compare two commits it holds
FETCH_TIMEOUT = 30  # seconds a fetch is given: push_gate.py's, for the same network call
# Seconds a press waits for its job before it answers that the job runs on. Under the page's own
# wait for a post (av/web/src/api.js), so a Start whose agent opens slowly is never the page's
# timeout to report: the board follows the job by revision events. A job that refuses within it
# keeps its own sentence, so a fast refusal is never dressed as still running.
ANSWER_WAIT = 5.0
SAID_CAP = 500  # characters of bd's, git's or gh's answer that reach the page
MISMATCH = tracker.MISMATCH
# The most characters a press's bead may hold: the cap a board's shell cuts a press to.
BEAD_CAP = 200
# What a stale Allow or Deny is told: the card it was pressed on is gone.
NOT_OPEN = "Nothing answered: the permission request you saw is no longer open"
# What a Start with no passkey is told: where one comes from, both in a terminal and on the board.
ENROL = ("Start needs your passkey, and none is registered yet: run `av passkey register` in a terminal, "
         "or register one from a merge dialog's Register a passkey")


# Nothing was written: the verb is not in the table, the tracker holds no such bead, the bead tracks
# no pull request gh can read, or a merge names no number. The one refusal class is core.Refused.
Refused = core.Refused


@dataclass(frozen=True)
class Answer:
    done: bool  # whether bd did it
    said: str  # what bd printed, or why it gave no answer


# The jobs running by (project, bead, verb): a press keeps its entry while it runs, so a second press
# is told so instead of reading a state the first one is moving.
_JOBS: set[tuple[str, str, str]] = set()
_JOBS_LOCK = threading.Lock()


def running(project: Path, bead: str, verb: str) -> bool:
    """Whether `verb`'s job runs on `bead` in `project` now."""
    with _JOBS_LOCK:
        return (str(project), bead, verb) in _JOBS


def claim(project: Path, bead: str, verb: str) -> bool:
    """Record that `verb`'s job runs on `bead`; False when one already does, which runs nothing more."""
    with _JOBS_LOCK:
        key = (str(project), bead, verb)
        if key in _JOBS:
            return False
        _JOBS.add(key)
        return True


def release(project: Path, bead: str, verb: str) -> None:
    """Forget the job of `verb` on `bead`: it is no longer running."""
    with _JOBS_LOCK:
        _JOBS.discard((str(project), bead, verb))


def call(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
    """Run one git or gh call in the project: its exit status and what it printed, its errors when it
    refused. The one place the act modules start either, and what tests replace. It raises what
    subprocess does; `step` and `merge` answer that."""
    # core.run replaces bytes that are not text: a diff of a file that is not UTF-8 is shown, not an exception.
    return core.run(argv, timeout, cwd=project)


def beads(project: Path) -> dict[str, dict]:
    """The project's beads by id, from the tracker's export, read as the board reads it. A row that is not a
    bead with an id is skipped. Raises Refused when the tracker cannot be read."""
    exported = tracker.export(project)
    if exported is None:
        raise Refused("the project's tracker could not be read")
    held = {}
    for line in exported.splitlines():
        try:
            row = json.loads(line) if line.strip() else None
        except ValueError:
            continue
        if isinstance(row, dict) and isinstance(row.get("id"), str) and row.get("_type", "issue") == "issue":
            held[row["id"]] = row
    return held


# The refresh `show` asks for, wired by landing when it is imported (see `set_refresh`). Landing
# is the one dispatch every board press goes through, so a production press always finds it set.
# A caller reaching show() without landing (a submodule used alone) is told once, loudly, instead
# of silently leaving the page as it was.
_refresh: Callable[..., bool] | None = None
_warned_unwired = False


def set_refresh(refresh: Callable[..., bool]) -> None:
    """Landing wires the board refresh a press asks for (refresher.refresh) here, at its import."""
    global _refresh
    _refresh = refresh


def show(project: Path) -> None:
    """Bring the project's board page up to date after a call that ran, whatever it answered: the
    refresh landing wired (`_refresh`, refresher.refresh), a board whose watcher runs looked at all
    the same. With no refresh wired (landing never imported) the ask is logged once and the page
    is left as it was. The call is done by now and its answer is not this function's to change: a
    refresh that fails is said in the log, and like a board directory that cannot be written,
    leaves the page as it was."""
    global _warned_unwired
    if _refresh is None:
        if not _warned_unwired:
            _warned_unwired = True
            print("av: press.show called with no refresh wired (landing not imported); "
                  "the board page was not refreshed", flush=True)
        return
    _refresh(project, seen=True)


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
        status, printed = tracker.run(project, argv) if argv[0] == "bd" else call(project, argv, timeout)
    except subprocess.TimeoutExpired:
        return -1, f"{argv[0]} did not answer within {timeout:g} seconds"
    except OSError as e:
        return -1, f"{argv[0]} could not be started: {e.strerror or e}"
    said = printed.strip()[:SAID_CAP]
    return status, said or ("" if status == 0 else f"{argv[0]} refused and said nothing")


def named(bead: object) -> str:
    """`bead`, when it could be an id the tracker holds, before the tracker is read: text, within
    `BEAD_CAP`, and no leading dash, which bd reads as a flag. Raises Refused as for a bead the tracker
    does not hold. Whether it holds it is `task`'s to say, by the whole id: bd resolves part of one."""
    if not isinstance(bead, str) or not bead or len(bead) > BEAD_CAP or bead.startswith("-"):
        raise Refused("the project's tracker holds no such bead")
    return bead


def task(project: Path, bead: str) -> tuple[dict, dict]:
    """(the bead's row, the board's data) as a refresh reads them now. Raises Refused when the tracker
    cannot be read or no longer holds the bead."""
    got = inputs.collect(project)
    if got is None:
        raise Refused("the project's tracker could not be read")
    issue = board_state.issue_of(got[1], bead)
    if issue is None:
        raise Refused("the project's tracker holds no such bead")
    return issue, got[1]


def enrolled() -> None:
    """Refuse a board's Start while no passkey is registered: an agent runs only for an owner who could
    merge what it lands. The board's Start route asks this; act.start itself (and resume or try_again)
    does not. Raises Refused with the ways to register one."""
    if not passkey.registered():
        raise Refused(ENROL)


def passkey_registered() -> bool:
    """Whether the owner has a passkey: a Start's plan prompts for one while it is False."""
    return passkey.registered()


def offered(project: Path, bead: str, verb: str) -> tuple[dict, dict]:
    """`task`, once the task's state is found to offer `verb`. Start and Trust and start are one press:
    which of them runs is the chosen harness's trust to say. Raises Refused naming the state."""
    issue, data = task(project, bead)
    asked = {"start", "trust_start"} if verb in ("start", "trust_start") else {verb}
    if not asked & set(board_state.actions(issue, data)):
        state = board_state.state_word(board_state.task_state(issue, data))
        if verb in ("allow", "deny"):
            raise Refused(f"{NOT_OPEN}; {bead} is {state} now")
        raise Refused(f"{bead} is {state} now; {board_state.ACTIONS[verb][0]} is not one of its actions")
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


# --- the status teller ------------------------------------------------------------------------
# acp calls a task's callbacks from its own threads, so a listener that waits would hold the agent's
# messages: one thread tells the STATUS listeners, one change after another in the order they were
# told. A thread for each change could hand two changes of one task over out of order. That thread
# serves every task; a listener that waits, on gh or on a session, starts a thread of its own. acp does
# not pass the status, so two changes told at nearly the same moment can both carry the later one: a
# listener acts on the status it is given, and reads again before it writes.

# The STATUS listeners as hooks reads them now, through the getter hooks registers with
# `set_status_listeners` at its import; None until hooks loads, and a change told meanwhile waits
# in _CHANGES for the getter instead of vanishing.
_status_listeners: Callable[[], Sequence[Callable[[Path, str, dict | None], None]]] | None = None
# Set when hooks registers the getter: the teller waits for it rather than dropping a change told
# before, which is what a process that loaded lifecycle alone would otherwise lose.
_STATUS_WIRED = threading.Event()


def set_status_listeners(listeners: Callable[[], Sequence[Callable[[Path, str, dict | None], None]]]) -> None:
    """Hooks wires the getter press reads for the STATUS list when it loads (`hooks._listeners("STATUS")`
    there, re-read by name at each tell so a replaced hooks.STATUS is the list told)."""
    global _status_listeners
    _status_listeners = listeners
    _STATUS_WIRED.set()

# The status changes not told yet, oldest first, and the one thread that tells them, started at the first.
_CHANGES: queue.SimpleQueue[tuple[Path, str, dict | None]] = queue.SimpleQueue()
_TELLER: threading.Thread | None = None
_START = threading.Lock()


def tell(name: str, told: Sequence[Callable[..., Any]], *args: Any) -> list[str]:
    """Tell each of `told`, the list `name`, in order, and answer the sentences they answered."""
    said: list[str] = []
    for listener in told:
        try:
            said += listener(*args) or []
        except Exception as e:  # a listener's failure is not the press's, nor the next listener's
            where = f"{getattr(listener, '__module__', '?')}.{getattr(listener, '__qualname__', listener)}"
            print(f"av: a listener of {name} failed ({where}): {e!r}", flush=True)
    return said


def teller() -> threading.Thread | None:
    """The thread telling changes, or None before the first: a test leaves it out of the threads it started."""
    return _TELLER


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
        # No change is dropped: a process that has not loaded hooks yet keeps it queued until its
        # getter arrives, as a process that always imported hooks did before the cut.
        _STATUS_WIRED.wait()
        assert _status_listeners is not None  # set together with _STATUS_WIRED
        tell("STATUS", _status_listeners(), *change)
