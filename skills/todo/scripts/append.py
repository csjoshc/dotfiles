"""todo.py append <dag> <ticket-file> --reason <text> [--after <id>]: a written ticket joins the plan.

todo.py's main loads this file by path and hands its own module in as `helper`, so nothing here is
imported from todo. run() gathers the facts, asks the rule for every text it would write, gathers
again and refuses when anything moved, then writes with helper.atomic_write in the ticket's order:
the new ticket's fields, the DAG row and the Depends-On cell of each row it changes, then the files
of the tickets it made wait. The bead settle runs last, on freshly gathered facts.
"""

import os
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class Planned:
    """Everything append decided from records alone: the writes in order and the words for its output."""

    new_id: str
    writes: tuple[tuple[Path, str], ...]
    waits_on: tuple[str, ...]
    waits_on_it: tuple[str, ...]


def table(text: str) -> tuple[list[str], list[tuple[int, str, list[str]]]]:
    """Where the DAG's ticket table sits for the writes, as scan_dag reads it: the lowercase column
    names of its header, and each row's line index, id and cells. The table is the header's run of
    row lines and ends at the first line that is not one; prose or another table after the tickets
    is not the ticket table's. A malformed row is scan_dag's to refuse, before this runs."""
    columns: list[str] = []
    rows: list[tuple[int, str, list[str]]] = []
    fenced = False
    for index, line in enumerate(text.splitlines()):
        if line.startswith("```"):
            fenced = not fenced
        if fenced:
            continue
        if not line.startswith("|"):
            if columns:
                break
            continue
        cells = [cell.strip() for cell in line.strip("|").split("|")]
        if cells[0].lower() in {"ticket", "id"}:
            columns = [cell.lower() for cell in cells]
            continue
        if not columns or all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            continue
        if len(cells) != len(columns):
            continue
        token = cells[0].strip("`")
        if link := re.fullmatch(r"\[([^\]]+)\]\(([^)]+)\)", token):
            token = link[1]
        rows.append((index, token, cells))
    return columns, rows


def row_file(helper: Any, facts: Any, root: Path, entries: list[tuple[str, str | None]],
             ticket_id: str) -> Path:
    """The file the row for ticket_id names: its Path cell, or the one file the id alone finds."""
    explicit = next(path for row_id, path in entries if row_id == ticket_id)
    if explicit:
        return helper.explicit_ticket_path(facts.primary, root, ticket_id, explicit)
    return helper.find_ticket_by_id(root, ticket_id)


def check_ticket(helper: Any, facts: Any, path: Path, text: str, columns: list[str],
                 entries: list[tuple[str, str | None]]) -> Any:
    """The ticket the file holds, as append wants it: under the primary's tickets folder, no symlink,
    Stage NEW with none of the helper's fields but the ones an earlier call of this verb or a
    dispatch meanwhile wrote (a rerun), its id in the plan only when the row names this same file,
    and check_form passing."""
    root = helper.no_symlinks(facts.primary / ".agent-local/tickets", facts.primary)
    resolved = helper.contained(path, root, "ticket path")
    helper.safe_ticket_path(path, root)
    fields = helper.parse_ticket(text)
    ticket = helper.Ticket(fields["id"], resolved, fields, text=text)
    if fields.get("Stage") != helper.Stage.NEW:
        raise helper.TodoError(f"{ticket.id}: append adds a NEW ticket")
    in_plan = any(row_id == ticket.id for row_id, _ in entries)
    if in_plan:
        # Append stamps the ticket before inserting its row; an unstamped row is original.
        if "Added-At" not in fields or row_file(helper, facts, root, entries, ticket.id) != resolved:
            raise helper.TodoError(f"{ticket.id}: already a ticket of this plan")
    elif "path" not in columns and helper.find_ticket_by_id(root, ticket.id) != resolved:
        raise helper.TodoError(f"{ticket.id}: the table has no Path column and the id finds "
                               "another ticket file")
    keeps = {"Added-At", "Added-Reason"}
    if in_plan or "Added-At" in fields:
        keeps.add("Bead")  # a rerun: a dispatch meanwhile wrote every plan ticket its bead
    owned = set(fields) & (helper.OWNED_KEYS - {"Stage"} - keeps)
    if owned:
        raise helper.TodoError(f"{ticket.id}: the helper's fields are already written: "
                               + ", ".join(sorted(owned)))
    helper.check_form(ticket)
    return ticket


