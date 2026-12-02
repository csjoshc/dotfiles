"""What a plan that grew or retired tickets shows in status, stats and the tracker: the cancelled
stage, the growth counts, the append and cancel verb modules, and the sync hook status hands its look to.
All on records built by hand (hand_built.py) and the tracker of fake_beads.py: no Git, no process.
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
append = importlib.import_module("append")
cancel = importlib.import_module("cancel")
drive_ops = importlib.import_module("drive_ops")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")

pytestmark = pytest.mark.pure

edit, ticket = hand_built.edit, hand_built.ticket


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


def drive(root):
    """Facts of the drive on disk, as status reads them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def dispatch(root, ticket_id="A", worker="absent"):
    """Dispatch one ticket as the verb does: the planner's change written to the ticket, then the
    bead steps that hold it."""
    facts = hand_built.write_facts(
        root, [ticket_id], {ticket_id: hand_built.worker_state(worker, root, ticket_id)})
    changes = todo.plan_dispatch(facts, [ticket_id])
    for change in changes:
        change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.dispatch_beads(facts, changes)


def left_as(root, name, stage, **more):
    """A ticket as a verb's write leaves it at `stage`, none of the verb's bead steps run."""
    text = ticket(root, name).read_text()
    start = text.index("Stage: ")
    extra = "".join(f"\n{key.replace('_', '-')}: {json.dumps(item)}" for key, item in more.items())
    ticket(root, name).write_text(text[:start] + f'Stage: "{stage}"{extra}' + text[text.index("\n", start):])


def gate(root, deps):
    """Append gate ticket G to the plan, waiting on deps."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + "| G | .agent-local/tickets/g.md |\n")
    source = ticket(root).read_text()
    (root / hand_built.TICKETS / "g.md").write_text(
        source.replace("id: A", "id: G").replace("Stage: NEW", 'Stage: NEW\nType: "integration-gate"')
              .replace("Depends-On: []", f"Depends-On: [{', '.join(deps)}]"))


def grown(root):
    """The drive the growth counts name: A, cancelled B and C are original, D joined the plan later,
    G is its gate and counts in none."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + "".join(
        f"| {name} | .agent-local/tickets/{name.lower()}.md |\n" for name in ("C", "D")))
    gate(root, ["A"])
    source = ticket(root).read_text()
    (root / hand_built.TICKETS / "d.md").write_text(
        source.replace("id: A", "id: D")
              .replace("Stage: NEW", 'Stage: NEW\nAdded-At: "2026-11-05T10:00:00+00:00"'))
    edit(ticket(root, "b"), "Stage: NEW", 'Stage: "CANCELLED"')


def test_a_cancelled_ticket_reads_as_cancelled_with_no_action(root):
    edit(ticket(root), "Stage: NEW", 'Stage: "CANCELLED"')
    lines = todo.status(drive(root)).splitlines()
    row = next(line for line in lines if line.startswith("A\t"))
    assert "\tStage=CANCELLED\tstate=cancelled\t" in row
    assert lines[lines.index(row) + 1] == "Next: A: HALT: CANCELLED; no action"


def test_a_gate_does_not_wait_for_a_cancelled_ticket(root):
    gate(root, ["A", "B"])
    edit(ticket(root), "Stage: NEW", 'Stage: "COMPLETE"')
    edit(ticket(root, "b"), "Stage: NEW", 'Stage: "CANCELLED"')
    facts = drive(root)
    states = {state.id: state.state for state in todo.plan(facts)}
    assert states["G"] == todo.TicketState.GATE_PENDING
    facts.templates = hand_built.TEMPLATES
    (name, brief), = todo.briefs(facts, "gate", ["G"])
    slice_line = next(line for line in brief.splitlines() if line.startswith("**Slice tickets:**"))
    assert str(ticket(root)) in slice_line and str(ticket(root, "b")) not in slice_line
    records = todo.parse_records("GATE G: PASS")
    facts = hand_built.write_facts(root, ["G"], {}, records=records)
    changes = todo.plan_record(facts, records)
    assert changes[0].updates["Stage"] == todo.Stage.COMPLETE
    for change in changes:
        change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    assert fields(root, "g")["Stage"] == "COMPLETE" and fields(root, "g")["Review"].startswith("PASS")






























