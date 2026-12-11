"""`av tb`: a new agent session picking up a task the board already runs.

`tasks` lists the project's live tasks as the board sees them, each with the agent that has it —
one the server holds (`board`), a `/todo` drive's (`drive`), or a terminal it was handed to while a
process still works in its worktree (`terminal`) — and `take`, why a take would refuse or "" when it
would go through.

`take` binds the calling session to a task that has a run and no live agent — the states the board
offers Resume or Try again on (Stopped, Failed, In review with no agent). It brings the worktree back
from its branch when it is gone, writes the caller's harness and session into the run record, marks
the record `taken` (the hand-off marker the board reads as Handed to a terminal), binds the task's
subject to the session so board Replies reach it, and leaves one note in bd.

A Ready task that was never started is taken too: the take claims it with the same
`bd update --status in_progress --if-status open` a Start uses, makes its worktree and run, and marks
it taken. The claim is a compare-and-set, so of a Start and a take racing one task exactly one wins,
and the other is refused. The state is read again after the claim, and a task another agent turns out
to hold is given back. A failure after the claim rolls the take back: the run keys are forgotten, the
worktree it made is torn down and the task is set open again.

Two agents never share a worktree: a take refuses while an agent runs the task — the server's own
(Starting, Working, Needs you), a `/todo` drive's, or any process other than the caller's own tree
that has its working directory there — and it refuses one held outside the board and a closed one,
each naming the state. The state is read again right before the writes, so a board Resume pressed at
the same moment keeps the task.

`ended` is the SessionEnd hook's: a task taken to a session that ends is given back, its `taken`
marker forgotten, so the board shows its own state again rather than Handed to a terminal.

Every bd call is `tracker.run`, any other `core.run`, and every write to the record goes through `runs`; a refusal is what
`runs` answers, carried in the dict `take` answers: `{"ok": False, "kind": ...}`, `missing` for an id
the tracker does not hold, `refused` for a state or a running agent, `failure` when a tool could not
answer.
"""

from __future__ import annotations

import dataclasses
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avlib import core, procs, registry, runs, tracker
from avlib.board import inputs, paths
from avlib.board import state as board_state

TIMEOUT = 15  # seconds the note's bd call and the ps table are given, as runs gives its calls
SESSION_SHOWN = 8  # characters of a session id a refusal names, as the board's labels do


def tasks(project: Path) -> dict[str, Any]:
    """The project's live tasks (every state but Done and Cancelled), in the board's order, each as
    `{id, title, state, label, updated, worktree, branch, agent, take}`; `{"ok": False}` when the
    tracker could not be read."""
    data = _collect(project)
    if data is None:
        return _failed(f"the tracker of {project} could not be read")
    live = {i["id"] for i in data["issues"] if board_state.task_state(i, data) not in ("done", "cancelled")}
    rows = []
    for i, _indent in board_state.ordered(data, live):
        state = board_state.task_state(i, data)
        agent, why = _holding(i, data)
        if why and _ready_to_claim(i, data, 0):
            why = ""  # a Ready task never started is what a take claims
        run = runs.read(i)
        rows.append(
            {
                "id": i["id"],
                "title": i.get("title") or "",
                "state": state,
                "label": board_state.label(i, data, state),
                "updated": i.get("updated_at") or "",
                "worktree": run.worktree if run else None,
                "branch": run.branch if run else None,
                "agent": agent,
                "take": why,
            }
        )
    return {"ok": True, "tasks": rows}


def take(project: Path, bead: str, harness: str, session: str, pid: int = 0) -> dict[str, Any]:
    """Bind `session` (of `harness`, the caller's process `pid`) to `bead` in `project`, and answer
    `{"ok": True, "bead", "worktree", "branch"}` or `{"ok": False, "kind", "error", "agent"}`."""
    found = _fresh(project, bead)
    if isinstance(found, dict):
        return found
    data, i = found
    agent, why = _holding(i, data, pid)
    if why:
        if _ready_to_claim(i, data, pid):
            return _take_ready(project, bead, harness, session, pid)
        return _refused(why, agent)
    run = runs.read(i)
    assert run is not None  # `_holding` answered "" only when the task has a run
    brought = _bring_back_and_recheck(project, bead, run, pid)
    if isinstance(brought, dict):
        return brought
    run = brought
    if refused := runs.record(project, bead, dataclasses.replace(run, harness=harness, session=session)):
        return _failed(refused.said)
    if refused := runs.mark(project, bead, runs.TERMINAL, runs.TAKEN):
        return _failed(refused.said)
    registry.bind(paths.task_subject(project, bead), session)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    status, said = tracker.run(project, ["bd", "note", bead, f"Taken over through av tb by {harness} session {session} at {stamp}"])
    if status:
        return _failed(f"the takeover note was not written: {said.strip() or 'bd refused'}")
    return {"ok": True, "bead": bead, "worktree": run.worktree, "branch": run.branch}