def reachable(deps: dict[str, list[str]], start: list[str]) -> set[str]:
    """Every ticket id the ids in start reach through the Depends-On map."""
    seen: set[str] = set()
    stack = list(start)
    while stack:
        if (ticket_id := stack.pop()) not in seen:
            seen.add(ticket_id)
            stack.extend(deps.get(ticket_id, []))
    return seen


def grown_deps(helper: Any, facts: Any, fields: dict[str, Any]) -> dict[str, list[str]]:
    """Each ticket's Depends-On once the new ticket's Blocks and Gate land: a Blocks target is a NEW,
    undispatched ticket of the plan that gains the id, and the gate gains it unless it already waits
    on it through another ticket."""
    by_id = {ticket.id: ticket for ticket in facts.tickets}
    new_id = fields["id"]
    deps = {ticket.id: list(ticket.fields.get("Depends-On", [])) for ticket in facts.tickets}
    deps[new_id] = list(fields.get("Depends-On", []))
    if missing := [dep for dep in deps[new_id] if dep not in by_id]:
        raise helper.TodoError(f"{new_id}: Depends-On {missing[0]} is not a ticket of this plan")
    for bid in fields.get("Blocks", []):
        target = by_id.get(bid)
        if target is None:
            raise helper.TodoError(f"{new_id}: Blocks {bid} is not a ticket of this plan")
        if (target.fields.get("Stage") != helper.Stage.NEW or target.fields.get("Worktree")
                or target.fields.get("Dispatches")):
            raise helper.TodoError(f"{new_id}: cannot hold back {bid}; it is already dispatched")
        if new_id not in deps[bid]:
            deps[bid].append(new_id)
    if (gate_id := fields.get("Gate")) is not None:
        gate = by_id.get(gate_id)
        if not isinstance(gate_id, str) or gate is None or not gate.gate:
            raise helper.TodoError(f"{new_id}: Gate {gate_id} is not a gate of this plan")
        if gate.fields.get("Stage") == helper.Stage.COMPLETE:
            raise helper.TodoError(f"{new_id}: Gate {gate_id} already passed")
        if new_id not in deps[gate_id] and new_id not in reachable(deps, deps[gate_id]):
            deps[gate_id].append(new_id)
    return deps


def check_grown_dag(helper: Any, facts: Any, new_ticket: Any, deps: dict[str, list[str]]) -> None:
    """The plan with the new ticket in it still resolves: every dependency named and no cycle."""
    grown = [helper.Ticket(t.id, t.path,
                           {**(new_ticket.fields if t.id == new_ticket.id else t.fields),
                            "Depends-On": deps[t.id]},
                           text=t.text)
             for t in facts.tickets]
    if all(t.id != new_ticket.id for t in grown):
        grown.append(helper.Ticket(new_ticket.id, new_ticket.path, new_ticket.fields,
                                   text=new_ticket.text))
    helper.check_dependencies(grown)


def check_startable(helper: Any, facts: Any, deps: dict[str, list[str]], new_id: str) -> None:
    """No dependency of the new ticket is cancelled or waits, through other tickets, on a cancelled
    one: it could never start."""
    by_id = {ticket.id: ticket for ticket in facts.tickets}
    cancelled = sorted(ticket_id for ticket_id in reachable(deps, deps[new_id])
                       if ticket_id in by_id
                       and by_id[ticket_id].fields.get("Stage") == helper.Stage.CANCELLED)
    if cancelled:
        raise helper.TodoError(f"{new_id}: could never start; it waits on cancelled {cancelled[0]}")


def check_paths(helper: Any, facts: Any, new_ticket: Any, deps: dict[str, list[str]]) -> None:
    """A path the new ticket writes may not overlap a dispatched, unlanded ticket it does not wait on."""
    feature = helper.absolute(facts.header["Feature-Worktree"], "Feature-Worktree")
    waits = reachable(deps, deps[new_ticket.id])
    written = helper.written_paths(facts)
    for entry in new_ticket.fields["Files"]:
        if entry["action"] == "VERIFY":
            continue
        mine = str(helper.no_symlinks(
            feature / helper.safe_files_path(new_ticket, Path(entry["path"])), feature)).casefold()
        for other in facts.tickets:
            if (other.id == new_ticket.id or other.id in waits or not other.fields.get("Worktree")
                    or other.fields.get("Landed")
                    or other.fields.get("Stage") == helper.Stage.CANCELLED):
                continue
            if any(mine == path or mine.startswith(path + "/") or path.startswith(mine + "/")
                   for path in written.get(other.id, ())):
                raise helper.TodoError(
                    f"{new_ticket.id}, {other.id}: overlapping Files: {entry['path']}")


