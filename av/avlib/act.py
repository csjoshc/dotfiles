"""What the av server writes: the actions of a board's tasks, the one `bd` call each fix in Needs
attention runs, and the merge of a pull request a task tracks.

Every write the server makes goes through this module (and the `runs` and `acp` modules it calls), and
server.py only routes and checks who asks. A press names a verb and a bead id the project's tracker
holds, and nothing else a page wrote reaches a call: a Start may name a harness of acp's table, which is
checked against it, a Trust and start the folder the panel showed, and an Allow or a Deny the permission
request the card showed, each compared and never run. Two presses carry text the user typed in av's panel,
and they alone: a Reply's reaches a call only as a request filed on the task's subject (deliver), the path a
comment takes; a New task's title and details reach `bd create` as the values of its options, each one
element of one argv and never read by a shell, after `create` checked them against their rules.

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
  panel puts on the clipboard. The hand-off is recorded (board.TERMINAL, "copied") and the task shows
  Handed to a terminal until Resume takes it back. A Reply reaches the TUI through the harness's own
  delivery (deliver, harness.py), since no agent of the server holds the session. Where the row has no
  resume command, a press is refused with the reason the board shows (board.no_terminal). No terminal
  tab is opened: terminal.py is kept for a later button.
- Stop ends the agent; the task shows Stopped. Resume continues its session in its harness, the
  worktree brought back from its branch when it was removed; when the conversation cannot be
  continued a fresh agent is briefed from the task's notes and its changes, and the answer says so.
- Try again starts a failed start again, or sends a failed turn's message again.
- Allow and Deny answer the permission request the task's agent waits on, the one the card showed and
  no newer one, with its once-only options (acp.card); a request no longer open answers nothing.
- Reply files its text on the task's subject, bound to the task's session, so it reaches the agent as a
  prompt (next, during a turn); a task with a run and no agent has its session resumed for it first, so the
  reply is the agent's next message. View changes writes the task's diff, uncommitted changes included, as
  a page beside its subject and bound to the same session, and answers its address.
- New task creates an open task from a title and details, with the harness the panel picked kept in its
  metadata (`av_harness`) when it is not the default, so Start preselects it; the task shows Ready.
- Cancel, from the panel's Confirm alone, stops the agent, closes the task's open pull request, removes
  its worktree unless files there are not committed or a process still works in it (`_using`), keeps its
  branch, and closes the task with board.CANCEL_REASON. Reopen opens it again, its worktree brought back when it has a run.

While an agent runs, its task's update time moves once an hour (`HEARTBEAT`), so the sweep's
stale-claim rule never releases a task whose agent is alive.

A fix of Needs attention (`_CALLS`) is one bd call, undone by bd itself, which is why one press runs it.

A merge is not undone. `merge` runs gh's merge call only for the number of the pull the task tracks
as the board finds it (the tracker's own ref, else the pull on its run's branch), after reading the
pull again and checking it, and server.py reaches it only from the Confirm button of av's own panel.
Nothing a page says but a bead id is part of it. A local process can post what that button posts, so
the Confirm is not proof of who pressed it: the last thing before the call is the owner's passkey
(passkey.py), an assertion over a challenge issued for that pull's repo, number and head.

A merge that answered done is followed by its clean-up (`_cleaned`), each step a sentence and never an
exception: the task's agent is ended; its worktree is torn down with its local branch (runs.teardown),
unless the agent would not end, a process still works in it (`_using`) or files there are not committed;
its branch is deleted on origin, and
only a branch named for the task (`task/<bead>`); then `fast_forward`: one fast-forward-only pull in the
project's primary checkout, or a sentence saying why that checkout was left alone. The pull moves a
branch only forward to what origin holds, and the push deletes only the task's own branch.

A press whose call ran brings the project's board page up to date before it answers (`_show`), so
the open board shows it with no watcher running: the server's directory watch reloads the page.
"""

from __future__ import annotations

import ctypes
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from avlib import acp, board, deliver, diff, kinds, passkey, pulls, registry, runs

TIMEOUT = 15  # seconds bd is given, and git to compare two commits it holds
FETCH_TIMEOUT = 30  # seconds a fetch is given: push_gate.py's, for the same network call
MERGE_TIMEOUT = 60  # seconds gh is given to merge
SAID_CAP = 500  # characters of bd's, git's or gh's answer that reach the page
START_WAIT = 30.0  # seconds a Start waits for its agent's session before it answers that it is starting
HEARTBEAT = timedelta(hours=1)  # how often a running agent moves its task's update time, at most
TITLE_CAP = 200  # characters of a new task's title
DETAILS_CAP = kinds.TEXT_CAP  # characters of a new task's details: as many as any text a page files
MISMATCH = 13  # what bd exits with when `update --if-status` found another status, having written nothing
# bd wants a reason with a close; a press types none.
REASON = "Closed from the board"
# What a resumed agent is told: a Reply to a Stopped task resumes with the reply instead.
RESUME_TEXT = "You were stopped. Continue the task where you left off."
# A session id an attach command may name: the ids the harnesses give (UUIDs, `thread-...`), never a word a shell reads.
_SESSION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]*")
# What a Copy attach command marks the run with, where an older av kept the terminal tab it opened.
COPIED = "copied"
USERS_SHOWN = 5  # processes a kept worktree's sentence names, at most
# What a stale Allow or Deny is told: the card it was pressed on is gone.
NOT_OPEN = "Nothing answered: the permission request you saw is no longer open"

# The fixes of Needs attention, each one bd call on one bead.
_CALLS: dict[str, Callable[[str], list[str]]] = {
    "close": lambda bead: ["bd", "close", bead, "--reason", REASON],
    "reclaim": lambda bead: ["bd", "reclaim", "--id", bead],
    # A task in progress that carries no lease is one bd's reclaim never takes: its status and its
    # assignee are set back, whoever is named on it.
    "release": lambda bead: ["bd", "update", bead, "--status", "open", "--assignee", "", "--force"],
}
# A task's actions this module runs, by the board's action words (board.ACTIONS). Merge has its own route.
ACTIONS = ("start", "trust_start", "stop", "resume", "try_again", "allow", "deny", "cancel", "reopen", "terminal")

# What a board's shell is told (pages._client): the verbs a press may name, and the most characters
# each field of a press may hold. `detail` is what the button shows beside it; no call is built from it.
# `request` is the id of the permission request an Allow or a Deny answers, as the card showed it.
CLIENT = {"verbs": [*_CALLS, *ACTIONS], "caps": {"verb": 16, "bead": 200, "detail": 2048, "request": 200}}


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
    # errors="replace": a diff of a file that is not UTF-8 is shown, not an exception.
    out = subprocess.run(argv, cwd=project, capture_output=True, text=True, errors="replace", timeout=timeout)
    return out.returncode, out.stdout if out.returncode == 0 else out.stderr or out.stdout


def _bd(project: Path, argv: list[str]) -> tuple[int, str]:
    """One bd call of a step. Tests of the steps replace this, as they replace board.inputs._bd."""
    return _run(project, argv, TIMEOUT)


