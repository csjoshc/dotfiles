"""A task's agent from Start to Cancel: Start and Trust and start, Stop, Resume, Try again, Cancel and
Reopen, what the panel shows before a Start or a Cancel (`start_plan`, `cancel_plan`), and `reattach`
for a server handing over. It holds what those steps share about a running agent, kept under `LOCK`:
the tasks cancelled while starting (`CANCELLED`), the heartbeat times (`_TOUCHED`) and the Try again
sends already taken (`_RETRIED`); the text last sent is sent.py's. It holds the teardown of a
worktree no process still works in too (`teardown`, `_using`, and `using` for other code), which the
clean-up after a merge runs. `_now`, `kept_files`, `_on_origin` and `_using` are read here by those
names, so a test replaces them on this module. A
step's `press` argument hides the module of that name inside the step: `_fresh_brief`, which takes
none, is the one that reads `press.call`. A status change, a Cancel that closed its task and a Reopen
tell their listeners (hooks.py). A /todo plan's epic is handed to plans.py where it differs from a task:
the worktree its Start works in, its brief, and its tickets at a Cancel. A task a merge left behind main
(behind.py) is told so with what its agent is continued with (`continue_session`). Of the act modules it imports
behind, handoff, press, hooks, plans and sent.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from avlib import acp, board, registry, runs
from avlib.act import behind, handoff, hooks, plans, press, sent
from avlib.act.press import (
    FETCH_TIMEOUT,
    MISMATCH,
    TIMEOUT,
    Answer,
    Press,
    Refused,
    ask,
    beads,
    bring_back,
    offered,
    run_of,
)

START_WAIT = 30.0  # seconds a Start waits for its agent's session before it answers that it is starting
HEARTBEAT = timedelta(hours=1)  # how often a running agent moves its task's update time, at most
# What a resumed agent is told: a Reply to a Stopped task resumes with the reply instead.
RESUME_TEXT = "You were stopped. Continue the task where you left off."
USERS_SHOWN = 5  # processes a kept worktree's sentence names, at most


def harness_row(name: str | None) -> tuple[Any, str]:
    """(the harness row named, "") or (None, why it cannot start here)."""
    row = acp.HARNESSES.get(name) if isinstance(name, str) else None
    if row is None:
        return None, f"{name!r} is no harness av starts; one of {', '.join(acp.HARNESSES)}"
    why = row.available()
    return (None, f"{name} cannot start here: {why}") if why else (row, "")


def start(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Start or Trust and start: the task in progress while it is open, its worktree, its run, its brief
    and its agent. A harness that is not a row or not available, and a trust the folder now differs
    from, start nothing and set nothing. A plan's epic starts its drive: in the worktree and on the
    branch its DAG names (`_made`), and nothing at all when `_place` refuses."""
    bead = press.bead
    name = press.harness or board.harness(issue)
    row, why = harness_row(name)
    if row is None:
        return Answer(False, f"Nothing started: {why}.")
    offer = row.trust_offer(project)
    if offer and press.verb == "start":
        return Answer(False, f"Nothing started: {name} does not trust {offer['folder']} yet: Trust and start asks first.")
    if offer and press.folder != offer["folder"]:
        return Answer(False, f"Nothing started: {name} now asks to trust {offer['folder']}, not the folder shown: "
                             "look at it and press Trust and start again.")
    plan = _place(project, issue)
    if isinstance(plan, runs.Refusal):
        return Answer(False, f"Nothing started: {plan.said}")
    status, said = ask(project, ["bd", "update", bead, "--status", "in_progress", "--if-status", "open"])
    if status == MISMATCH:
        return Answer(False, f"{bead} already started: another press started it first.")
    if status:
        return Answer(False, f"Nothing started: {said}")
    made = _made(project, bead, plan)
    if isinstance(made, runs.Refusal):
        return Answer(False, f"No worktree could be made, so {bead} {_set_back(project, bead)}: {made.said}")
    run = replace(made, harness=name)
    if refused := runs.record(project, bead, run):
        gone = _unmade(project, run, plan)
        return Answer(False, f"The run could not be recorded ({refused.said}), so nothing was started, and {bead} {_set_back(project, bead)}. {gone}")
    brief = _brief(project, issue, run)
    subject = Path(board.task_subject(project, bead))
    try:
        subject.parent.mkdir(parents=True, exist_ok=True)
        subject.write_text(brief)
    except OSError:  # the agent is given the brief all the same; the file is what requests are filed on
        pass
    return _launch(project, bead, run, brief, offer is not None, press.changed)


