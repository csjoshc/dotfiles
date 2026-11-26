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

Two agents never share a worktree: a take refuses while an agent runs the task — the server's own
(Starting, Working, Needs you), a `/todo` drive's, or any process other than the caller's own tree
that has its working directory there — and it refuses a task that was never started, one held
outside the board, and a closed one, each naming the state. The state is read again right before the
writes, so a board Resume pressed at the same moment keeps the task.

Every process call is `core.run` and every write to the record goes through `runs`; a refusal is what
`runs` answers, carried in the dict `take` answers: `{"ok": False, "kind": ...}`, `missing` for an id
the tracker does not hold, `refused` for a state or a running agent, `failure` when a tool could not
answer.
"""

from __future__ import annotations

import dataclasses
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avlib import act, board, core, registry, runs

TIMEOUT = 15  # seconds the note's bd call and the ps table are given, as runs gives its calls
SESSION_SHOWN = 8  # characters of a session id a refusal names, as the board's labels do


def tasks(project: Path) -> dict[str, Any]:
    """The project's live tasks (every state but Done and Cancelled), in the board's order, each as
    `{id, title, state, label, updated, worktree, branch, agent, take}`; `{"ok": False}` when the
    tracker could not be read."""
    data = _collect(project)
    if data is None:
        return _failed(f"the tracker of {project} could not be read")
    live = {i["id"] for i in data["issues"] if board.task_state(i, data) not in ("done", "cancelled")}
    rows = []
    for i, _indent in board.ordered(data, live):
        state = board.task_state(i, data)
        agent, why = _holding(i, data)
        run = runs.read(i)
        rows.append(
            {
                "id": i["id"],
                "title": i.get("title") or "",
                "state": state,
                "label": board.label(i, data, state),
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
        return _refused(why, agent)
    run = runs.read(i)
    assert run is not None  # `_holding` answered "" only when the task has a run
    if not Path(run.worktree).exists():
        restored = runs.restore(project, run)
        if isinstance(restored, runs.Refusal):
            return _failed(restored.said)
        run = restored
    # A board Resume pressed meanwhile wins: the state is read again right before the writes.
    found = _fresh(project, bead)
    if isinstance(found, dict):
        return found
    data, i = found
    agent, why = _holding(i, data, pid)
    if why:
        return _refused(why, agent)
    run = runs.read(i) or run
    if refused := runs.record(project, bead, dataclasses.replace(run, harness=harness, session=session)):
        return _failed(refused.said)
    if refused := runs.mark(project, bead, runs.TERMINAL, runs.TAKEN):
        return _failed(refused.said)
    registry.bind(board.task_subject(project, bead), session)
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    status, said = core.run(
        ["bd", "note", bead, f"Taken over through av tb by {harness} session {session} at {stamp}"],
        TIMEOUT,
        cwd=project,
    )
    if status:
        return _failed(f"the takeover note was not written: {said.strip() or 'bd refused'}")
    return {"ok": True, "bead": bead, "worktree": run.worktree, "branch": run.branch}


def _collect(project: Path) -> dict | None:
    """The board's shaped data for `project`, or None when its tracker could not be read."""
    got = board.collect(project)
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
    marks = data["runs"].get(i["id"]) or {}
    run = runs.read(i)
    named = {
        "harness": (run.harness if run else "") or board.harness(i),
        "session": (run.session if run else "") or None,
    }
    drive = bool(marks.get(runs.DRIVER)) and i.get("status") == "in_progress"
    agent_row = data["agents"].get(i["id"])
    live = bool(agent_row) and agent_row.get("status") != "failed"
    users: list[tuple[str, int]] | str | None = None
    if run and run.worktree and not drive and not live and Path(run.worktree).exists():
        users = act.using(Path(run.worktree))
    agent = None
    if drive:
        agent = {**named, "where": "drive"}
    elif agent_row:
        agent = {**named, "where": "board"}
    elif users and board.handed(i):
        agent = {**named, "where": "terminal"}
    why = _why(i, data, run, named, drive, live, users, pid)
    return agent, why


def _why(
    i: dict,
    data: dict,
    run: Any,
    named: dict,
    drive: bool,
    live: bool,
    users: list[tuple[str, int]] | str | None,
    pid: int,
) -> str:
    """Why a take of `i` would refuse, "" when it would go through."""
    bead, state = i["id"], board.task_state(i, data)
    if state in ("done", "cancelled"):
        return f"{bead} is {board.state_word(state)}"
    if drive:
        return f"{bead} is {board.state_word(state)}: its /todo drive ({_short(named)}) runs it"
    if live:
        return f"{bead} is {board.state_word(state)}: its agent ({_short(named)}) runs it"
    if run is None or state in ("ready", "waiting", "held"):
        # A record the board does not count — a /todo drive let the bead go and its status went back —
        # is no run: the state it shows decides, and it was never started from the board.
        if state == "held":
            return f"{bead} is {board.label(i, data, state)}"
        return f"{bead} is {board.state_word(state)}: not started; press Start on the board"
    if isinstance(users, str):
        return f"{bead} is {board.state_word(state)}: what works in its worktree cannot be listed: {users}"
    workers = users or []
    ours = _ours(pid, {p for _, p in workers}) if workers else set()
    others = [(name, p) for name, p in workers if p not in ours]
    if others:
        name, upid = others[0]
        return f"{bead} is {board.state_word(state)}: {name} (pid {upid}) works in its worktree"
    return ""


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


def _refused(why: str, agent: dict | None) -> dict:
    return {"ok": False, "kind": "refused", "error": why, "agent": agent}