def _bring_back_and_recheck(project: Path, bead: str, run: runs.Run, pid: int) -> runs.Run | dict:
    """The task's worktree brought back when it was removed, and the task read again right before the
    writes: a board Resume pressed meanwhile wins. A refusal dict instead when it does not go on."""
    if not Path(run.worktree).exists():
        restored = runs.restore(project, run)
        if isinstance(restored, runs.Refusal):
            return _failed(restored.said)
        run = restored
    found = _fresh(project, bead)
    if isinstance(found, dict):
        return found
    data, i = found
    agent, why = _holding(i, data, pid)
    if why:
        return _refused(why, agent)
    return runs.read(i) or run


def _collect(project: Path) -> dict | None:
    """The board's shaped data for `project`, or None when its tracker could not be read."""
    got = inputs.collect(project)
    return got[1] if got else None


def _fresh(project: Path, bead: str) -> tuple[dict, dict] | dict:
    """(the board data, the bead's issue) read now; a refusal dict instead when the tracker or the
    bead is missing."""
    data = _collect(project)
    if data is None:
        return _failed(f"the tracker of {project} could not be read")
    i = {x["id"]: x for x in data["issues"]}.get(bead)
    if i is None:
        return _no(f"the tracker of {project} holds no task {bead!r}")
    return data, i


def _holding(i: dict, data: dict, pid: int = 0) -> tuple[dict | None, str]:
    """(the task's agent as `tasks` says it, or None) and why a take would refuse, "" when it would
    go through: the one pass of the rules for both `tasks` and `take`, `pid` being the caller's own
    process so it and its ancestors do not count as another agent."""
    agent, busy = _busy(i, data, pid)
    run = runs.read(i)
    bead, state = i["id"], board_state.task_state(i, data)
    why = ""
    if state in ("done", "cancelled"):
        why = f"{bead} is {board_state.state_word(state)}"
    elif busy:
        why = busy
    elif run is None or state in ("ready", "waiting", "held"):
        # A record the board does not count — a /todo drive let the bead go and its status went back —
        # is no run: the state it shows decides, and it was never started from the board.
        why = f"{bead} is {board_state.label(i, data, state)}" if state == "held" else (
            f"{bead} is {board_state.state_word(state)}: not started; press Start on the board")
    return agent, why


def _busy(i: dict, data: dict, pid: int = 0) -> tuple[dict | None, str]:
    """(the task's agent, or None) and why another agent or process holds it, "" when none does. The
    rules both `_holding` and a take's recheck ask, `pid` being the caller's own process."""
    marks = data["runs"].get(i["id"]) or {}
    run = runs.read(i)
    named = {
        "harness": (run.harness if run else "") or board_state.harness(i),
        "session": (run.session if run else "") or None,
    }
    drive = bool(marks.get(runs.DRIVER)) and i.get("status") == "in_progress"
    agent_row = data["agents"].get(i["id"])
    live = bool(agent_row) and agent_row.get("status") != "failed"
    users: list[tuple[str, int]] | str | None = None
    if run and run.worktree and not drive and not live and Path(run.worktree).exists():
        users = procs.users(Path(run.worktree))
    agent = None
    if drive:
        agent = {**named, "where": "drive"}
    elif agent_row:
        agent = {**named, "where": "board"}
    elif users and board_state.handed(i):
        agent = {**named, "where": "terminal"}
    bead, state = i["id"], board_state.task_state(i, data)
    if drive or live:
        who = "its /todo drive" if drive else "its agent"
        return agent, f"{bead} is {board_state.state_word(state)}: {who} ({_short(named)}) runs it"
    if isinstance(users, str):
        return agent, f"{bead} is {board_state.state_word(state)}: what works in its worktree cannot be listed: {users}"
    workers = users or []
    ours = _ours(pid, {p for _, p in workers}) if workers else set()
    others = [(name, p) for name, p in workers if p not in ours]
    if others:
        name, upid = others[0]
        return agent, f"{bead} is {board_state.state_word(state)}: {name} (pid {upid}) works in its worktree"
    return agent, ""


def _ready_to_claim(i: dict, data: dict, pid: int) -> bool:
    """Whether a take may claim this task: it is Ready, was never started (no run record), and no
    agent or other process holds it now."""
    if board_state.task_state(i, data) != "ready" or runs.read(i) is not None:
        return False
    return not _busy(i, data, pid)[1]