def _place(project: Path, issue: dict) -> plans.Plan | runs.Refusal | None:
    """Where a plan's epic starts its drive (plans.named), None for a task, or why it starts nothing: plans.py
    refuses what the bead or its DAG names, or the plan's worktree is there already and another process works
    in it. A Resume asks that too (`_using`): a drive somebody runs by hand there writes the same worktree."""
    plan = plans.named(project, issue)
    if not isinstance(plan, plans.Plan) or not plan.worktree.exists():
        return plan
    users = _using(plan.worktree)
    if isinstance(users, str):
        return runs.Refusal(f"{users}.")
    return runs.Refusal(f"{_still(users, plan.worktree)}: quit it there, then Start.") if users else plan


def _made(project: Path, bead: str, plan: plans.Plan | None) -> runs.Run | runs.Refusal:
    """The worktree a start works in: the task's own, made new, or for a plan's epic the feature worktree
    its DAG names, used when it is there on its branch and made when it is not (runs.make_at)."""
    return runs.make_at(project, plan.worktree, plan.branch) if plan else runs.make(project, bead)


def _unmade(project: Path, run: runs.Run, plan: plans.Plan | None) -> str:
    """What became of the worktree of a start whose run bd would not record: a task's own is torn down
    with its branch. A plan's is the plan's, not this start's, and may hold what a drive landed: it stays."""
    if plan:
        return f"The plan's worktree at {run.worktree} stays as it is."
    return runs.teardown(project, run, delete_branch=True).said


def _set_back(project: Path, bead: str) -> str:
    """Set a task whose start came to nothing back to open, and say which the tracker has it as now."""
    back, _ = ask(project, ["bd", "update", bead, "--status", "open", "--if-status", "in_progress"])
    return "is open again" if back == 0 else "is still in progress: bd could not set it back"


def _brief(project: Path, issue: dict, run: runs.Run) -> str:
    """What a started agent is told, from the tracker's fields alone: the same text for every harness.
    The agent of a plan's epic is told to drive its plan instead (plans.brief)."""
    if (drive := plans.brief(project, issue, run)) is not None:
        return drive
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


def _fresh_brief(project: Path, issue: dict, run: runs.Run, update: str = "") -> str:
    """The brief of a fresh agent on a task whose conversation is gone: the brief, then the task's notes
    and what its branch changed against its base, and `update`, what a task behind main is owed (behind.owed)."""
    out = [_brief(project, issue, run).rstrip(), "", "An agent worked on this task before you; its conversation could not be continued."]
    if issue.get("notes"):
        out += ["", "The task's notes:", issue["notes"]]
    try:
        status, stat = press.call(Path(run.worktree), ["git", "diff", "--stat", f"origin/{run.base}...HEAD"], TIMEOUT)
    except (subprocess.TimeoutExpired, OSError):
        status, stat = 1, ""
    if status == 0 and stat.strip():
        out += ["", f"What the branch changed so far (git diff --stat origin/{run.base}...HEAD):", stat.rstrip()]
    if update:
        out += ["", update]
    out += ["", "Continue from there."]
    return "\n".join(out) + "\n"