def row_cells(facts: Any, fields: dict[str, Any], columns: list[str], deps: dict[str, list[str]],
              path: Path, stamp: dict[str, str]) -> list[str]:
    """One cell per column of the new row: id, path from the primary, the title with the added mark,
    what it waits on, its risk, and '-' for whatever the table holds that the ticket does not answer."""
    new_id = fields["id"]
    intent = (f"{str(fields.get('title', new_id)).replace('|', '/')} "
              f"(added {stamp['Added-At'].split('T')[0]}: {stamp['Added-Reason']})")
    cells = {"ticket": new_id, "id": new_id, "path": os.path.relpath(path, facts.primary),
             "intent": intent, "depends-on": ", ".join(deps[new_id]) or "-",
             "risk": str(fields["Risk"])}
    return [cells.get(column, "-") for column in columns]


def line_end(line: str) -> str:
    """The line's own ending, CRLF or LF, or empty for a last line that has none."""
    if line.endswith("\r\n"):
        return "\r\n"
    return "\n" if line.endswith("\n") else ""


def dag_text_out(helper: Any, facts: Any, dag_text: str, new_id: str, deps: dict[str, list[str]],
                 columns: list[str], rows: list[tuple[int, str, list[str]]], after: str | None,
                 fields: dict[str, Any], path: Path, stamp: dict[str, str]) -> str | None:
    """The DAG text with the new row inserted after `after` (or the last row) and the Depends-On cell
    of each row whose ticket gains the id. Line ends and a missing final newline are the file's own.
    None when the table already says all of it."""
    lines = dag_text.splitlines(keepends=True)
    if "depends-on" in columns:
        index = columns.index("depends-on")
        for line_index, row_id, cells in rows:
            if row_id != new_id and new_id in deps.get(row_id, ()):
                changed = [*cells[:index], ", ".join(deps[row_id]) or "-", *cells[index + 1:]]
                lines[line_index] = "| " + " | ".join(changed) + " |" + line_end(lines[line_index])
    if all(row_id != new_id for _, row_id, _ in rows):
        anchor = next((index for index, row_id, _ in rows if row_id == after), rows[-1][0])
        new_row = "| " + " | ".join(row_cells(facts, fields, columns, deps, path, stamp)) + " |"
        if ending := line_end(lines[anchor]):
            lines.insert(anchor + 1, new_row + ending)
        else:  # the last line carries no ending; the file keeps ending without a newline
            lines[anchor] += "\n"
            lines.insert(anchor + 1, new_row)
    text = "".join(lines)
    return text if text != dag_text else None


def dep_text_out(helper: Any, ticket: Any, deps: dict[str, list[str]]) -> str | None:
    """The ticket's text with Depends-On rewritten as the inline list deps holds for it, in place of
    the old lines whether inline or block. None when the field already says it."""
    wanted = deps[ticket.id]
    if ticket.fields.get("Depends-On", []) == wanted:
        return None
    lines = ticket.text.splitlines(keepends=True)
    end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    start = next((i for i in range(1, end) if lines[i].startswith("Depends-On:")), None)
    ending = line_end(lines[start if start is not None else end - 1]) or "\n"
    inline = f"Depends-On: [{', '.join(wanted)}]" + ending
    if start is None:
        lines.insert(end, inline)
    else:
        follow = start + 1
        while follow < end and lines[follow].startswith("  - "):
            follow += 1
        lines[start:follow] = [inline]
    text = "".join(lines)
    if helper.parse_ticket(text) != {**ticket.fields, "Depends-On": wanted}:
        raise helper.TodoError(f"{ticket.id}: replacement changed unrelated fields")
    return text


def compose_writes(helper: Any, facts: Any, dag_text: str, ticket: Any, path: Path,
                   deps: dict[str, list[str]], columns: list[str],
                   rows: list[tuple[int, str, list[str]]], after: str | None,
                   stamp: dict[str, str]) -> list[tuple[Path, str]]:
    """The writes in the ticket's order: the new ticket's fields, the DAG, the neighbours' files."""
    writes: list[tuple[Path, str]] = []
    if missing := {key: stamp[key] for key in stamp if key not in ticket.fields}:
        writes.append((ticket.path, helper.updated_text(ticket, missing)))
    if out := dag_text_out(helper, facts, dag_text, ticket.id, deps, columns, rows, after,
                           ticket.fields, path, stamp):
        writes.append((facts.dag, out))
    for other in facts.tickets:
        if other.id != ticket.id and ticket.id in deps.get(other.id, ()):
            if text := dep_text_out(helper, other, deps):
                writes.append((other.path, text))
    return writes


