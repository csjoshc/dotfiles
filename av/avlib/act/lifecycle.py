"""A task's agent from Start on: Start and Trust and start, Stop, Resume, Try again, what the panel shows before a
Start (`start_plan`), and `reattach` for a server handing over. It holds what those steps and Cancel (cancelling.py)
share about a running agent, kept under `LOCK`: the tasks cancelled while starting (`CANCELLED`), the heartbeat times
(`_TOUCHED`), the Try again sends already taken (`_RETRIED`) and the blocker override record's read-modify-write
(`_uncovered`, `override_blocker`); the text last sent is sent.py's. `_now` is read here by that name, so a test replaces
it on this module. A step's `press` argument hides the module of that name inside the step: `_fresh_brief`, which takes
none, is the one that reads `press.call`. It also holds `override_blocker`, the confirm naming a worktree blocker pid,
which the board posts and `av override-blocker` runs. A /todo plan's epic is handed to plans.py where it differs from a task: the
worktree its Start works in and its brief. A task a merge left behind main is told so with what its agent is continued
with (`continue_session`, `owed`). Of the act modules it imports plans, press, sent and teardown.
"""

from __future__ import annotations

import re
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from avlib import procs, pulls, registry, runs
from avlib.acp import client, harnesses, supervisor
from avlib.act import plans, press, sent, teardown
from avlib.act.press import (
    MISMATCH,
    TIMEOUT,
    Answer,
    Press,
    Refused,
    ask,
    bring_back,
    named,
    offered,
    run_of,
)
from avlib.board import paths, state

START_WAIT = 30.0  # seconds `background` waits by default for an agent's session; a press passes its own ANSWER_WAIT
HEARTBEAT = timedelta(hours=1)  # how often a running agent moves its task's update time, at most
# What a resumed agent is told: a Reply to a Stopped task resumes with the reply instead.
RESUME_TEXT = "You were stopped. Continue the task where you left off."


def harness_row(name: str | None) -> tuple[Any, str]:
    """(the harness row named, "") or (None, why it cannot start here)."""
    row = harnesses.HARNESSES.get(name) if isinstance(name, str) else None
    if row is None:
        return None, f"{name!r} is no harness av starts; one of {', '.join(harnesses.HARNESSES)}"
    why = row.available()
    return (None, f"{name} cannot start here: {why}") if why else (row, "")