# The tasks cancelled while their agent was still starting, whose agent ends once it has a session.
CANCELLED: set[tuple[str, str]] = set()
# When each running task's update time was last moved (`alive`).
_TOUCHED: dict[tuple[str, str], datetime] = {}
# The tasks whose one Try again send is taken (`try_again`): a second press is refused, as a second
# press after a restart is, until the agent is seen to be failed no longer (`_callbacks`).
_RETRIED: set[tuple[str, str]] = set()
LOCK = threading.Lock()


def _now() -> datetime:
    """The time a heartbeat writes. What tests replace."""
    return datetime.now(UTC)


def alive(project: Path, bead: str) -> None:
    """An agent of `bead` said something: move the task's update time, once an hour at most."""
    now, key = _now(), (str(project), bead)
    with LOCK:
        if key in _TOUCHED and now - _TOUCHED[key] < HEARTBEAT:
            return
        _TOUCHED[key] = now
    runs.touch(project, bead, now.isoformat())


def _callbacks(project: Path, changed: Callable[[Path], None]) -> dict[str, Callable[[str], None]]:
    """What a task's agent tells the server: its status changed, and it is alive (`alive`). A change asks for
    the board's refresh, then has the status listeners told (hooks.STATUS) the status acp holds for the agent
    now, None when the task has none: acp names the agent and does not pass its status. A status that is
    not `failed` frees the task's Try again (`_RETRIED`): the retried turn took up, or the agent is gone."""

    def on_change(key: str) -> None:
        changed(project)
        with LOCK:
            status = acp.statuses(project).get(key)
            # Read under the lock: a failure told late, after a press took its send, frees nothing.
            if (status or {}).get("status") != "failed":
                _RETRIED.discard((str(project), key))
        hooks.status_changed(project, key, status)

    return {"on_change": on_change, "on_alive": lambda bead: alive(project, bead)}


def reattach(project: Path, bead: str, harness: str, session: str, worktree: Path,
             changed: Callable[[Path], None]) -> str | acp.Refusal:
    """Continue a task's agent that a server handing over held, with no prompt and the callbacks a board start
    gives: "resume" or "load", or why not. A worktree that is gone is not brought back here: the task shows
    Stopped, and Resume brings it back as it continues the task. A turn that failed stays failed over the
    handover: the record the leaving server wrote names no status, so the failure the kept file holds is
    put back on the agent, and the task shows Failed and offers Try again, as it did before."""
    if not Path(worktree).is_dir():
        return acp.Refusal(f"its worktree {worktree} is gone")
    got = acp.reattach(project, bead, Path(worktree), session, harness, **_callbacks(project, changed))
    if not isinstance(got, acp.Refusal) and (cause := sent.cause(project, bead)):
        agent = acp.holding(session)
        if agent is not None:
            agent._fail(cause)
    return got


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
    with LOCK:
        cancelled = key in CANCELLED
        CANCELLED.discard(key)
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


