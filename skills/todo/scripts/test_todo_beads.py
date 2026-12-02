"""What a drive leaves in the beads tracker, on records built by hand and the tracker in fake_beads.py:
no Git, no process.

Each test puts a ticket where a verb leaves it (hand_built.py), runs the bead steps todo.main runs once
that verb succeeded, and asks what the tracker and the ticket then hold. test_todo_git.py proves the
wiring through main on a real repository.
"""

import importlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
beads_steps = importlib.import_module("beads")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")

pytestmark = pytest.mark.pure

edit, ticket = hand_built.edit, hand_built.ticket
DAG = ".agent-local/plan/example/task-sequence.md"


@pytest.fixture
def root(tmp_path):
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    return root


@pytest.fixture
def bd(monkeypatch) -> Any:
    """The tracker of the drive's primary checkout, in memory."""
    tracker = fake_beads.FakeBeads(datetime(2026, 11, 5, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(sync, "tracker", lambda project: tracker)
    return tracker


def fields(root, name="a"):
    return todo.parse_ticket(ticket(root, name).read_text())


def beads(bd):
    return {bead["id"]: bead for bead in map(json.loads, bd.export().splitlines())}


def dispatch(root, ticket_id="A", worker="absent"):
    """Dispatch one ticket as the verb does once its second look agrees: the planner's change written
    to the ticket, then the bead steps."""
    facts = hand_built.write_facts(root, [ticket_id], {ticket_id: hand_built.worker_state(worker, root, ticket_id)})
    changes = todo.plan_dispatch(facts, [ticket_id])
    for change in changes:
        change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.dispatch_beads(facts, changes)


def record(root, line):
    """Record one orchestrator line the same way."""
    records = todo.parse_records(line)
    facts = hand_built.write_facts(root, [item.id for item in records], {}, records=records)
    changes = todo.plan_record(facts, records)
    for change in changes:
        if change.updates:
            change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.record_beads(facts, changes, records)


def drive(root):
    """Facts of the drive on disk, as status reads them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def test_a_dispatched_ticket_gets_a_claimed_bead_under_its_plans_epic(root, bd, capsys):
    dispatch(root)
    bead = fields(root)["Bead"]
    held, (epic,) = beads(bd)[bead], [item for item in beads(bd).values() if item["issue_type"] == "epic"]
    assert (held["status"], held["assignee"], held["spec_id"], held["title"]) == (
        "in_progress", "tester", ".agent-local/tickets/a.md", "A: A")
    assert held["dependencies"] == [{"issue_id": bead, "depends_on_id": epic["id"], "type": "parent-child"}]
    assert (epic["spec_id"], epic["title"]) == (DAG, "example")
    assert capsys.readouterr().err == ""


def test_a_dispatch_gives_every_ticket_a_bead_and_wires_the_depends_on_edges(root, bd, capsys):
    """A DAG whose B Depends-On A: dispatching A makes a bead for each ticket - B's open and
    unclaimed - and a `blocks` edge from B's bead to A's, which is the edge the board draws."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    dispatch(root)
    a, b = (beads(bd)[fields(root, name)["Bead"]] for name in ("a", "b"))
    assert (a["status"], a["assignee"]) == ("in_progress", "tester")
    assert (b["status"], b.get("assignee")) == ("open", None)
    edge = {"issue_id": b["id"], "depends_on_id": a["id"], "type": "blocks"}
    assert edge in b["dependencies"]
    # Ticket C is on disk for no drive: only the DAG's tickets are projected.
    assert "Bead" not in fields(root, "c") and capsys.readouterr().err == ""














def four_tickets(root, bd):
    """A drive of four: N is NEW, HELD is in flight with a bead, BARE is in flight with none, DONE is COMPLETE."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text().replace("| B | - |\n", "".join(
        f"| {name} | .agent-local/tickets/{name.lower()}.md |\n" for name in ("N", "HELD", "BARE", "DONE"))))
    source = ticket(root).read_text()
    epic = beads_steps.epic(bd, DAG, "example").bead
    made = {}
    for name, stage in (("N", "NEW"), ("HELD", "BUILD"), ("BARE", "BUILD"), ("DONE", "COMPLETE")):
        text = source.replace("id: A", f"id: {name}").replace("Stage: NEW", f"Stage: {stage}")
        if name in ("HELD", "DONE"):
            made[name] = beads_steps.ticket(bd, epic, f".agent-local/tickets/{name.lower()}.md", name).bead
            assert beads_steps.claim(bd, made[name]).happened
            text = text.replace(f"Stage: {stage}", f"Stage: {stage}\nBead: {made[name]}")
        ticket(root, name.lower()).write_text(text)
    assert beads_steps.close(bd, made["DONE"], "landed").happened
    return made






def left_as(root, name, stage, **more):
    """A ticket as a verb's write leaves it at `stage`, with none of that verb's bead steps run: what a
    tracker that refused them, or a verb ended before them, leaves behind."""
    text = ticket(root, name).read_text()
    start = text.index("Stage: ")
    fields = "".join(f"\n{key.replace('_', '-')}: {json.dumps(item)}" for key, item in more.items())
    ticket(root, name).write_text(text[:start] + f'Stage: "{stage}"{fields}' + text[text.index("\n", start):])
















def land_all(root, bd, *done):
    """Tickets A and B dispatched, then each of `done` left as land leaves it, with land's bead steps run."""
    dispatch(root, "A")
    dispatch(root, "B")
    for name in done:
        edit(ticket(root, name.lower()), 'Stage: "BUILD"', 'Stage: "COMPLETE"\nLanded: "abc on feature"')
        todo.landed_bead(drive(root), name)
    (epic,) = [item for item in beads(bd).values() if item["issue_type"] == "epic"]
    return epic






