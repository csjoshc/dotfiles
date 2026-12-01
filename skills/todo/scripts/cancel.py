"""todo.py cancel <dag> <id> --reason <text> [--with-dependents]: a ticket is retired from the plan.

todo.py's main loads this file by path and hands its own module in as `helper`, so nothing here is
imported from todo. Keep observe, rule, act: the rules name the tickets to cancel or refuse from the
gathered facts alone and start no process; run() gathers, asks, gathers again, refuses when anything
moved, then writes the ticket files first and the DAG last.
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any


@dataclass(frozen=True)
class Mark:
    """One ticket's write and mark: updates empty for a ticket that was already cancelled."""
    ticket: Any
    updates: dict[str, Any]
    reason: str  # the reason its CANCELLED line and row mark carry
    mark: str  # "(cancelled <date>: <reason>)", for the end of its row's Intent cell


@dataclass(frozen=True)
class Planned:
    """Everything run() writes and prints, derived from one gather's facts. run() derives it again
    on a second gather and writes only when the two agree."""
    cancels: tuple[Mark, ...]
    dag: str | None  # the DAG text with the marks; None when the call changes nothing of it
    warnings: tuple[str, ...]


def check_reason(helper: Any, reason: str) -> None:
    """The reason goes into a ticket field and a table cell: one printable line, never a '|'."""
    if not reason.strip() or "\n" in reason or "|" in reason:
        raise helper.TodoError("--reason must be one line without '|'")


def untakeable(helper: Any, ticket: Any, states: dict[str, Any]) -> str:
    """The refusal for a ticket cancel cannot take, or "": its builder may still run, its landing
    began or its scratch is still on disk, or it is complete. A gate is taken by the same rule."""
    state = states[ticket.id]
    if state == helper.TicketState.IN_FLIGHT:
        return f"{ticket.id}: its builder may still be running"
    if state in {helper.TicketState.LANDING, helper.TicketState.LANDING_PENDING}:
        return f"{ticket.id}: its landing has begun; finish land first"
    if state == helper.TicketState.COMPLETE:
        return f"{ticket.id}: already complete"
    if ticket.scratch_present:
        return f"{ticket.id}: landing scratch is still on disk; finish land with it first"
    return ""


def hands_on(helper: Any, states: dict[str, Any], item: Any, reason: str) -> bool:
    """Whether the member walk passes through item: a non-gate ticket that is live, or cancelled
    with the reason a real call writes. A complete ticket refuses the call, so passes nothing."""
    if item.gate:
        return False
    if states[item.id] == helper.TicketState.CANCELLED:
        return item.fields.get("Cancelled-Reason") == reason
    return states[item.id] != helper.TicketState.COMPLETE


def dependents(helper: Any, facts: Any, states: dict[str, Any], ticket: Any) -> tuple[set[str], list[str]]:
    """(members, reached): the tickets this call takes, in plan order.

    Members are the target and every ticket whose Cancelled-Reason names it and that waits on it
    through Depends-On - what an interrupted call already wrote; a member still hands on its wait,
    so a rerun finds the tickets behind it. Reached is every non-gate ticket waiting on a member or
    on a reached ticket; a cancelled ticket waits no more and hands nothing on, a complete one is
    reached (it refuses the call) but hands nothing on either. The member walk passes only where a
    real call could have: through non-gate tickets that are live or members, so a reason typed by
    hand behind a gate or another ticket's cancel takes nothing."""
    reason = f"depends on cancelled {ticket.id}"
    behind = {ticket.id}
    grew = True
    while grew:
        grew = False
        for item in facts.tickets:
            if (item.id not in behind and hands_on(helper, states, item, reason)
                    and any(dep in behind for dep in item.fields.get("Depends-On", []))):
                behind.add(item.id)
                grew = True
    members = {item.id for item in facts.tickets
               if item.id == ticket.id or
               (item.id in behind and item.fields.get("Cancelled-Reason") == reason)}
    waiting: dict[str, list[str]] = {}
    for item in facts.tickets:
        if item.gate or states[item.id] == helper.TicketState.CANCELLED:
            continue
        for dep in item.fields.get("Depends-On", []):
            waiting.setdefault(dep, []).append(item.id)
    reached: set[str] = set()
    frontier = set(members)
    while frontier:
        found = {item for dep in frontier for item in waiting.get(dep, ())} - reached
        reached |= found
        frontier = {item for item in found if states[item] != helper.TicketState.COMPLETE}
    return members, [item.id for item in facts.tickets if item.id in reached]


def mark_text(reason: str, at: str) -> str:
    return f"(cancelled {at[:10]}: {reason})"


def mark_for(helper: Any, ticket: Any, reason: str, now: str) -> Mark:
    """One ticket's write: the three fields for a fresh cancel, none for one already cancelled,
    which keeps its first time and reason."""
    if ticket.fields.get("Stage") == helper.Stage.CANCELLED:
        reason = ticket.fields.get("Cancelled-Reason") or reason
        return Mark(ticket, {}, reason, mark_text(reason, ticket.fields.get("Cancelled-At", now)))
    updates: dict[str, Any] = {"Stage": helper.Stage.CANCELLED, "Cancelled-At": now,
                               "Cancelled-Reason": reason}
    helper.updated_text(ticket, updates)  # refuse now anything the write would refuse later
    return Mark(ticket, updates, reason, mark_text(reason, now))


def stranded_gates(helper: Any, facts: Any, states: dict[str, Any], cancelled: set[str]) -> list[str]:
    """One warning for each gate the call leaves with nothing to prove: every dependency it has is
    cancelled once this call's own are. A gate with a live or complete dependency can still pass."""
    return [f"WARNING: {ticket.id}: every dependency is cancelled; the gate can never pass"
            for ticket in facts.tickets
            if ticket.gate and (deps := ticket.fields.get("Depends-On", []))
            and all(states.get(dep) == helper.TicketState.CANCELLED or dep in cancelled for dep in deps)]