def background(begin: Callable[[], Any], then: Callable[[str | None], acp.Refusal | None]) -> Any:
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
    sent.keep(project, bead, brief)
    calls = _callbacks(project, changed)
    got = background(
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


def continue_session(project: Path, issue: dict, run: runs.Run, text: str, changed: Callable[[Path], None]) -> Answer:
    """Continue the task's session in its own harness with `text`; when the conversation is gone, a
    fresh agent briefed from the task's notes and its changes. While a process outside this server
    works in the worktree, or the resume is refused and the conversation kept, nothing new starts.
    The worktree is brought back first when it is gone. A task a merge left behind main is sent what
    it is owed (behind.owed) after `text`, or alone when there is none, and in a fresh agent's brief;
    once its session is back the mark goes (`_caught_up`), so it is told once. When the update could
    not be read, behind.owed's second part is the sentence this answer joins."""
    bead = issue["id"]
    row, why = harness_row(run.harness or board.harness(issue))
    if row is None:
        return Answer(False, f"Nothing resumed: {why}.")
    run = replace(run, harness=row.name)
    restored = bring_back(project, run)
    if isinstance(restored, Answer):
        return restored
    # A TUI the task was handed to, or one a take runs, writes the session in the worktree while the
    # board holds no agent: a second process on it would write the same conversation.
    users = _using(Path(run.worktree))
    if isinstance(users, str):
        return Answer(False, f"{restored}Nothing resumed: {users}.")
    if users:
        return Answer(False, f"{restored}Nothing resumed: {_still(users, run.worktree)}: quit it there, then Resume.")
    update, unread = behind.owed(project, issue)
    text = behind.after(text, update)
    said = "the task has no session yet"
    if run.session:
        sent.keep(project, bead, text)
        calls = _callbacks(project, changed)
        got = background(
            lambda: acp.resume(project, bead, Path(run.worktree), run.session, run.harness, text, **calls),
            lambda session: _caught_up(project, bead, update, session, _bound(project, run, bead, session)),
        )
        if got is None:
            return Answer(True, f"{restored}{run.harness} is taking up its conversation on {bead}.{unread}")
        if not isinstance(got, acp.Refusal):
            return Answer(True, f"{restored}{run.harness} continues its own conversation on {bead} ({got[1]}).{unread}")
        if not got.gone:
            # A refusal that is not gone keeps the conversation and starts nothing new. The press the
            # board shows next is named: Try again when the refusal left the task failed, else Resume.
            again = "Try again" if (acp.statuses(project).get(bead) or {}).get("status") == "failed" else "Resume"
            return Answer(False, f"{restored}Nothing resumed: {got.said}. Its conversation is kept; {again} resumes it.{unread}")
        said = got.said
    # A run exists only from a start the user pressed, trust included, so the fresh agent is trusted too.
    fresh = _launch(project, bead, run, _fresh_brief(project, issue, run, update), True, changed)
    _caught_up(project, bead, update, fresh.done, None)
    lost = f"The conversation could not be continued ({said}), so a fresh agent was briefed from the task's notes and changes instead. "
    return Answer(fresh.done, restored + lost + fresh.said + unread)


def _caught_up(project: Path, bead: str, update: str, back: object, refused: acp.Refusal | None) -> acp.Refusal | None:
    """A task that was behind main was sent `update` (behind.owed), and its agent is `back`: its session, or
    a fresh start that took. Unless `_bound` `refused` the session, the mark goes (runs.BEHIND), so the chip
    says so no longer and nothing sends the text again. Answers `refused`, for the resume that asked."""
    if update and back and not refused and (kept := runs.forget(project, bead, [runs.BEHIND])):
        print(f"av: {bead}: its mark of being behind main was not removed ({kept.said}): its next Resume tells it again", flush=True)
    return refused


def stop(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    refused = acp.stop(run.session) if run.session else acp.Refusal("its agent has no session yet")
    if refused:
        return Answer(False, f"Nothing stopped: {refused.said}")
    return Answer(True, f"The agent on {press.bead} was stopped. Its worktree, branch and any pull request stay; Resume continues it.")


def resume(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Continue the task's session; one handed to a terminal is taken back, its hand-off forgotten once it runs here."""
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    back = continue_session(project, issue, run, RESUME_TEXT, press.changed)
    if back.done and board.handed(issue) and (refused := runs.forget(project, press.bead, [board.TERMINAL])):
        kept = f"Its hand-off to a terminal could not be forgotten ({refused.said}), so it reads Handed to a terminal again once it stops; a Resume then forgets it."
        return Answer(True, f"{back.said} {kept}")
    return back


def try_again(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """A start that failed (no session was recorded) starts again with its brief; a turn that failed sends
    its message again, to the agent when it still runs, else to its session resumed."""
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    text = sent.last(project, press.bead)
    if not run.session:
        row, why = harness_row(run.harness or board.harness(issue))
        if row is None:
            return Answer(False, f"Nothing started: {why}.")
        restored = bring_back(project, run)
        if isinstance(restored, Answer):
            return restored
        started = _launch(project, press.bead, replace(run, harness=row.name), text or _brief(project, issue, run), True, press.changed)
        return Answer(started.done, restored + started.said)
    text = text or RESUME_TEXT
    if acp.holds(run.session):
        # One send for a failure, decided under the lock: a press is refused, as a second press after a restart
        # is, while a send is taken, and when the agent is failed no longer: its turn took up since the press read it.
        key = (str(project), press.bead)
        with LOCK:
            failed = (acp.statuses(project).get(press.bead) or {}).get("status") == "failed"
            if key in _RETRIED or not failed:
                return Answer(False, f"Nothing sent: an agent already runs {press.bead}")
            _RETRIED.add(key)
        refused = acp.send(run.session, text)
        if refused:
            with LOCK:
                _RETRIED.discard(key)
            return Answer(False, f"Nothing sent: {refused.said}")
        return Answer(True, "The message that failed was sent again.")
    return continue_session(project, issue, run, text, press.changed)


def kept_files(worktree: Path) -> list[str]:
    """The files that would keep a task's worktree at a teardown, as runs.teardown finds them."""
    files = runs.uncommitted(worktree)
    return files if isinstance(files, list) else [f"(they could not be listed: {files.said})"]


def _on_origin(project: Path, branch: str) -> bool:
    """Whether origin holds `branch`, as `git ls-remote` finds it now. A remote that cannot be asked holds
    none: Cancel then says nothing of origin rather than claim a branch stays there."""
    status, said = ask(project, ["git", "ls-remote", "--heads", "origin", f"refs/heads/{branch}"], FETCH_TIMEOUT)
    return status == 0 and any(line.split("\t")[-1] == f"refs/heads/{branch}" for line in said.splitlines())


def cancel(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Stop the agent, close the task's open pull request, remove its worktree (kept with its files
    named when it holds any not committed), keep its branch, and close the task as cancelled. The answer
    says the branch stays on origin only when origin has it: a branch never pushed is not there. A hand-off
    to a terminal is forgotten first, or nothing is cancelled: the task is closed last, and a look that came
    meanwhile would take the conversation of a live task back (takeback.py)."""
    bead, run, said = press.bead, runs.read(issue), []
    if board.handed(issue) and (refused := runs.forget(project, bead, [board.TERMINAL])):
        return Answer(False, f"Nothing was cancelled: its hand-off to a terminal could not be forgotten ({refused.said}). Cancel tries again.")
    agent = data["agents"].get(bead)
    if run and run.session and acp.holds(run.session):
        refused = acp.stop(run.session)
        said.append(f"Its agent was not stopped: {refused.said}." if refused else "Its agent was stopped.")
    elif agent and agent.get("status") == "starting":
        with LOCK:
            CANCELLED.add((str(project), bead))
        said.append("Its agent was still starting: it is stopped once it has started.")
    pull = data["pulls"].get(bead)
    if pull and pull["state"] in ("open", "draft"):
        status, out = ask(project, ["gh", "pr", "close", str(pull["number"])])
        said.append(f"Pull request #{pull['number']} was closed." if status == 0 else f"Pull request #{pull['number']} was not closed: {out}")
    kept = ""
    if run:
        gone, kept = teardown(project, run, delete_branch=False)
        said.append(gone)
        if _on_origin(project, run.branch):
            said.append(f"Nothing was deleted on origin: {run.branch} stays there too.")
    # A plan's live tickets are closed before its epic: bd closes no parent over a live child.
    said += plans.cancelling(project, issue, data)
    status, out = ask(project, ["bd", "close", bead, "--reason", board.CANCEL_REASON])
    if status:
        return Answer(False, " ".join([*said, f"The task was not closed: {out}"]))
    sent.drop(project, bead)  # the task ended: nothing is left to retry
    return Answer(True, " ".join([f"{bead} was cancelled.", *said, *hooks.task_ended(project, issue, "cancel", kept)]))


def reopen(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    bead = press.bead
    status, out = ask(project, ["bd", "reopen", bead])
    if status:
        return Answer(False, f"Not reopened: {out}")
    run = runs.read(issue)
    if run is None:
        said = f"{bead} is open again and Ready: it never started."
    elif isinstance(restored := bring_back(project, run), Answer):
        said = f"{bead} is open again, but {restored.said[0].lower()}{restored.said[1:]}. Resume tries again."
    else:
        said = f"{bead} is open again. {restored}It shows Stopped: Resume continues its agent."
    return Answer(True, " ".join([said, *hooks.task_reopened(project, issue)]))


def start_plan(project: Path, bead: Any) -> dict:
    """What the panel's Start section shows for `bead`: every harness of acp's table with why it cannot
    start here ("" when it can), the one chosen first (the task's own, else the default), and the folder
    each harness asks to trust first, `verbs` the label and tip of each verb a press may post. Reads, and runs nothing. Raises Refused as a press would be."""
    if not isinstance(bead, str) or bead not in beads(project):
        raise Refused("the project's tracker holds no such bead")
    issue, _ = offered(project, bead, "start")
    rows = {name: row.available() for name, row in acp.HARNESSES.items()}
    trust = {name: offer["folder"] for name, row in acp.HARNESSES.items() if not rows[name] and (offer := row.trust_offer(project))}
    verbs = {verb: {"label": label, "tip": tip} for verb, (label, tip) in board.ACTIONS.items() if verb in ("start", "trust_start")}
    return {"harnesses": [{"name": name, "available": why} for name, why in rows.items()], "chosen": board.harness(issue), "trust": trust, "verbs": verbs}


def cancel_plan(project: Path, bead: Any) -> dict:
    """What a Cancel of `bead` would do, as the panel shows it before its Confirm: whether an agent is
    stopped, the pull request closed, the worktree removed or kept with the files that keep it, the
    branch that stays, and for a plan's epic the live tickets closed with it (`children`, as {id, title}).
    Reads, and runs nothing. Raises Refused as a press would be."""
    if not isinstance(bead, str) or bead not in beads(project):
        raise Refused("the project's tracker holds no such bead")
    issue, data = offered(project, bead, "cancel")
    run, agent, pull = runs.read(issue), data["agents"].get(bead), data["pulls"].get(bead)
    kept = kept_files(Path(run.worktree)) if run and Path(run.worktree).exists() else []
    under = plans.live_tickets(project, issue, data)
    return {
        "agent": bool(agent) and agent.get("status") != "failed",
        "pull": {"number": pull["number"], "url": pull["url"]} if pull and pull["state"] in ("open", "draft") else None,
        "worktree": run.worktree if run and Path(run.worktree).exists() else "",
        "kept": kept,
        "branch": run.branch if run else "",
    } | ({} if under is None else {"children": [{"id": i["id"], "title": i["title"]} for i in under]})


def teardown(project: Path, run: runs.Run, delete_branch: bool, own: str | None = None) -> tuple[str, str]:
    """(runs.teardown's sentence, why the worktree stayed), unless a process still has its working directory in
    the worktree: then the worktree and its branch are kept, and the processes named. Why it stayed is what an
    end's listeners are told (hooks.ENDED): "process" for that, or when the processes could not be listed,
    "files" when runs.teardown kept it for files that are not committed, else "". A worktree already gone is
    runs.teardown's to say. `own` is the branch the caller vouches for, handed to runs.teardown as it is: None
    for the task's own."""
    if Path(run.worktree).exists():
        users = _using(Path(run.worktree))
        if isinstance(users, str):
            return f"The worktree at {run.worktree} and its branch were kept: {users}.", "process"
        if users:
            return f"The worktree and its branch were kept: {_still(users, run.worktree)}.", "process"
    torn = runs.teardown(project, run, delete_branch=delete_branch, own=own)
    return torn.said, "files" if torn.kept else ""


def _still(users: list[tuple[str, int]], worktree: Path | str) -> str:
    """The processes that work in `worktree`, as a refusal names them: the first USERS_SHOWN, and how many more."""
    named = ", ".join(f"{name} (pid {pid})" for name, pid in users[:USERS_SHOWN])
    more = f" and {len(users) - USERS_SHOWN} more" if len(users) > USERS_SHOWN else ""
    return f"{named}{more} still {'runs' if len(users) == 1 else 'run'} in {worktree}"


def using(worktree: Path) -> list[tuple[str, int]] | str:
    """The processes that work in `worktree`, or why they could not be listed: `_using`, by the name other
    code calls. It reads `_using` when it is asked, so it answers what a test put in its place."""
    return _using(worktree)


def _using(worktree: Path) -> list[tuple[str, int]] | str:
    """The processes whose working directory is `worktree` or a directory in it, as (name, pid), this server
    left out; or why they could not be listed. Each says who leads it too (handoff.Process). Only this user's
    processes can be read, which needs no root: an agent av or the user started is one of them. Linux reads
    /proc, a Mac asks libproc what lsof's `-d cwd` reads; neither starts a process. What tests replace."""
    root = worktree.resolve()

    def inside(path: str) -> bool:
        where = Path(path)
        return where == root or root in where.parents

    if sys.platform.startswith("linux"):
        found: list[tuple[str, int]] = []
        for proc in Path("/proc").iterdir():
            if not proc.name.isdigit() or int(proc.name) == os.getpid():
                continue
            try:
                if inside(os.readlink(proc / "cwd")):
                    found.append(handoff.process((proc / "comm").read_text().strip(), int(proc.name)))
            except OSError:  # gone, or another user's
                continue
        return found
    if sys.platform != "darwin":
        return f"av cannot see which processes work in it on {sys.platform}"
    try:
        listed = _mac_processes()
    except OSError as e:  # no libproc to load, or it listed nothing
        return f"av could not list the processes that work in it: {e}"
    return [handoff.process(name, pid) for pid, name, cwd in listed if pid != os.getpid() and inside(cwd)]


# libproc (<sys/proc_info.h>): PROC_PIDVNODEPATHINFO answers a struct proc_vnodepathinfo, whose first member is the
# working directory: a struct vnode_info (152 bytes) then its path (MAXPATHLEN bytes); the root directory follows.
_VNODEPATHINFO, _VNODE_INFO, _MAXPATHLEN = 9, 152, 1024


def _mac_processes() -> list[tuple[int, str, str]]:
    """(pid, name, working directory) of each process libproc lets this user read: the others answer nothing.
    Raises OSError when libproc lists none at all: this process is always there, so that call failed."""
    lib = ctypes.CDLL("/usr/lib/libproc.dylib")
    lib.proc_listallpids.argtypes = [ctypes.c_void_p, ctypes.c_int]
    lib.proc_pidinfo.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_uint64, ctypes.c_void_p, ctypes.c_int]
    lib.proc_name.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    count = lib.proc_listallpids(None, 0)
    pids = (ctypes.c_int * (max(count, 0) + 64))()  # room for processes started since
    if count <= 0 or not 0 < (count := lib.proc_listallpids(pids, ctypes.sizeof(pids))) < len(pids):
        raise OSError("libproc did not return a complete process list")
    info = ctypes.create_string_buffer(2 * (_VNODE_INFO + _MAXPATHLEN))
    name = ctypes.create_string_buffer(256)
    found = []
    for pid in pids[:count]:
        if pid <= 0 or lib.proc_pidinfo(pid, _VNODEPATHINFO, 0, info, len(info)) != len(info):
            continue
        cwd = info.raw[_VNODE_INFO:_VNODE_INFO + _MAXPATHLEN].split(b"\0", 1)[0].decode(errors="replace")
        lib.proc_name(pid, name, len(name))
        found.append((pid, name.value.decode(errors="replace") or "?", cwd))
    return found