def _held(project: Path) -> dict[str, dict]:
    """The project's beads by id, from the tracker's export, read as the board reads it."""
    exported = board.inputs._bd(project, "export")
    try:
        rows = [json.loads(line) for line in (exported or "").splitlines() if line.strip()]
        return {row["id"]: row for row in rows if row.get("_type", "issue") == "issue"}
    except (ValueError, TypeError, KeyError, AttributeError):
        return {}


def _show(project: Path, merged: bool = False) -> None:
    """Bring the project's board page up to date after a call that ran, whatever it answered: one
    refresh, as the board's watcher makes it, the sweep's fixes included. After a merge call the
    pulls the board keeps for a minute are dropped first, so gh is asked what became of the pull.
    The call is done by now and its answer is not this function's to change: a tracker that cannot be
    read, a page that cannot be written and anything a refresh raises all leave the page as it was."""
    try:
        if merged:
            board.page_path(project).with_name(pulls.CACHE).unlink(missing_ok=True)
        board.refresh(project)
    except Exception:  # whatever it is: the next refresh tries again
        pass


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
    A release is refused on a bead that is not in progress or that carries a lease: it sets a task's
    status back whoever is named on it, which would open a closed one again, and a claim with a lease
    is bd's reaper's to take, once its worker is gone.
    A tool that refuses, is missing or runs out of time is an answer, not an exception. Once a call
    was made the board page is refreshed, before the answer."""
    if not isinstance(verb, str) or (verb not in _CALLS and verb not in ACTIONS):
        raise Refused(f"a step is one of: {', '.join(CLIENT['verbs'])}")
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    if verb in ACTIONS:
        if not all(value is None or isinstance(value, str) for value in (harness, folder)):
            raise Refused("a harness and a folder are names")
        if verb in ("allow", "deny") and not (isinstance(request, str) and request):
            raise Refused("an Allow or a Deny names the permission request the card showed")
        asked = request if verb in ("allow", "deny") else None
        return _action(project, _Press(verb, bead, harness or None, folder, changed or _show, asked))
    if verb == "release" and held[bead].get("status") != "in_progress":
        raise Refused(f"{bead} is not in progress: there is nothing to release")
    if verb == "release" and held[bead].get("lease_expires_at"):
        raise Refused(f"{bead} is claimed with a lease: bd reclaim takes it once the lease is dead")
    try:
        status, said = _said(project, _CALLS[verb](bead))
    finally:
        _show(project)
    return Answer(status == 0, said)


@dataclass(frozen=True)
class _Press:
    verb: str
    bead: str
    harness: str | None  # the harness a Start chose
    folder: str | None  # the folder a Trust and start showed
    changed: Callable[[Path], None]
    request: str | None = None  # the id of the permission request an Allow or a Deny answers, as the card showed it


def _said(project: Path, argv: list[str], timeout: float = TIMEOUT) -> tuple[int, str]:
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


def _task(project: Path, bead: str) -> tuple[dict, dict]:
    """(the bead's row, the board's data) as a refresh reads them now. Raises Refused when the tracker
    cannot be read or no longer holds the bead."""
    got = board.collect(project)
    if got is None:
        raise Refused("the project's tracker could not be read")
    issue = next((i for i in got[1]["issues"] if i["id"] == bead), None)
    if issue is None:
        raise Refused("the project's tracker holds no such bead")
    return issue, got[1]


def _offered(project: Path, bead: str, verb: str) -> tuple[dict, dict]:
    """`_task`, once the task's state is found to offer `verb`. Start and Trust and start are one press:
    which of them runs is the chosen harness's trust to say. Raises Refused naming the state."""
    issue, data = _task(project, bead)
    asked = {"start", "trust_start"} if verb in ("start", "trust_start") else {verb}
    if not asked & set(board.actions(issue, data)):
        state = board.state._STATES[board.task_state(issue, data)]
        if verb in ("allow", "deny"):
            raise Refused(f"{NOT_OPEN}; {bead} is {state} now")
        raise Refused(f"{bead} is {state} now; {board.ACTIONS[verb][0]} is not one of its actions")
    return issue, data


def _action(project: Path, press: _Press) -> Answer:
    issue, data = _offered(project, press.bead, press.verb)
    try:
        return _RUN[press.verb](project, issue, data, press)
    finally:
        _show(project)


def _row(name: str | None) -> tuple[Any, str]:
    """(the harness row named, "") or (None, why it cannot start here)."""
    row = acp.HARNESSES.get(name) if isinstance(name, str) else None
    if row is None:
        return None, f"{name!r} is no harness av starts; one of {', '.join(acp.HARNESSES)}"
    why = row.available()
    return (None, f"{name} cannot start here: {why}") if why else (row, "")