def start(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Start or Trust and start: the task in progress while it is open, its worktree, its run, its brief
    and its agent. A harness that is not a row or not available, and a trust the folder now differs
    from, start nothing and set nothing. A plan's epic starts its drive: in the worktree and on the
    branch its DAG names (`_made`), and nothing at all when `_place` refuses."""
    bead = press.bead
    name = press.harness or state.harness(issue)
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
    subject = Path(paths.task_subject(project, bead))
    try:
        subject.parent.mkdir(parents=True, exist_ok=True)
        subject.write_text(brief)
    except OSError:  # the agent is given the brief all the same; the file is what requests are filed on
        pass
    return _launch(_Launch(project, bead, run, brief, offer is not None, press.changed))


# The verb that confirms a worktree blocker may stay: the board posts it and `av override-blocker` runs
# it, the one service (`override_blocker`) under both.
OVERRIDE = "override_blocker"


def _uncovered(project: Path, issue: dict, users: list[tuple[str, int]]) -> list[tuple[str, int]]:
    """The blockers among `users` no recorded override names, by process identity (`procs.identity`): every blocker
    the record names spends it here, so the next blocker needs its own confirm (`override_blocker`). Recorded
    identities no current blocker matches -- that process has gone, or its pid was recycled by a process never
    confirmed -- are pruned at every check, and a record that cannot be forgotten refuses (`Refused`) rather than be
    spent again. The check, prune and spend run under `LOCK` in this process on a fresh bead read, serialized against
    `override_blocker` here; the CLI is another process, so its raced record needs a fresh confirm."""
    blocking = procs.blockers(users)
    bead = issue["id"]
    with LOCK:
        tokens = runs.blocker_overrides(press.beads(project).get(bead) or issue)
        matched, remaining = procs.matching(tokens, blocking)
        if remaining:
            if len(matched) != len(tokens) and (refused := runs.record_blocker_override(project, bead, matched) if matched else runs.forget(project, bead, [runs.BLOCKER_OVERRIDE])):
                print(f"av: {bead}: its stale blocker overrides were not pruned ({refused.said})", flush=True)
            return remaining
        if tokens and (refused := runs.forget(project, bead, [runs.BLOCKER_OVERRIDE])):
            raise Refused(f"Nothing starts: {bead}'s blocker override could not be forgotten ({refused.said}), so it is not spent: press again when bd answers.")
        return []


def _override_hint(blocking: list[tuple[str, int]]) -> str:
    """How a refusal for `blocking` says the override: confirming the first pid it names, with the verb."""
    name, pid = blocking[0]
    return (f" To start anyway, confirm overriding {name} (pid {pid}) with the override_blocker verb "
            f"naming that pid, then press again.")


def override_blocker(project: Path, bead: Any, pid: Any, confirm: Any = None) -> Answer:
    """Confirm that the process at `pid` may share `bead`'s worktree, and record it beside the run
    (`runs.BLOCKER_OVERRIDE`): the next Resume, Reply or Try again starts anyway for a blocker it names,
    and spends the record. The one service the board's override_blocker step and `av override-blocker`
    run. Raises Refused, recording nothing, unless `pid` is the pid of a process that blocks the
    worktree now and `confirm` is True: a shell, an editor or a pid no blocker holds confirms nothing."""
    bead = named(bead)
    if isinstance(pid, str) and pid.isdigit():
        pid = int(pid)
    if type(pid) is not int or pid <= 0:
        raise Refused("an override names the pid of the process that blocks the worktree, as the refusal showed it")
    if confirm is not True:
        raise Refused("an override is confirmed: confirm overriding the process at that pid first")
    issue = press.beads(project).get(bead)
    if issue is None:
        raise Refused("the project's tracker holds no such bead")
    run = runs.read(issue)
    if run is None:
        return Answer(False, f"Nothing overridden: {bead} was not started from the board: it has no run to act on.")
    users = procs.users(Path(run.worktree))
    if isinstance(users, str):
        return Answer(False, f"Nothing overridden: {users}.")
    match = [user for user in procs.blockers(users) if user[1] == pid]
    if not match:
        return Answer(False, f"Nothing overridden: no process that writes the session works in {run.worktree} at pid {pid} now.")
    # Record under LOCK (this process only) on a fresh bead read, so no concurrent override or spend here overwrites it away; the CLI races cross-process and loses fail-safe.
    with LOCK:
        refused = runs.record_blocker_override(project, bead, sorted(set(runs.blocker_overrides(press.beads(project).get(bead) or issue)) | {procs.identity(match[0])}))
    if refused:
        return Answer(False, f"The override could not be recorded ({refused.said}), so it overrides nothing.")
    return Answer(True, f"Overriding {match[0][0]} (pid {pid}) in {run.worktree}: it is recorded, and the next "
                         "Resume starts anyway. The override is spent once used.")


def _place(project: Path, issue: dict) -> plans.Plan | runs.Refusal | None:
    """Where a plan's epic starts its drive (plans.named), None for a task, or why it starts nothing: plans.py
    refuses what the bead or its DAG names, or the plan's worktree is there already and another process works
    in it. A Resume asks that too (`procs.users`): a drive somebody runs by hand there writes the same worktree."""
    plan = plans.named(project, issue)
    if not isinstance(plan, plans.Plan) or not plan.worktree.exists():
        return plan
    users = procs.users(plan.worktree)
    if isinstance(users, str):
        return runs.Refusal(f"{users}.")
    blocking = _uncovered(project, issue, users)
    return runs.Refusal(f"{teardown.still(blocking, plan.worktree)}: quit it there, then Start.{_override_hint(blocking)}") if blocking else plan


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
    """The brief of a fresh agent on a task whose conversation is gone: the brief (which names the
    task's ticket), the task's notes, the last message its agent left, and what its branch changed
    against its base, then `update`, what a task behind main is owed (`owed`)."""
    brief = _brief(project, issue, run).rstrip()
    out = [brief, "", "An agent worked on this task before you; its conversation could not be continued."]
    if issue.get("notes"):
        out += ["", "The task's notes:", issue["notes"]]
    if last := _last_message(project, issue["id"]):
        out += ["", "The last message of the agent before you:", last]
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


def _last_message(project: Path, bead: str) -> str:
    """The last message a task's agent left, from the kept activity a restart keeps, else from an agent
    this process still holds. "" when there is none."""
    for entry in reversed(sent.tail(project, bead)):
        text = entry.get("text")
        if entry.get("kind") == "agent" and isinstance(text, str) and text:
            return text
    return supervisor.last_message(project, bead)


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


def _callbacks(project: Path, changed: Callable[[Path], None]) -> client.Callbacks:
    """What a task's agent tells the server: its status changed, and it is alive (`alive`). A change asks for
    the board's refresh, then has the status listeners told (the list hooks.STATUS wires) the status acp holds for the agent
    now, None when the task has none: acp names the agent and does not pass its status. A status that is
    not `failed` frees the task's Try again (`_RETRIED`): the retried turn took up, or the agent is gone."""

    def on_change(key: str) -> None:
        changed(project)
        with LOCK:
            status = supervisor.statuses(project).get(key)
            # Read under the lock: a failure told late, after a press took its send, frees nothing.
            if (status or {}).get("status") != "failed":
                _RETRIED.discard((str(project), key))
        if (status or {}).get("status") != "failed":
            # The retried turn took up, or its agent is gone: the send kept on the bead is spent,
            # whoever armed it - this process, or one a restart took before the change was told.
            runs.clear_ops(project, key, [runs.RETRY])
        press.status_changed(project, key, status)

    return client.Callbacks(on_change, lambda bead: alive(project, bead))


def reattach(spec: client.AgentSpec, session: str, changed: Callable[[Path], None]) -> str | supervisor.Refusal:
    """Continue a task's agent that a server handing over held, with no prompt and the callbacks a board start
    gives: "resume" or "load", or why not. A worktree that is gone is not brought back here: the task shows
    Stopped, and Resume brings it back as it continues the task. A turn that failed stays failed over the
    handover: the record the leaving server wrote names no status, so the failure the kept file holds is
    put back on the agent, and the task shows Failed and offers Try again, as it did before."""
    if not Path(spec.worktree).is_dir():
        return supervisor.Refusal(f"its worktree {spec.worktree} is gone")
    got = supervisor.reattach(replace(spec, callbacks=_callbacks(spec.project, changed)), session)
    if isinstance(got, supervisor.Refusal):
        # Why the handover could not continue: a drawer and an Attention finding read it after a restart.
        if refused := runs.fail_reattach(spec.project, spec.bead, got.said):
            print(f"av: {spec.bead}: its reattach failure was not kept ({refused.said})", flush=True)
    else:
        runs.clear_ops(spec.project, spec.bead, [runs.REATTACH_FAILED])
        if cause := sent.cause(spec.project, spec.bead):
            agent = supervisor.holding(session)
            if agent is not None:
                agent._fail(cause)
    return got


class _Unrecorded(supervisor.Refusal):
    """A new session bd would not record: its agent was stopped, and the task shows Stopped."""


def _bound(project: Path, run: runs.Run, bead: str, session: str | None) -> supervisor.Refusal | None:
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
        supervisor.stop(session)
        return None
    refused = runs.record(project, bead, replace(run, session=session))
    if refused and session != run.session:
        supervisor.stop(session)
        print(f"av: {bead}: its agent was stopped, since its session {session} could not be recorded: {refused.said}", flush=True)
        return _Unrecorded(refused.said)
    registry.note_session(registry.SessionIdentity(session, harnesses.HARNESSES[run.harness].binary, cwd=run.worktree))
    registry.bind(paths.task_subject(project, bead), session)
    return None


def background(begin: Callable[[], Any], then: Callable[[str | None], supervisor.Refusal | None], wait: float = START_WAIT) -> Any:
    """Run `begin` (supervisor.start or supervisor.resume) on a thread of its own, then `then` with the session it answers, or
    with None when it was refused, and answer within `wait`: `then`'s refusal, else `begin`'s answer; None
    while it still starts. A press passes press.ANSWER_WAIT, under the page's own wait, so a slow start
    answers that it runs on instead of being cut by the page; the thread keeps waiting for its session."""
    box: list[Any] = []
    done = threading.Event()

    def run() -> None:
        got = begin()
        refused = then(None if isinstance(got, supervisor.Refusal) else got if isinstance(got, str) else got[0])
        box.append(refused or got)
        done.set()

    threading.Thread(target=run, daemon=True).start()
    done.wait(wait)
    return box[0] if box else None


@dataclass(frozen=True)
class _Launch:
    """One agent start: the task and its run, the brief to start it with, whether a trust offer stands, and
    the board's refresh once its status changes, plus what a recorded session makes no longer true."""
    project: Path
    bead: str
    run: runs.Run
    brief: str
    trust: bool
    changed: Callable[[Path], None]
    on_bound: Callable[[], None] | None = None


def _launch(launch: _Launch) -> Answer:
    """Start the task's agent with `launch`'s brief in its worktree, and answer once it has a session,
    failed, or is still starting after the press's short wait.
    `on_bound` runs in the same callback, so a start slow to answer clears what it must once it took, and
    a start still in flight clears nothing."""
    run, bead = launch.run, launch.bead
    sent.keep(launch.project, bead, launch.brief)
    calls = _callbacks(launch.project, launch.changed)

    def bound(session: str | None) -> supervisor.Refusal | None:
        refused = _bound(launch.project, run, bead, session)
        if session and refused is None and launch.on_bound:
            launch.on_bound()
        return refused

    got = background(
        lambda: supervisor.start(client.AgentSpec(launch.project, bead, Path(run.worktree), run.harness, calls), launch.brief, launch.trust),
        bound,
        wait=press.ANSWER_WAIT,
    )
    if got is None:
        return Answer(True, f"{run.harness} is starting on {bead} in {run.worktree}; the board shows Starting until it works.")
    if isinstance(got, _Unrecorded):
        return Answer(False, f"{run.harness} started on {bead} and was stopped again: bd would not record its session ({got.said}), and no press "
                             f"reaches an agent the tracker does not name. The worktree at {run.worktree} and its run stay; Resume starts it again.")
    if isinstance(got, supervisor.Refusal):
        # What to do next, once: the worktree and its run stay, and the drawer shows where it is.
        cause = got.said.rstrip(".")
        then = "" if "Try again" in cause else " Press Try again to start it again."
        return Answer(False, f"{run.harness} did not start: {cause}.{then}")
    return Answer(True, f"{run.harness} is working on {bead} in {run.worktree}, on the branch {run.branch}.")


# A pull request's number as a mark holds one: gh is asked about nothing else a bead could hold there.
_NUMBER = re.compile(r"[1-9][0-9]{0,8}")


def owed(project: Path, issue: dict) -> tuple[str, str]:
    """`(update, said)` for a task marked behind (`runs.BEHIND`) that is continued: `runs.UPDATE_TEXT` for the
    pull request its mark names, and "" to say. "" each for a task with no mark, a mark that is no number,
    and a pull request gh does not show merged into the branch the task was cut from: such a mark is not
    sent, and stays. When gh gives no answer at all the mark stays too, and `said` is the sentence for the
    continuer's answer - the update could not be read and is told at the next Resume - which the log is
    told once here."""
    mark, run = runs.marks(issue).get(runs.BEHIND, ""), runs.read(issue)
    if run is None or not _NUMBER.fullmatch(mark):
        return "", ""
    pull = pulls.one(project, int(mark))
    if pull is None:
        print(f"av: {issue['id']}: its update could not be read: it stays marked Behind main "
              "and is told at the next Resume", flush=True)
        return "", " The update it is owed could not be read; it is told at the next Resume."
    if pull["state"] == "merged" and runs.is_plain_branch(pull["base"]) and pull["base"] == run.base:
        return runs.UPDATE_TEXT.format(number=pull["number"], base=pull["base"]), ""
    return "", ""


def after(text: str, update: str) -> str:
    """`text` with `update` (`owed`) after it, or `update` alone. `text` as it is when nothing is owed, or
    it carries `update` already: a kept text that Try again sends again."""
    if not update or update in text:
        return text
    return f"{text}\n\n{update}" if text else update


def continue_session(project: Path, issue: dict, run: runs.Run, text: str, changed: Callable[[Path], None]) -> Answer:
    """Continue the task's session in its own harness with `text`; when the conversation is gone, a
    fresh agent briefed from the task's notes and its changes. While a process outside this server
    works in the worktree, or the resume is refused and the conversation kept, nothing new starts.
    The worktree is brought back first when it is gone. A task a merge left behind main is sent what
    it is owed (`owed`) after `text`, or alone when there is none, and in a fresh agent's brief;
    once its session is back the mark goes (`_caught_up`), so it is told once. When the update could
    not be read, `owed`'s second part is the sentence this answer joins."""
    bead = issue["id"]
    row, why = harness_row(run.harness or state.harness(issue))
    if row is None:
        return Answer(False, f"Nothing resumed: {why}.")
    run = replace(run, harness=row.name)
    restored = bring_back(project, run)
    if isinstance(restored, Answer):
        return restored
    # A TUI the task was handed to, or one a take runs, writes the session in the worktree while the
    # board holds no agent: a second process on it would write the same conversation. A shell or an
    # editor there writes no session (`procs.blockers`), and a confirmed override (`override_blocker`)
    # names the pids allowed to stay.
    users = procs.users(Path(run.worktree))
    if isinstance(users, str):
        return Answer(False, f"{restored}Nothing resumed: {users}.")
    if blocking := _uncovered(project, issue, users):
        return Answer(False, f"{restored}Nothing resumed: {teardown.still(blocking, run.worktree)}: quit it there, "
                             f"then Resume.{_override_hint(blocking)}")
    update, unread = owed(project, issue)
    text = after(text, update)
    said = "the task has no session yet"
    if run.session:
        sent.keep(project, bead, text)
        calls = _callbacks(project, changed)
        got = background(
            lambda: supervisor.resume(client.AgentSpec(project, bead, Path(run.worktree), run.harness, calls), run.session, text),
            lambda session: _continued(project, issue, run, update, session),
            wait=press.ANSWER_WAIT,
        )
        if got is None:
            return Answer(True, f"{restored}{run.harness} is taking up its conversation on {bead}.{unread}")
        if not isinstance(got, supervisor.Refusal):
            return Answer(True, f"{restored}{run.harness} continues its own conversation on {bead} ({got[1]}).{unread}")
        if not got.gone:
            # A refusal that is not gone keeps the conversation and starts nothing new. The press the
            # board shows next is named: Try again when the refusal left the task failed, else Resume.
            again = "Try again" if (supervisor.statuses(project).get(bead) or {}).get("status") == "failed" else "Resume"
            return Answer(False, f"{restored}Nothing resumed: {got.said}. Its conversation is kept; {again} resumes it.{unread}")
        said = got.said
    # A run exists only from a start the user pressed, trust included, so the fresh agent is trusted too.
    fresh = _launch(_Launch(project, bead, run, _fresh_brief(project, issue, run, update), True, changed,
                            on_bound=lambda: _clear_reattach(project, issue)))
    _caught_up(project, bead, update, fresh.done, None)
    lost = f"The conversation could not be continued ({said}), so a fresh agent was briefed from the task's notes and changes instead. "
    return Answer(fresh.done, restored + lost + fresh.said + unread)


def _continued(project: Path, issue: dict, run: runs.Run, update: str, session: str | None) -> supervisor.Refusal | None:
    """The session a resume answered: bound to the task, and only a recorded one clears the reattach
    failure. It is the callback a slow resume finishes in, so nothing clears at the press's return."""
    refused = _bound(project, run, issue["id"], session)
    if session and refused is None:
        _clear_reattach(project, issue)
    return _caught_up(project, issue["id"], update, session, refused)


def _clear_reattach(project: Path, issue: dict) -> None:
    """A task continued again: the reason a handover could not continue it is no longer the board's,
    so the Attention finding goes. A mark bd keeps is said, once."""
    if runs.reattach_reason(issue) and (kept := runs.clear_ops(project, issue["id"], [runs.REATTACH_FAILED])):
        print(f"av: {issue['id']}: its reattach failure was not removed ({kept.said}): Attention shows it still", flush=True)


def _caught_up(project: Path, bead: str, update: str, back: object, refused: supervisor.Refusal | None) -> supervisor.Refusal | None:
    """A task that was behind main was sent `update` (`owed`), and its agent is `back`: its session, or
    a fresh start that took. Unless `_bound` `refused` the session, the mark goes (runs.BEHIND), so the chip
    says so no longer and nothing sends the text again. Answers `refused`, for the resume that asked."""
    if update and back and not refused and (kept := runs.forget(project, bead, [runs.BEHIND])):
        print(f"av: {bead}: its mark of being behind main was not removed ({kept.said}): its next Resume tells it again", flush=True)
    return refused


def stop(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    refused = supervisor.stop(run.session) if run.session else supervisor.Refusal("its agent has no session yet")
    if refused:
        return Answer(False, f"Nothing stopped: {refused.said}")
    return Answer(True, f"The agent on {press.bead} was stopped. Its worktree, branch and any pull request stay; Resume continues it.")


def resume(project: Path, issue: dict, data: dict, press: Press) -> Answer:
    """Continue the task's session; one handed to a terminal is taken back, its hand-off forgotten once it runs here."""
    run = run_of(issue)
    if isinstance(run, Answer):
        return run
    back = continue_session(project, issue, run, RESUME_TEXT, press.changed)
    if back.done and state.handed(issue) and (refused := runs.forget(project, press.bead, [runs.TERMINAL, runs.HANDOFF_AGENT, runs.HANDOFF_LEADERS])):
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
        row, why = harness_row(run.harness or state.harness(issue))
        if row is None:
            return Answer(False, f"Nothing started: {why}.")
        restored = bring_back(project, run)
        if isinstance(restored, Answer):
            return restored
        started = _launch(_Launch(project, press.bead, replace(run, harness=row.name), text or _brief(project, issue, run), True,
                                  press.changed, on_bound=lambda: _clear_reattach(project, issue)))
        return Answer(started.done, restored + started.said)
    text = text or RESUME_TEXT
    if supervisor.holds(run.session):
        # One send for a failure, decided under the lock: a press is refused, as a second press after a restart
        # is, while a send is taken, and when the agent is failed no longer: its turn took up since the press read it.
        key = (str(project), press.bead)
        with LOCK:
            failed = (supervisor.statuses(project).get(press.bead) or {}).get("status") == "failed"
            if key in _RETRIED or not failed or runs.retry_armed(issue):
                return Answer(False, f"Nothing sent: an agent already runs {press.bead}")
            _RETRIED.add(key)
        if refused := runs.arm_retry(project, press.bead):
            print(f"av: {press.bead}: its Try again send was not kept ({refused.said})", flush=True)
        refused = supervisor.send(run.session, text)
        if refused:
            with LOCK:
                _RETRIED.discard(key)
            runs.clear_ops(project, press.bead, [runs.RETRY])
            return Answer(False, f"Nothing sent: {refused.said}")
        return Answer(True, "The message that failed was sent again.")
    return continue_session(project, issue, run, text, press.changed)


def start_plan(project: Path, bead: Any) -> dict:
    """What the panel's Start section shows for `bead`: every harness of acp's table with why it cannot
    start here ("" when it can), the one chosen first (the task's own, else the default), and the folder
    each harness asks to trust first, `verbs` the label and tip of each verb a press may post, and
    `passkey` whether one is registered. Reads, and runs nothing. Raises Refused as a press would be."""
    bead = named(bead)
    issue, _ = offered(project, bead, "start")
    rows = {name: row.available() for name, row in harnesses.HARNESSES.items()}
    trust = {name: offer["folder"] for name, row in harnesses.HARNESSES.items() if not rows[name] and (offer := row.trust_offer(project))}
    verbs = {verb: {"label": label, "tip": tip} for verb, (label, tip) in state.ACTIONS.items() if verb in ("start", "trust_start")}
    return {"harnesses": [{"name": name, "available": why} for name, why in rows.items()], "chosen": state.harness(issue), "trust": trust,
            "verbs": verbs, "passkey": {"registered": press.passkey_registered()}}