def dag_marked(dag_text: str, marks: dict[str, str]) -> str:
    """dag_text with each id's mark added to the end of its row's Intent cell. A ticket table with
    no Intent column gets no mark; a cell that already holds the mark is left."""
    lines = dag_text.splitlines(keepends=True)
    columns: list[str] = []
    intent = -1
    fenced = False
    for i, line in enumerate(lines):
        if line.lstrip().startswith("```"):
            fenced = not fenced
        if fenced or not line.startswith("|"):
            columns = columns if fenced else []
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if cells[0].lower() in {"ticket", "id"}:
            columns = [cell.lower() for cell in cells]
            intent = columns.index("intent") if "intent" in columns else -1
            continue
        if (not columns or intent < 0 or len(cells) <= intent
                or all(re.fullmatch(r":?-+:?", cell) for cell in cells)):
            continue
        token = cells[0].strip("`")
        if link := re.fullmatch(r"\[([^\]]+)\]\([^)]+\)", token):
            token = link[1]
        if token not in marks or marks[token] in cells[intent]:
            continue
        cells[intent] = f"{cells[intent]} {marks[token]}".strip()
        ending = "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""
        lines[i] = "| " + " | ".join(cells) + " |" + ending
    return "".join(lines)


def plan_cancel(helper: Any, facts: Any, dag_text: str, ticket_id: str, reason: str,
                with_dependents: bool) -> Planned:
    """The whole change cancel makes, or its refusal, from the facts alone. A live ticket that
    depends on the target stops the call; --with-dependents takes each of them with it, and one of
    them that cannot be taken refuses the whole call."""
    (ticket,) = helper.selected_tickets(facts, [ticket_id])
    states = {row.id: row.state for row in helper.plan(facts)}
    if ticket.gate:
        raise helper.TodoError(f"{ticket.id}: a gate is never cancelled")
    if refusal := untakeable(helper, ticket, states):
        raise helper.TodoError(refusal)
    members, reached = dependents(helper, facts, states, ticket)
    live = [item for item in reached if states[item] != helper.TicketState.COMPLETE]
    if live and not with_dependents:
        raise helper.TodoError(
            f"{ticket.id}: live tickets depend on it: {', '.join(live)}; pass --with-dependents")
    by_id = {item.id: item for item in facts.tickets}
    if with_dependents:
        for dep_id in reached:
            if refusal := untakeable(helper, by_id[dep_id], states):
                raise helper.TodoError(refusal)
    taken = members | (set(reached) if with_dependents else set())
    cancels = [mark_for(helper, ticket, reason, facts.now)]
    cancels += [mark_for(helper, item, f"depends on cancelled {ticket.id}", facts.now)
                for item in facts.tickets if item.id in taken and item.id != ticket.id]
    warnings = stranded_gates(helper, facts, states, {item.ticket.id for item in cancels})
    dag = dag_marked(dag_text, {item.ticket.id: item.mark for item in cancels})
    return Planned(tuple(cancels), dag if dag != dag_text else None, tuple(warnings))


def output(mark: Mark) -> list[str]:
    """The lines one cancelled ticket prints, and the worker it keeps when it recorded one."""
    ticket = mark.ticket
    first = f"{ticket.id}: CANCELLED ({mark.reason if mark.updates else 'unchanged'})"
    if worktree := ticket.fields.get("Worktree"):
        return [first, f"{ticket.id}: worker kept at {worktree} on {ticket.fields.get('Branch', '')}"]
    return [first]


def run(helper: Any, args: Any) -> str:
    """Gather, ask, gather again, write. The ticket files first and the DAG last, so a rerun after
    an interruption finds the tickets cancelled and adds only the missing marks. It removes no
    worktree, branch or file, and the bead settle that status runs closes each cancelled bead."""
    check_reason(helper, args.reason)
    facts = helper.gather(args.dag)
    helper.drive_write_check(facts, worktree=False)
    facts.now = datetime.now(UTC).isoformat(timespec="microseconds")
    plan = plan_cancel(helper, facts, helper.read(facts.dag), args.id, args.reason, args.with_dependents)
    again = helper.gather(args.dag)
    helper.drive_write_check(again, worktree=False)
    again.now = facts.now
    dag_text = helper.read(again.dag)
    if plan_cancel(helper, again, dag_text, args.id, args.reason, args.with_dependents) != plan:
        raise helper.TodoError("facts changed before cancelling")
    for item in plan.cancels:
        if not item.updates:
            continue
        if helper.read(item.ticket.path) != item.ticket.text:
            raise helper.TodoError(f"{item.ticket.id}: ticket changed before cancelling")
        helper.atomic_write(item.ticket.path, helper.updated_text(item.ticket, item.updates).encode())
    if plan.dag is not None:
        # Compare and write, as each ticket is: the ticket writes above leave a window for an edit.
        if helper.read(facts.dag) != dag_text:
            raise helper.TodoError("task sequence changed before cancelling")
        helper.atomic_write(facts.dag, plan.dag.encode())
    settled = helper.gather(args.dag)
    settled.now = facts.now
    helper.settle_beads(settled)
    counts = helper.growth(settled.tickets)
    lines = [line for item in plan.cancels for line in output(item)]
    lines += plan.warnings
    lines.append(f"Growth: original={counts['original']} added={counts['added']} "
                 f"cancelled={counts['cancelled']}")
    return "\n".join(lines) + "\n"