def _start(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Start or Trust and start: the task in progress while it is open, its worktree, its run, its brief
    and its agent. A harness that is not a row or not available, and a trust the folder now differs
    from, start nothing and set nothing."""
    bead = press.bead
    name = press.harness or board.harness(issue)
    row, why = _row(name)
    if row is None:
        return Answer(False, f"Nothing started: {why}.")
    offer = row.trust_offer(project)
    if offer and press.verb == "start":
        return Answer(False, f"Nothing started: {name} does not trust {offer['folder']} yet: Trust and start asks first.")
    if offer and press.folder != offer["folder"]:
        return Answer(False, f"Nothing started: {name} now asks to trust {offer['folder']}, not the folder shown: "
                             "look at it and press Trust and start again.")
    status, said = _said(project, ["bd", "update", bead, "--status", "in_progress", "--if-status", "open"])
    if status == MISMATCH:
        return Answer(False, f"{bead} already started: another press started it first.")
    if status:
        return Answer(False, f"Nothing started: {said}")
    made = runs.make(project, bead)
    if isinstance(made, runs.Refusal):
        return Answer(False, f"No worktree could be made, so {bead} {_set_back(project, bead)}: {made.said}")
    run = replace(made, harness=name)
    if refused := runs.record(project, bead, run):
        gone = runs.teardown(project, run, delete_branch=True)
        return Answer(False, f"The run could not be recorded ({refused.said}), so nothing was started, and {bead} {_set_back(project, bead)}. {gone.said}")
    brief = _brief(project, issue, run)
    subject = Path(board.task_subject(project, bead))
    try:
        subject.parent.mkdir(parents=True, exist_ok=True)
        subject.write_text(brief)
    except OSError:  # the agent is given the brief all the same; the file is what requests are filed on
        pass
    return _launch(project, bead, run, brief, offer is not None, press.changed)


def _set_back(project: Path, bead: str) -> str:
    """Set a task whose start came to nothing back to open, and say which the tracker has it as now."""
    back, _ = _said(project, ["bd", "update", bead, "--status", "open", "--if-status", "in_progress"])
    return "is open again" if back == 0 else "is still in progress: bd could not set it back"


def _brief(project: Path, issue: dict, run: runs.Run) -> str:
    """What a started agent is told, from the tracker's fields alone: the same text for every harness."""
    out = [f"Task {issue['id']}: {issue.get('title') or '(untitled)'}"]
    if issue.get("description"):
        out += ["", issue["description"]]
    if issue.get("spec_id"):
        out += ["", f"Ticket: {project / issue['spec_id']}"]
    out += [
        "",
        f"Work in the worktree {run.worktree}, on the branch {run.branch}, cut from {run.base}. Change nothing outside it.",
        "Your work is reviewed on the av task board, where the user follows this task and may send you messages.",
        f"When the work is complete and its tests pass, commit it, push the branch and open a pull request against {run.base}.",
    ]
    return "\n".join(out) + "\n"


def _fresh_brief(project: Path, issue: dict, run: runs.Run) -> str:
    """The brief of a fresh agent on a task whose conversation is gone: the brief, then the task's notes
    and what its branch changed against its base."""
    out = [_brief(project, issue, run).rstrip(), "", "An agent worked on this task before you; its conversation could not be continued."]
    if issue.get("notes"):
        out += ["", "The task's notes:", issue["notes"]]
    try:
        status, stat = _run(Path(run.worktree), ["git", "diff", "--stat", f"origin/{run.base}...HEAD"], TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        status, stat = 1, ""
    if status == 0 and stat.strip():
        out += ["", f"What the branch changed so far (git diff --stat origin/{run.base}...HEAD):", stat.rstrip()]
    out += ["", "Continue from there."]
    return "\n".join(out) + "\n"


# The text last sent to each task's agent, (project, bead) -> text, which Try again sends again; and the
# tasks cancelled while their agent was still starting, whose agent ends once it has a session.
_SENT: dict[tuple[str, str], str] = {}
_CANCELLED: set[tuple[str, str]] = set()
# When each running task's update time was last moved (`_alive`).
_TOUCHED: dict[tuple[str, str], datetime] = {}
_LOCK = threading.Lock()


def _now() -> datetime:
    """The time a heartbeat writes. What tests replace."""
    return datetime.now(UTC)


def _alive(project: Path, bead: str) -> None:
    """An agent of `bead` said something: move the task's update time, once an hour at most."""
    now, key = _now(), (str(project), bead)
    with _LOCK:
        if key in _TOUCHED and now - _TOUCHED[key] < HEARTBEAT:
            return
        _TOUCHED[key] = now
    runs.touch(project, bead, now.isoformat())


def _callbacks(project: Path, changed: Callable[[Path], None]) -> dict[str, Callable[[str], None]]:
    """What a task's agent tells the server: its status changed, and it is alive (`_alive`)."""
    return {"on_change": lambda bead: changed(project), "on_alive": lambda bead: _alive(project, bead)}


def reattach(project: Path, bead: str, harness: str, session: str, worktree: Path,
             changed: Callable[[Path], None]) -> str | acp.Refusal:
    """Continue a task's agent that a server handing over held, with no prompt and the callbacks a board start
    gives: "resume" or "load", or why not. A worktree that is gone is not brought back here: the task shows
    Stopped, and Resume brings it back as it continues the task."""
    if not Path(worktree).is_dir():
        return acp.Refusal(f"its worktree {worktree} is gone")
    return acp.reattach(project, bead, Path(worktree), session, harness, **_callbacks(project, changed))


class _Unrecorded(acp.Refusal):
    """A new session bd would not record: its agent was stopped, and the task shows Stopped."""


def _bound(project: Path, run: runs.Run, bead: str, session: str | None) -> acp.Refusal | None:
    """A start or a resume of a task's agent is over: `session` is the one it has, or None when it was refused.
    A session is recorded, and the task's subject bound to it, so av requests on the task reach the agent. A task
    cancelled while its agent was starting has its agent stopped instead; a start that was refused leaves no
    agent to stop, and the cancellation ends with it, so it stops no agent started later. A new session bd will
    not record is one no press could reach, since Stop and Cancel find a task's agent by the session in its
    record: its agent is stopped, and that is the answer (`_Unrecorded`). A session continued is recorded already."""
    key = (str(project), bead)
    with _LOCK:
        cancelled = key in _CANCELLED
        _CANCELLED.discard(key)
        if session:
            _TOUCHED[key] = _now()
    if session is None:
        return None
    if cancelled:
        acp.stop(session)
        return None
    refused = runs.record(project, bead, replace(run, session=session))
    if refused and session != run.session:
        acp.stop(session)
        print(f"av: {bead}: its agent was stopped, since its session {session} could not be recorded: {refused.said}", flush=True)
        return _Unrecorded(refused.said)
    registry.note_session(session, acp.HARNESSES[run.harness].binary, cwd=run.worktree)
    registry.bind(board.task_subject(project, bead), session)
    return None


def _background(begin: Callable[[], Any], then: Callable[[str | None], acp.Refusal | None]) -> Any:
    """Run `begin` (acp.start or acp.resume) on a thread of its own, then `then` with the session it answers, or
    with None when it was refused, and answer within START_WAIT: `then`'s refusal, else `begin`'s answer; None
    while it still starts."""
    box: list[Any] = []
    done = threading.Event()

    def run() -> None:
        got = begin()
        refused = then(None if isinstance(got, acp.Refusal) else got if isinstance(got, str) else got[0])
        box.append(refused or got)
        done.set()

    threading.Thread(target=run, daemon=True).start()
    done.wait(START_WAIT)
    return box[0] if box else None


def _launch(project: Path, bead: str, run: runs.Run, brief: str, trust: bool, changed: Callable[[Path], None]) -> Answer:
    """Start the task's agent with `brief` in its worktree, and answer once it has a session or failed."""
    with _LOCK:
        _SENT[(str(project), bead)] = brief
    calls = _callbacks(project, changed)
    got = _background(
        lambda: acp.start(project, bead, Path(run.worktree), brief, run.harness, trust, **calls),
        lambda session: _bound(project, run, bead, session),
    )
    if got is None:
        return Answer(True, f"{run.harness} is starting on {bead} in {run.worktree}; the board shows Starting until it works.")
    if isinstance(got, _Unrecorded):
        return Answer(False, f"{run.harness} started on {bead} and was stopped again: bd would not record its session ({got.said}), and no press "
                             f"reaches an agent the tracker does not name. The worktree at {run.worktree} and its run stay; Resume starts it again.")
    if isinstance(got, acp.Refusal):
        return Answer(False, f"{run.harness} did not start: {got.said}. The worktree at {run.worktree} and its run stay; Try again starts it again.")
    return Answer(True, f"{run.harness} is working on {bead} in {run.worktree}, on the branch {run.branch}.")


def _worktree(project: Path, run: runs.Run) -> str | Answer:
    """The task's worktree brought back from its branch when it was removed: "" when it was there, a
    sentence saying it was brought back, or the Answer that it could not be."""
    if Path(run.worktree).exists():
        return ""
    back = runs.restore(project, run)
    if isinstance(back, runs.Refusal):
        return Answer(False, f"Its worktree could not be brought back from {run.branch}: {back.said}")
    return f"Its worktree was brought back on {run.branch}. "


def _continue(project: Path, issue: dict, run: runs.Run, text: str, changed: Callable[[Path], None]) -> Answer:
    """Continue the task's session in its own harness with `text`; when that cannot be, a fresh agent
    briefed from the task's notes and its changes. The worktree is brought back first when it is gone."""
    bead = issue["id"]
    row, why = _row(run.harness or board.harness(issue))
    if row is None:
        return Answer(False, f"Nothing resumed: {why}.")
    run = replace(run, harness=row.name)
    restored = _worktree(project, run)
    if isinstance(restored, Answer):
        return restored
    said = "the task has no session yet"
    if run.session:
        with _LOCK:
            _SENT[(str(project), bead)] = text
        calls = _callbacks(project, changed)
        got = _background(
            lambda: acp.resume(project, bead, Path(run.worktree), run.session, run.harness, text, **calls),
            lambda session: _bound(project, run, bead, session),
        )
        if got is None:
            return Answer(True, f"{restored}{run.harness} is taking up its conversation on {bead}.")
        if not isinstance(got, acp.Refusal):
            return Answer(True, f"{restored}{run.harness} continues its own conversation on {bead} ({got[1]}).")
        said = got.said
    # A run exists only from a start the user pressed, trust included, so the fresh agent is trusted too.
    fresh = _launch(project, bead, run, _fresh_brief(project, issue, run), True, changed)
    lost = f"The conversation could not be continued ({said}), so a fresh agent was briefed from the task's notes and changes instead. "
    return Answer(fresh.done, restored + lost + fresh.said)


def _run_of(issue: dict) -> runs.Run | Answer:
    run = runs.read(issue)
    return run if run else Answer(False, f"{issue['id']} was not started from the board: it has no run to act on.")


def _stop(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    run = _run_of(issue)
    if isinstance(run, Answer):
        return run
    refused = acp.stop(run.session) if run.session else acp.Refusal("its agent has no session yet")
    if refused:
        return Answer(False, f"Nothing stopped: {refused.said}")
    return Answer(True, f"The agent on {press.bead} was stopped. Its worktree, branch and any pull request stay; Resume continues it.")


def _resume(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Continue the task's session; one handed to a terminal is taken back, its hand-off forgotten once it runs here."""
    run = _run_of(issue)
    if isinstance(run, Answer):
        return run
    back = _continue(project, issue, run, RESUME_TEXT, press.changed)
    if back.done and board.handed(issue) and (refused := runs.forget(project, press.bead, [board.TERMINAL])):
        kept = f"Its hand-off to a terminal could not be forgotten ({refused.said}), so it reads Handed to a terminal again once it stops; a Resume then forgets it."
        return Answer(True, f"{back.said} {kept}")
    return back


def _try_again(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """A start that failed (no session was recorded) starts again with its brief; a turn that failed sends
    its message again, to the agent when it still runs, else to its session resumed."""
    run = _run_of(issue)
    if isinstance(run, Answer):
        return run
    key = (str(project), press.bead)
    with _LOCK:
        text = _SENT.get(key)
    if not run.session:
        row, why = _row(run.harness or board.harness(issue))
        if row is None:
            return Answer(False, f"Nothing started: {why}.")
        restored = _worktree(project, run)
        if isinstance(restored, Answer):
            return restored
        started = _launch(project, press.bead, replace(run, harness=row.name), text or _brief(project, issue, run), True, press.changed)
        return Answer(started.done, restored + started.said)
    text = text or RESUME_TEXT
    if acp.holds(run.session):
        refused = acp.send(run.session, text)
        return Answer(False, f"Nothing sent: {refused.said}") if refused else Answer(True, "The message that failed was sent again.")
    return _continue(project, issue, run, text, press.changed)


def _uncommitted(worktree: Path) -> list[str]:
    """The files that would keep a task's worktree at a teardown, as runs.teardown finds them."""
    try:
        return runs._changes(worktree) + runs._local(worktree)
    except runs._Stop as e:
        return [f"(they could not be listed: {e})"]


def _on_origin(project: Path, branch: str) -> bool:
    """Whether origin holds `branch`, as `git ls-remote` finds it now. A remote that cannot be asked holds
    none: Cancel then says nothing of origin rather than claim a branch stays there."""
    status, said = _said(project, ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], FETCH_TIMEOUT)
    return status == 0 and any(line.split("\t")[-1] == f"refs/heads/{branch}" for line in said.splitlines())


def _cancel(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Stop the agent, close the task's open pull request, remove its worktree (kept with its files
    named when it holds any not committed), keep its branch, and close the task as cancelled. The answer
    says the branch stays on origin only when origin has it: a branch never pushed is not there."""
    bead, run, said = press.bead, runs.read(issue), []
    agent = data["agents"].get(bead)
    if run and run.session and acp.holds(run.session):
        refused = acp.stop(run.session)
        said.append(f"Its agent was not stopped: {refused.said}." if refused else "Its agent was stopped.")
    elif agent and agent.get("status") == "starting":
        with _LOCK:
            _CANCELLED.add((str(project), bead))
        said.append("Its agent was still starting: it is stopped once it has started.")
    pull = data["pulls"].get(bead)
    if pull and pull["state"] in ("open", "draft"):
        status, out = _said(project, ["gh", "pr", "close", str(pull["number"])])
        said.append(f"Pull request #{pull['number']} was closed." if status == 0 else f"Pull request #{pull['number']} was not closed: {out}")
    if run:
        said.append(_teardown(project, run, delete_branch=False))
        if _on_origin(project, run.branch):
            said.append(f"Nothing was deleted on origin: {run.branch} stays there too.")
    status, out = _said(project, ["bd", "close", bead, "--reason", board.CANCEL_REASON])
    if status:
        return Answer(False, " ".join([*said, f"The task was not closed: {out}"]))
    return Answer(True, " ".join([f"{bead} was cancelled.", *said]))


def _answer(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    """Allow or Deny: the request the card showed, when it is the one the agent waits on now, answered with
    the card's option for the press. Raises Refused for any other id: answered, withdrawn or another."""
    request = (data["agents"].get(press.bead) or {}).get("request")
    run = runs.read(issue)
    if not isinstance(request, dict) or str(request["id"]) != press.request or not run or not run.session:
        raise Refused(f"{NOT_OPEN}: the agent waits on another one or none")
    refused = acp.answer(run.session, request["id"], request[press.verb])
    if refused:
        return Answer(False, f"Nothing answered: {refused.said}.")
    if press.verb == "allow":
        return Answer(True, "Allowed once: the agent goes on with it.")
    return Answer(True, "Denied: the agent was told no.")


def _reopen(project: Path, issue: dict, data: dict, press: _Press) -> Answer:
    bead = press.bead
    status, out = _said(project, ["bd", "reopen", bead])
    if status:
        return Answer(False, f"Not reopened: {out}")
    run = runs.read(issue)
    if run is None:
        return Answer(True, f"{bead} is open again and Ready: it never started.")
    restored = _worktree(project, run)
    if isinstance(restored, Answer):
        return Answer(True, f"{bead} is open again, but {restored.said[0].lower()}{restored.said[1:]}. Resume tries again.")
    return Answer(True, f"{bead} is open again. {restored}It shows Stopped: Resume continues its agent.")


def _attach(run: runs.Run, row: acp.Harness) -> str:
    """The command that takes the task's session up in a terminal: into the worktree, quoted for a POSIX shell,
    then the row's resume command, in a subshell. "" when the session id is not one a shell would read as one word.
    The subshell keeps the user's own shell out of the worktree once the TUI quits: a shell left there would make
    the clean-up after Merge keep the worktree (_using)."""
    if not _SESSION_ID.fullmatch(run.session):
        return ""
    resume = " ".join(shlex.quote(run.session if word == "{session}" else word) for word in row.resume or ())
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
        status, said = _said(project, ["bd", "update", bead, "--set-metadata", f"{board.TERMINAL}={COPIED}"])
        if status:
            # An unrecorded hand-off would leave the task Stopped while a TUI may write the session: a Resume would add a second writer.
            return Answer(False, f"The hand-off could not be recorded ({said}), so nothing was copied; Resume continues it.")
    return Answer(True, command)


_RUN: dict[str, Callable[[Path, dict, dict, _Press], Answer]] = {
    "start": _start,
    "trust_start": _start,
    "stop": _stop,
    "resume": _resume,
    "try_again": _try_again,
    "allow": _answer,
    "deny": _answer,
    "cancel": _cancel,
    "reopen": _reopen,
    "terminal": _terminal,
}


def start_plan(project: Path, bead: Any) -> dict:
    """What the panel's Start section shows for `bead`: every harness of acp's table with why it cannot
    start here ("" when it can), the one chosen first (the task's own, else the default), and the folder
    each harness asks to trust first. Reads, and runs nothing. Raises Refused as a press would be."""
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    issue, _ = _offered(project, bead, "start")
    rows = {name: row.available() for name, row in acp.HARNESSES.items()}
    trust = {name: offer["folder"] for name, row in acp.HARNESSES.items() if not rows[name] and (offer := row.trust_offer(project))}
    return {"harnesses": [{"name": name, "available": why} for name, why in rows.items()], "chosen": board.harness(issue), "trust": trust}


def cancel_plan(project: Path, bead: Any) -> dict:
    """What a Cancel of `bead` would do, as the panel shows it before its Confirm: whether an agent is
    stopped, the pull request closed, the worktree removed or kept with the files that keep it, and the
    branch that stays. Reads, and runs nothing. Raises Refused as a press would be."""
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    issue, data = _offered(project, bead, "cancel")
    run, agent, pull = runs.read(issue), data["agents"].get(bead), data["pulls"].get(bead)
    kept = _uncommitted(Path(run.worktree)) if run and Path(run.worktree).exists() else []
    return {
        "agent": bool(agent) and agent.get("status") != "failed",
        "pull": {"number": pull["number"], "url": pull["url"]} if pull and pull["state"] in ("open", "draft") else None,
        "worktree": run.worktree if run and Path(run.worktree).exists() else "",
        "kept": kept,
        "branch": run.branch if run else "",
    }


def reply(project: Path, bead: Any, text: Any, changed: Callable[[Path], None] | None = None) -> dict:
    """File `text`, what the user typed in the panel's Reply section, as a chat request on the task's subject.
    It reaches the agent the subject is bound to as any request does (deliver): a prompt to an agent this server
    holds, next after a turn that runs, and held for one that cannot be reached. A task with a run and no agent
    (Stopped, or In review with none) has its session resumed first, as Resume does but with no text of its own,
    so the reply is the agent's next message. Answers {done, said, agentConnected}. Raises Refused, having filed
    and run nothing, for a bead that is not one the tracker holds and a state that offers no Reply, and
    ValueError for a text the kinds registry refuses (empty, or over its cap)."""
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    kinds.check([{"kind": "chat", "text": text}])
    issue, data = _offered(project, bead, "reply")
    run, resumed = runs.read(issue), ""
    try:
        # A session handed to a terminal is the TUI's there: the reply reaches it through the harness's delivery.
        if run and not data["agents"].get(bead) and not board.handed(issue):
            back = _continue(project, issue, run, "", changed or _show)
            if not back.done:
                return {"done": False, "said": f"Nothing sent: {back.said}", "agentConnected": False}
            resumed = f"{back.said} "
        sent = deliver.submit_request(board.task_subject(project, bead), "chat", text)
    finally:
        _show(project)
    if sent["agentConnected"]:
        said = f"Sent to the agent on {bead}: it reads it now, or next once its turn ends."
    else:
        said = f"Held: the agent on {bead} cannot be reached now, and gets the reply once it can."
    return {"done": True, "said": resumed + said, "agentConnected": sent["agentConnected"]}


def create_plan() -> dict:
    """What the panel's New task section shows: every harness of acp's table with why it cannot start here ("" when
    it can), the default one, and the caps of the title and the details. Reads, and runs nothing."""
    harnesses = [{"name": name, "available": row.available()} for name, row in acp.HARNESSES.items()]
    return {"harnesses": harnesses, "default": board.DEFAULT_HARNESS, "caps": {"title": TITLE_CAP, "details": DETAILS_CAP}}


def _new_task(title: Any, details: Any, harness: Any) -> list[str]:
    """The one bd call a New task makes. Raises Refused naming the rule a title, the details or a harness broke."""
    if not isinstance(title, str) or not title.strip():
        raise Refused("a new task needs a title")
    if len(title) > TITLE_CAP:
        raise Refused(f"a task's title holds at most {TITLE_CAP} characters")
    if any(unicodedata.category(c) == "Cc" for c in title):
        raise Refused("a task's title is one line: no line break or other control character")
    details = "" if details is None else details
    if not isinstance(details, str):
        raise Refused("a task's details are text")
    if len(details) > DETAILS_CAP:
        raise Refused(f"a task's details hold at most {DETAILS_CAP} characters")
    if "\0" in details:  # no argv carries one
        raise Refused("a task's details hold no NUL character")
    if harness not in (None, "") and (not isinstance(harness, str) or harness not in acp.HARNESSES):
        raise Refused(f"{harness!r} is no harness av starts; one of {', '.join(acp.HARNESSES)}")
    argv = ["bd", "create", "--title", title, "--description", details, "--silent"]
    # A new bead holds no metadata yet, so --metadata, which replaces all of it, loses nothing.
    if harness and harness != board.DEFAULT_HARNESS:
        argv += ["--metadata", json.dumps({"av_harness": harness})]
    return argv


def create(project: Path, title: Any, details: Any, harness: Any = None) -> dict:
    """Create an open task in the project's tracker from what the user typed in the panel's New task section, and
    answer {done, said, bead}: the new bead's id once bd printed one. `harness` is the one the panel picked; "" or
    None is the default. The title and the details are each the value of an option of one `bd create` argv, so a
    title that starts with a dash is text; no shell reads them. Raises Refused, having run nothing, for a title
    that is empty, over its cap or holds a control character, details over their cap, and a harness that is not a
    row of acp's table. A bd that refuses, is missing or runs out of time, and one that prints no bead id, are an
    answer. The board page is refreshed before the answer, and shows the task Ready."""
    argv = _new_task(title, details, harness)
    try:
        status, said = _said(project, argv)
    finally:
        _show(project)
    if status:
        return {"done": False, "said": f"Nothing created: {said}", "bead": ""}
    bead = said.strip()
    if not runs._BEAD.fullmatch(bead):
        return {"done": False, "said": f"bd printed no bead id ({bead[:80]!r}): look at the board before you create it again.", "bead": ""}
    chosen = f" Start runs {harness} on it." if harness and harness != board.DEFAULT_HARNESS else ""
    return {"done": True, "said": f"Created {bead}: it shows Ready on the board.{chosen}", "bead": bead}

# git's diff as `av diff` asks for it (av.py, cmd_diff): fixed prefixes and no colour or external tool, whatever
# the user's git config says, so the output is the shape diff.parse reads.
_DIFF = ["git", "-c", "core.quotePath=false", "-c", "diff.suppressBlankEmpty=false", "diff", "--no-color",
         "--no-ext-diff", "--src-prefix=a/", "--dst-prefix=b/"]


def _nothing(why: str) -> dict:
    return {"done": False, "said": f"Nothing to show: {why}.", "url": ""}


def _changed(run: runs.Run) -> list[diff.File] | str:
    """The files the run's worktree changed against the merge base of its branch and origin's base, what is
    not committed included, or why there are none to show."""
    worktree = Path(run.worktree)
    try:
        status, said = _run(worktree, ["git", "merge-base", "HEAD", f"origin/{run.base}"], TIMEOUT)
        if status == 0:
            status, said = _run(worktree, [*_DIFF, said.strip()], TIMEOUT)
    except subprocess.TimeoutExpired:
        return f"git did not answer within {TIMEOUT} seconds"
    except OSError as e:
        return f"git could not be started: {e.strerror or e}"
    if status:
        return f"git could not diff {run.branch} against origin/{run.base}: {said.strip()[:SAID_CAP]}"
    return diff.parse(said) or f"{run.branch} has no changes against origin/{run.base} yet"


def view_changes(project: Path, bead: Any) -> dict:
    """Write what the task's branch changed as a diff page, and answer {done, said, url}: the page's address,
    which the shell opens in a new tab. The diff is of its worktree, uncommitted changes included, against the
    merge base of its branch and origin's base. The page is written under the project beside the task's
    subject, never in the worktree, where a file under .agent-local/ would keep it at a teardown; its thread is
    bound to the session the task's subject is, so a comment on it reaches the task's agent. A task with no
    run, a worktree that is gone, a git that refuses and a branch with no change answer that there is nothing
    to show. Raises Refused for a bead the tracker does not hold and a state that offers no View changes."""
    if not isinstance(bead, str) or bead not in _held(project):
        raise Refused("the project's tracker holds no such bead")
    issue, _ = _offered(project, bead, "diff")
    run = runs.read(issue)
    if run is None:
        return _nothing(f"{bead} was not started from the board, so it has no worktree")
    if not Path(run.worktree).is_dir():
        return _nothing(f"the worktree of {bead} is gone; Resume brings it back from {run.branch}")
    files = _changed(run)
    if isinstance(files, str):
        return _nothing(files)
    subject = board.task_subject(project, bead)
    page = Path(subject).with_name(f"{bead}-diff.html")
    title = f"Changes of {bead}: {issue.get('title') or '(untitled)'}"
    try:
        page.parent.mkdir(parents=True, exist_ok=True)
        page.write_text(diff.page(files, title, f"{run.branch} against origin/{run.base}, with what is not committed yet"))
    except OSError as e:
        return _nothing(f"the page could not be written: {e.strerror or e}")
    # Bound here rather than through show's session_id, which notes the session again and drops what its
    # row holds (its cwd, an omp inbox's socket).
    session = registry.bound(subject)
    if session:
        registry.bind(deliver.thread_key(str(page)), session)
    url = deliver.show(str(page), None, None, None, None, None)["url"]
    goes = "go to its agent" if session else "wait for an agent: none was bound to it"
    noun = "file" if len(files) == 1 else "files"
    return {"done": True, "said": f"The changes of {bead} ({len(files)} {noun}) open in a new tab; comments on them {goes}.", "url": url}


def _tracked(project: Path, bead: Any) -> tuple[int, dict]:
    """(the number of the pull request `bead` tracks, the bead's row), found as the board finds it
    (board.tracked_pulls): the one its ref names, else the one whose head branch is its run's branch. Only
    a bead with no ref asks gh's list. Raises Refused for a bead that is not, whole, an id the tracker
    holds, and for one with neither a ref naming a pull request nor a pull on its run's branch."""
    held = _held(project)
    if not isinstance(bead, str) or bead not in held:
        raise Refused("the project's tracker holds no such bead")
    issue, ref = held[bead], held[bead].get("external_ref")
    number = pulls.number(ref if isinstance(ref, str) else None)
    if number is None and (run := board.state._run_of(issue)):
        found = board.tracked_pulls(project, [issue], {bead: run}, board.page_path(project).with_name(pulls.CACHE))
        number = found[bead]["number"] if bead in found else None
    if number is None:
        raise Refused(f"{bead} tracks no pull request")
    return number, issue


def pull_of(project: Path, bead: Any) -> dict:
    """The pull request `bead` tracks, as gh shows it now (pulls.one): what the panel shows before a
    merge. Raises Refused for a bead `_tracked` refuses, and when gh cannot read the pull."""
    number, _ = _tracked(project, bead)
    pull = pulls.one(project, number)
    if pull is None:
        raise Refused(f"gh could not read pull request #{number}")
    return pull


def _stopped(project: Path, pull: dict) -> str:
    """Why the pull request `pull` (pulls.one) is not merged now, or "" when every check holds: it is open, not a
    draft, gh calls it mergeable, and its head contains its base. The last is asked of git after a
    fetch of both, the base into its remote-tracking ref as any fetch leaves it and the head into no
    ref at all: no branch of the checkout moves. A check that could not be made stops the merge too."""
    number = pull["number"]
    if pull["state"] != "open":
        return f"pull request #{number} is {'a draft' if pull['state'] == 'draft' else pull['state']}."
    if pull["mergeable"] == "UNKNOWN":
        return f"GitHub has not yet said whether pull request #{number} can merge; try again in a moment."
    if pull["mergeable"] != "MERGEABLE":
        return f"GitHub says pull request #{number} is not mergeable ({pull['mergeable'].lower()})."
    base, tip = pull["base"], f"refs/remotes/origin/{pull['base']}"
    fetch = ["git", "fetch", "--quiet", "--no-tags", "origin", f"+refs/heads/{base}:{tip}", f"refs/pull/{number}/head"]
    timeout = FETCH_TIMEOUT
    try:
        status, printed = _run(project, fetch, timeout)
        if status:
            failed = f"the fetch of {base} and pull request #{number} failed: {printed.strip()[:SAID_CAP]}"
            return f"{failed}. Whether it contains its base could not be checked."
        timeout = TIMEOUT
        status, printed = _run(project, ["git", "merge-base", "--is-ancestor", tip, pull["head"]], timeout)
    except subprocess.TimeoutExpired:
        return f"git did not answer within {timeout} seconds, so whether it contains its base could not be checked."
    except OSError as e:
        return f"git could not be started ({e.strerror or e}), so whether it contains its base could not be checked."
    if status == 1:
        return f"pull request #{number} does not contain its base, {base}: bring its branch up to date first."
    if status:
        failed = f"git could not compare pull request #{number} with {base}: {printed.strip()[:SAID_CAP]}"
        return f"{failed}. Whether it contains its base could not be checked."
    return ""


def _git(checkout: Path, *args: str, timeout: float = TIMEOUT) -> tuple[int, str]:
    """One git call of `fast_forward` in `checkout`: its exit status and what it said, cut for the page."""
    status, printed = _run(checkout, ["git", *args], timeout)
    return status, printed.strip()[:SAID_CAP]


def _words(said: str) -> str:
    """What git said, as the end of a sentence that closes with its own full stop."""
    return said.rstrip(".") or "it said nothing"


def _commit(checkout: Path) -> str:
    """The commit `checkout` is at, as git names it in short, or "" when git does not say."""
    try:
        status, said = _git(checkout, "rev-parse", "--short", "HEAD")
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return "" if status else said


def fast_forward(project: Path, base: str) -> str:
    """Fast-forward the primary checkout of `project` after a pull request merged into `base`, and say
    in one sentence what became of it. The primary checkout is the first one git lists for the
    project: the project itself unless that is a linked worktree. One fast-forward-only pull of its
    branch from origin runs there, and only when all of this holds: it is on a branch, that branch is
    origin's default one (main when origin names none), the pull request merged into that branch, and
    no tracked file has a change, staged or not. Files git does not track are not asked about: a
    fast-forward keeps them, and git refuses by itself one that would overwrite one. The pull names
    --no-rebase, so it fast-forwards or does nothing whatever the owner's git config says. Every call
    is fixed but for the branch name git itself reported, which was found equal to `base` first.
    A git that refuses, is missing or runs out of time, and a project that is no checkout, are each a
    sentence, never an exception."""
    left, pulling = "The checkout was left alone: ", False
    try:
        status, said = _git(project, "worktree", "list", "--porcelain")
        first = said.splitlines()[0] if said else ""
        if status or not first.startswith("worktree "):
            return f"{left}git could not name the project's primary checkout: {_words(said)}."
        primary = Path(first.removeprefix("worktree "))
        left = f"The checkout at {primary} was left alone: "
        status, branch = _git(primary, "symbolic-ref", "--short", "HEAD")
        if status or not branch:
            return f"{left}it is on no branch."
        status, said = _git(primary, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
        default = said.removeprefix("origin/") if status == 0 and said.startswith("origin/") else "main"
        if branch != default:
            return f"{left}it is on {branch}, not {default}."
        if base != default:
            return f"{left}the pull request merged into {base}, not {default}."
        status, said = _git(primary, "status", "--porcelain", "--untracked-files=no")
        if status:
            return f"{left}git could not say whether it has changes: {_words(said)}."
        if said:
            return f"{left}it has uncommitted changes."
        pulling = True
        status, said = _git(primary, "pull", "--ff-only", "--no-rebase", "origin", branch, timeout=FETCH_TIMEOUT)
    except subprocess.TimeoutExpired as e:
        if pulling:
            return f"The checkout at {primary} may have moved: git did not finish the fast-forward within {e.timeout:g} seconds: look at it."
        return f"{left}git did not answer within {e.timeout:g} seconds."
    except OSError as e:
        return f"{left}git could not be started ({e.strerror or e})."
    if status:
        return f"{left}git refused the fast-forward: {_words(said)}."
    commit = _commit(primary)
    return f"The checkout at {primary} was fast-forwarded{' to ' + commit if commit else ''}."


def merge(project: Path, bead: Any, number: Any, ticket: Any = None) -> Answer:
    """Merge the pull request `bead` tracks, for a Confirm in av's panel that showed pull request
    `number`, with the passkey challenge `ticket` the panel's read of the pull answered (server._pull).
    Everything is read again now, and gh's merge call runs only when all of it holds: the bead's ref
    still names that number, the challenge was issued for a merge, `_stopped` finds nothing, the pull's
    head is the one the challenge was bound to, and the passkey window's answer to it, waited for until
    the challenge expires, is the owner's for that repo, number and head (passkey.verify). The call is for
    that number alone, as a merge commit, and pinned to the head commit the checks read: after a push in
    between, gh merges nothing. Raises Refused, having read no pull from gh, for a bead `_tracked` refuses
    and a number that is not a positive whole number. Any other outcome is an answer that says what
    happened: the check that failed, gh's own error, or the result. A merge that ran is done whatever
    follows: its answer is gh's line, then what its clean-up (`_cleaned`) and `fast_forward` say became of
    the task's agent, worktree and branches and of the primary checkout, one sentence each.
    Once the merge call was made, and after the fast-forward, the board page is refreshed from a fresh
    answer of gh, before this answers."""
    if type(number) is not int or number < 1:
        raise Refused("a merge names the number of the pull request the panel showed")
    tracked, issue = _tracked(project, bead)
    if tracked != number:
        return Answer(False, f"Nothing merged: the task now tracks another pull request, #{tracked}, not #{number}.")
    if unready := passkey.available():
        return Answer(False, f"Nothing merged: {unready}")
    issued = passkey.bound(ticket)
    if issued is None or issued[0] != "merge" or not isinstance(issued[1], tuple):
        return Answer(False, "Nothing merged: no passkey was asked for this merge; press Merge on the board again.")
    pull = pulls.one(project, number)
    if pull is None:
        return Answer(False, f"Nothing merged: gh could not read pull request #{number}, so it could not be checked.")
    if stopped := _stopped(project, pull):
        return Answer(False, f"Nothing merged: {stopped}")
    if unconfirmed := _unconfirmed(ticket, issued[1], (pull["repo"], number, pull["head"])):
        return Answer(False, f"Nothing merged: {unconfirmed}")
    try:
        return _merged(project, pull, issue)
    finally:
        _show(project, merged=True)


def _unconfirmed(ticket: str, bound: tuple, shown: tuple) -> str:
    """Why the owner's passkey did not confirm the merge of the pull `shown` as (repo, number, head), or ""
    when it did. The challenge `ticket` was bound to `bound` when the panel read the pull: a head that moved
    since is refused before anything is waited for. Then the passkey window's answer is waited for until the
    challenge expires, and checked (passkey.verify)."""
    if bound[:2] == shown[:2] and bound[2] != shown[2]:
        moved = f"{str(bound[2])[:7]} to {shown[2][:7]}"
        return (f"pull request #{shown[1]}'s head moved since the passkey was asked for ({moved}); "
                "press Merge on the board again to see it.")
    assertion = passkey.awaited(ticket)
    if assertion is None:
        return f"no passkey answered within {passkey.TTL:g} seconds."
    if isinstance(cannot := assertion.get("error"), str):
        return f"this browser cannot use a passkey here ({cannot[:SAID_CAP]}); merge from one that can."
    if refused := passkey.verify(assertion, passkey.origin(), shown):
        return f"the passkey was refused: {refused}."
    return ""


def _merged(project: Path, pull: dict, issue: dict) -> Answer:
    """Make gh's merge call for `pull` (pulls.one), which `merge` checked and the owner's passkey confirmed, and
    answer what came of it, the clean-up of the task `issue` and the fast-forward included."""
    number = pull["number"]
    try:
        call = ["gh", *pulls.MERGE, str(number), "--merge", "--match-head-commit", pull["head"]]
        status, printed = _run(project, call, MERGE_TIMEOUT)
    except subprocess.TimeoutExpired:
        unknown = f"it is not known whether pull request #{number} merged"
        return Answer(False, f"gh did not answer within {MERGE_TIMEOUT} seconds, so {unknown}: look at it before trying again.")
    except OSError as e:
        return Answer(False, f"Not merged. gh could not be started: {e.strerror or e}")
    said = printed.strip()[:SAID_CAP]
    if status:
        return Answer(False, f"Not merged. gh said: {said or 'nothing'}")
    said = said or f"Merged pull request #{number}"
    steps = [*_cleaned(project, issue, pull["head"]), fast_forward(project, pull["base"])]
    return Answer(True, f"{said}{' ' if said.endswith('.') else '. '}{' '.join(steps)}")


def _cleaned(project: Path, issue: dict, head: str) -> list[str]:
    """What became of the task's agent, its worktree and local branch, and its branch on origin, after its
    pull request merged: one sentence each, in that order, the agent ended first. A worktree whose agent
    would not end is kept, with its branch; a task never started from the board has none of them, and
    nothing is said of them. The branch on origin goes even when the worktree stays: the pull merged, so
    it holds nothing its base lacks, and what kept the worktree is in the worktree. `head` is the commit
    that merged: origin's branch is deleted only while it is still there."""
    run = runs.read(issue)
    if run is None:
        return []
    said, ended = _ended(project, issue, run)
    kept = _teardown(project, run, delete_branch=True) if ended else ""
    return [said, *([kept] if kept else []), _deleted_on_origin(project, issue["id"], run, head)]


def _ended(project: Path, issue: dict, run: runs.Run) -> tuple[str, bool]:
    """Stop the agent this server holds on the task after its merge. (what was done, whether no agent of this
    server runs in the worktree now). A process that outlives its stop still runs there. An agent still
    starting is stopped once it has started, as at a Cancel. A session handed to a terminal is not this
    server's to end: what still runs in the worktree keeps it (`_teardown`)."""
    bead, worktree, kept = issue["id"], run.worktree, "so the worktree and its branch were kept"
    if run.session and acp.holds(run.session):
        pid = acp.release(run.session)
        if isinstance(pid, acp.Refusal):
            return f"Its agent still runs in {worktree}: it was not stopped ({pid.said}), {kept}.", False
        if _outlives(pid):
            return f"Its agent still runs in {worktree}: its process ({pid}) did not end when it was stopped, {kept}.", False
        return "Its agent was stopped.", True
    if (acp.statuses(project).get(bead) or {}).get("status") == "starting":
        with _LOCK:
            _CANCELLED.add((str(project), bead))
        return f"Its agent still runs in {worktree}: it was starting, and is stopped once it has started, {kept}.", False
    if board.handed(issue):
        return "Its conversation was handed to a terminal: no agent of this server ran it.", True
    return "No agent was running on it.", True


def _teardown(project: Path, run: runs.Run, delete_branch: bool) -> str:
    """runs.teardown's sentence, unless a process still has its working directory in the worktree: then the
    worktree and its branch are kept, and the processes named. A worktree already gone is runs.teardown's to say."""
    if Path(run.worktree).exists():
        users = _using(Path(run.worktree))
        if isinstance(users, str):
            return f"The worktree at {run.worktree} and its branch were kept: {users}."
        if users:
            named = ", ".join(f"{name} (pid {pid})" for name, pid in users[:USERS_SHOWN])
            more = f" and {len(users) - USERS_SHOWN} more" if len(users) > USERS_SHOWN else ""
            runs_ = "runs" if len(users) == 1 else "run"
            return f"The worktree and its branch were kept: {named}{more} still {runs_} in {run.worktree}."
    return runs.teardown(project, run, delete_branch=delete_branch).said


def _using(worktree: Path) -> list[tuple[str, int]] | str:
    """The processes whose working directory is `worktree` or a directory in it, as (name, pid), this server
    left out; or why they could not be listed. Only this user's processes can be read, which needs no root:
    an agent av or the user started is one of them. Linux reads /proc, a Mac asks libproc what lsof's
    `-d cwd` reads; neither starts a process. What tests replace."""
    root = worktree.resolve()

    def inside(path: str) -> bool:
        where = Path(path)
        return where == root or root in where.parents

    if sys.platform.startswith("linux"):
        found = []
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit() or int(proc.name) == os.getpid():
                continue
            try:
                if inside(os.readlink(proc / "cwd")):
                    found.append(((proc / "comm").read_text().strip(), int(proc.name)))
            except OSError:  # gone, or another user's
                continue
        return found
    if sys.platform != "darwin":
        return f"av cannot see which processes work in it on {sys.platform}"
    try:
        listed = _mac_processes()
    except OSError as e:  # no libproc to load
        return f"av could not list the processes that work in it: {e}"
    return [(name, pid) for pid, name, cwd in listed if pid != os.getpid() and inside(cwd)]


# libproc (<sys/proc_info.h>): PROC_PIDVNODEPATHINFO answers a struct proc_vnodepathinfo, whose first member is the
# working directory: a struct vnode_info (152 bytes) then its path (MAXPATHLEN bytes); the root directory follows.
_VNODEPATHINFO, _VNODE_INFO, _MAXPATHLEN = 9, 152, 1024


def _mac_processes() -> list[tuple[int, str, str]]:
    """(pid, name, working directory) of each process libproc lets this user read: the others answer nothing."""
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    lib.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    count = lib.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (count + 64))()  # room for processes started since
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    info = ctypes.create_string_buffer(2 * (_VNODE_INFO + _MAXPATHLEN))
    name = ctypes.create_string_buffer(256)
    found = []
    for pid in pids[:max(count, 0)]:
        if pid <= 0 or lib.proc_pidinfo(pid, _VNODEPATHINFO, 0, info, len(info)) != len(info):
            continue
        cwd = info.raw[_VNODE_INFO:_VNODE_INFO + _MAXPATHLEN].split(b"\0", 1)[0].decode(errors="replace")
        lib.proc_name(pid, name, len(name))
        found.append((pid, name.value.decode(errors="replace") or "?", cwd))
    return found


def _outlives(pid: int) -> bool:
    """Whether a process of the group a stopped agent led (acp._Group) is still there. What tests replace."""
    if pid <= 0:  # 0 would name this server's own group
        return False
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:  # there, or it cannot be told: either way the worktree is kept
        return True
    return True


def _deleted_on_origin(project: Path, bead: str, run: runs.Run, head: str) -> str:
    """Delete the task's branch on origin after its pull merged at `head`, and say what became of it. Only the
    branch runs.make names for the task is deleted, checked as a branch name gh gives is (pulls._BRANCH): a run
    record is metadata any local process can write, and it must not name origin's default branch here. The
    lease deletes it only while origin's branch is at `head`: a commit pushed after the merge keeps it."""
    branch = run.branch
    if branch != runs.BRANCH + bead or not pulls._BRANCH.fullmatch(branch):
        return f"Nothing was deleted on origin: {branch!r} is not the task's branch, {runs.BRANCH}{bead}."
    push = ["git", "push", f"--force-with-lease=refs/heads/{branch}:{head}", "origin", "--delete", branch]
    status, said = _said(project, push, FETCH_TIMEOUT)
    if status == 0:
        return f"The branch {branch} was deleted on origin."
    if "remote ref does not exist" in said:  # GitHub deletes a merged pull's branch itself when the repo says so
        return f"The branch {branch} was gone from origin already."
    if "stale info" in said:  # the lease: origin's branch is no longer at the merged head
        return f"The branch {branch} was not deleted on origin: it holds commits pushed after the merge."
    return f"The branch {branch} was not deleted on origin: {_words(' '.join(said.split()))}."