def _take_ready(project: Path, bead: str, harness: str, session: str, pid: int) -> dict[str, Any]:
    """Claim a Ready task for `session`, make its worktree and run, and mark it taken. The claim is
    Start's compare-and-set; the state is read again after it, and anything that fails later rolls
    back what the take wrote, so a take either binds the task or leaves it as it was."""
    status, said = tracker.run(project, ["bd", "update", bead, "--status", "in_progress", "--if-status", "open"])
    if status == tracker.MISMATCH:
        return _refused(f"{bead} already started: another press started it first.", None)
    if status:
        return _failed(f"{bead} could not be claimed: {said.strip() or 'bd refused'}")
    found = _fresh(project, bead)
    if isinstance(found, dict):
        return _failed(f"{found['error']}. {_roll_back(project, bead)}")
    data, i = found
    agent, busy = _busy(i, data, pid)
    if busy:
        return _refused(busy, agent, _roll_back(project, bead))
    made = runs.make(project, bead)
    if isinstance(made, runs.Refusal):
        return _failed(f"No worktree could be made, so {bead} {_set_open(project, bead)}: {made.said}")
    run = dataclasses.replace(made, harness=harness, session=session)
    refused = runs.record(project, bead, run)
    if not refused:
        refused = runs.mark(project, bead, runs.TERMINAL, runs.TAKEN)
    if refused:
        return _failed(f"The take could not be recorded ({refused.said}). {_roll_back(project, bead, run)}")
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    status, said = tracker.run(project, ["bd", "note", bead, f"Taken over through av tb by {harness} session {session} at {stamp}"])
    if status:
        return _failed(f"the takeover note was not written: {said.strip() or 'bd refused'}. {_roll_back(project, bead, run)}")
    registry.bind(paths.task_subject(project, bead), session)
    return {"ok": True, "bead": bead, "worktree": run.worktree, "branch": run.branch}


def _set_open(project: Path, bead: str) -> str:
    """Set a task a take claimed back to open, and say which the tracker has it as now."""
    status, _ = tracker.run(project, ["bd", "update", bead, "--status", "open", "--if-status", "in_progress"])
    return "is open again" if status == 0 else "is still in progress: bd could not set it back"


def _roll_back(project: Path, bead: str, run: runs.Run | None = None) -> str:
    """Undo a take that failed after its claim: forget the run keys, tear down the worktree it made,
    and set the task open again. Each step is tried whatever the one before answered, and what could
    not be undone is said."""
    said = []
    if run is not None:
        if refused := runs.forget(project, bead, [*runs.RUN_KEYS, runs.TERMINAL]):
            said.append(f"Its run keys could not be forgotten ({refused.said})")
        gone = runs.teardown(project, run, delete_branch=True)
        said.append(gone.said)
    said.append(f"{bead} {_set_open(project, bead)}")
    return " ".join(said)


def ended(session: str) -> None:
    """A session ended: each task taken to it is given back, its hand-off marker forgotten, so the
    board shows the task's own state again. A task whose marker cannot be forgotten keeps it, and the
    next look or Resume takes it back as before."""
    for subject, bound in registry.load()["files"].items():
        if bound != session:
            continue
        path = Path(subject)
        if path.parent.name != "tasks" or path.parent.parent.name != "av" or path.parent.parent.parent.name != ".agent-local":
            continue
        project, bead = path.parents[3], path.stem
        row = None
        for line in (tracker.export(project) or "").splitlines():
            try:
                found = json.loads(line) if line.strip() else None
            except ValueError:
                continue
            if isinstance(found, dict) and found.get("id") == bead:
                row = found
                break
        if row is not None and runs.marker(row) == runs.TAKEN:
            runs.forget(project, bead, [runs.TERMINAL])


def _short(named: dict) -> str:
    """An agent named as a refusal names it: harness and the session id's first characters."""
    session = named.get("session")
    return f"{named['harness']} {str(session)[:SESSION_SHOWN]}".rstrip()


def _ours(pid: int, inside: set[int]) -> set[int]:
    """The calling session's pids, from the ps table: the caller's own process and the ancestors above
    it, and — under an ancestor that itself works in the worktree (`inside` holds the pids that do),
    the session having been started there — the processes below it, the helpers it started. Another
    session shares none of those ancestors, so its processes still count. `{pid}` when the table
    cannot be read, and empty when the session named no process."""
    if not pid:
        return set()
    status, table = core.run(["ps", "-Ao", "pid=,ppid="], TIMEOUT)
    if status:
        return {pid}
    parent: dict[int, int] = {}
    for line in table.splitlines():
        words = line.split()
        if len(words) >= 2 and words[0].isdigit() and words[1].isdigit():
            parent[int(words[0])] = int(words[1])
    ours = {pid}
    up = parent.get(pid)
    while up and up not in ours:
        ours.add(up)
        up = parent.get(up)
    rooted = ours & inside
    while rooted:
        children = {p for p, pp in parent.items() if pp in rooted} - ours
        if not children:
            break
        ours |= children
        rooted = children
    return ours


def _failed(why: str) -> dict:
    return {"ok": False, "kind": "failure", "error": why, "agent": None}


def _no(why: str) -> dict:
    return {"ok": False, "kind": "missing", "error": why, "agent": None}


def _refused(why: str, agent: dict | None, after: str = "") -> dict:
    return {"ok": False, "kind": "refused", "error": f"{why} {after}".strip(), "agent": agent}


# A session that ends gives back the tasks taken to it: the SessionEnd hook drops the session.
registry.on_session_end(ended)