def reparse_writes(helper: Any, facts: Any, new_ticket: Any, writes: list[tuple[Path, str]]) -> None:
    """Each text about to be written parses, and the grown set still resolves: a result that does not
    parse is a refusal, not a write."""
    texts = dict(writes)
    if facts.dag in texts:
        helper.parse_dag(texts[facts.dag])
    grown = []
    for ticket in facts.tickets:
        text = texts.get(ticket.path)
        fields = helper.parse_ticket(text) if text is not None else ticket.fields
        grown.append(helper.Ticket(ticket.id, ticket.path, fields,
                                   text=text if text is not None else ticket.text))
    if all(ticket.id != new_ticket.id for ticket in grown):
        text = texts.get(new_ticket.path)
        grown.append(helper.Ticket(new_ticket.id, new_ticket.path,
                                   helper.parse_ticket(text) if text is not None else new_ticket.fields,
                                   text=text if text is not None else new_ticket.text))
    helper.check_dependencies(grown)


def plan_append(helper: Any, facts: Any, dag_text: str, path: Path, ticket_text: str,
                reason: str, after: str | None) -> Planned:
    """The rule: every check from the records, then the texts in write order. TodoError refuses."""
    _, entries = helper.scan_dag(dag_text)
    columns, rows = table(dag_text)
    ticket = check_ticket(helper, facts, path, ticket_text, columns, entries)
    fields = ticket.fields
    deps = grown_deps(helper, facts, fields)
    check_grown_dag(helper, facts, ticket, deps)
    check_startable(helper, facts, deps, ticket.id)
    check_paths(helper, facts, ticket, deps)
    if after is not None and all(t.id != after for t in facts.tickets):
        raise helper.TodoError(f"--after {after} is not a ticket of this plan")
    if "\n" in reason or "|" in reason or not reason.strip():
        raise helper.TodoError("the reason must be one line with text and no '|'")
    stamp = {"Added-At": fields.get("Added-At") or facts.now,
             "Added-Reason": fields.get("Added-Reason") or reason}
    writes = compose_writes(helper, facts, dag_text, ticket, ticket.path, deps, columns, rows,
                            after, stamp)
    reparse_writes(helper, facts, ticket, writes)
    return Planned(ticket.id, tuple(writes), tuple(deps[ticket.id]),
                   tuple(t.id for t in facts.tickets if ticket.id in deps.get(t.id, ())))


def appended_output(helper: Any, facts: Any, planned: Planned) -> str:
    """What append prints: the id, what it waits on, what now waits on it, the growth line as status
    prints it, and the new ticket's Next line."""
    new_id = planned.new_id
    ticket = next(t for t in facts.tickets if t.id == new_id)
    states = {state.id: state.state for state in helper.plan(facts)}
    counts = helper.growth(facts.tickets)
    return (f"{new_id}: appended\n"
            f"waits on: {', '.join(planned.waits_on) or '-'}\n"
            f"now waits on it: {', '.join(planned.waits_on_it) or '-'}\n"
            f"Growth: original={counts['original']} added={counts['added']} "
            f"cancelled={counts['cancelled']}\n"
            f"Next: {new_id}: {helper.next_action(facts, ticket, states[new_id])}\n")


def run(helper: Any, args: Any) -> str:
    """The verb: gather, ask the rule, gather again and refuse when the plan moved, write, then run
    the bead settle on freshly gathered facts that hold the new ticket."""
    dag = Path(os.path.abspath(str(args.dag))).resolve()
    path = Path(os.path.abspath(str(args.ticket)))
    facts = helper.gather(dag)
    helper.drive_write_check(facts)
    facts.now = datetime.now(UTC).isoformat(timespec="microseconds")
    planned = plan_append(helper, facts, helper.read(facts.dag), path, helper.read(path),
                          args.reason, args.after)
    fresh = helper.gather(facts.dag)
    helper.drive_write_check(fresh)
    fresh.now = facts.now
    confirmed = plan_append(helper, fresh, helper.read(facts.dag), path, helper.read(path),
                            args.reason, args.after)
    if confirmed != planned:
        raise helper.TodoError(f"{planned.new_id}: the plan moved under append")
    for target, text in planned.writes:
        helper.atomic_write(target, text.encode())
    grown = helper.gather(facts.dag)
    grown.now = facts.now
    output = appended_output(helper, grown, planned)
    helper.settle_beads(grown)
    return output
