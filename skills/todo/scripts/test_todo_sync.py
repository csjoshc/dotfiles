"""What a settle writes beyond each ticket's own bead: the sync rules of sync.py, run by
settle_beads at the end of status.

Each test puts a drive where a change to the plan leaves it (hand_built.py), runs the settle
status runs, and asks what the tracker and the tickets then hold - never which arguments `bd`
got. The last test runs the five new steps of beads.py on the installed `bd` and on the tracker
in memory, and requires the two to agree, as test_beads.py does for the steps that were.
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
drive_ops = importlib.import_module("drive_ops")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")
beads_steps = importlib.import_module("beads")

edit, ticket = hand_built.edit, hand_built.ticket
DAG = ".agent-local/plan/example/task-sequence.md"
TICKETS = ".agent-local/tickets/"
REMOVED = "Cancelled by the plan: removed from the task sequence"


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


def epic_of(bd):
    (epic,) = [item["id"] for item in beads(bd).values() if item["issue_type"] == "epic"]
    return epic


def dispatch(root, ticket_id="A", worker="absent"):
    """Dispatch one ticket as the verb does once its second look agrees: the planner's change written
    to the ticket, then the bead steps."""
    facts = hand_built.write_facts(root, [ticket_id], {ticket_id: hand_built.worker_state(worker, root, ticket_id)})
    changes = todo.plan_dispatch(facts, [ticket_id])
    for change in changes:
        change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.dispatch_beads(facts, changes)


def drive(root):
    """Facts of the drive on disk, as status reads them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def land_all(root, bd, *done):
    """Tickets A and B dispatched, then each of `done` left as land leaves it, with land's bead steps run."""
    dispatch(root, "A")
    dispatch(root, "B")
    for name in done:
        edit(ticket(root, name.lower()), 'Stage: "BUILD"', 'Stage: "COMPLETE"\nLanded: "abc on feature"')
        todo.landed_bead(drive(root), name)
    return beads(bd)[epic_of(bd)]


def grow_dag(root, *rows):
    dag = root / hand_built.DAG
    edit(dag, "| B | - |\n", "| B | - |\n" + "".join(f"| {row} | {TICKETS}{row.lower()}.md |\n" for row in rows))


@pytest.mark.pure
def test_status_names_a_missing_live_bead_without_replacing_its_id(root, bd, capsys):
    dispatch(root)
    bead = fields(root, "b")["Bead"]
    del bd.beads[bead]
    todo.settle_beads(drive(root))
    assert fields(root, "b")["Bead"] == bead
    assert bead not in beads(bd)
    assert f"recorded Bead {bead} is missing" in capsys.readouterr().err


@pytest.mark.pure
def test_status_recovers_the_existing_bead_after_an_interrupted_append(root, bd):
    dispatch(root)
    grow_dag(root, "C")
    epic = epic_of(bd)
    spec = f"{TICKETS}c.md"
    first = beads_steps.ticket(bd, epic, spec, "C: C").bead
    todo.settle_beads(drive(root))
    assert fields(root, "c")["Bead"] == first
    assert [key for key, row in beads(bd).items() if row.get("spec_id") == spec] == [first]
























































def sync_steps(run):
    """The five new steps as a settle takes them, in one script on either tracker: which happened."""
    epic = beads_steps.epic(run, DAG, "Example plan")
    a = beads_steps.ticket(run, epic.bead, f"{TICKETS}a.md", "Ticket a")
    b = beads_steps.ticket(run, epic.bead, f"{TICKETS}b.md", "Ticket b")
    stray = beads_steps.ticket(run, epic.bead, "notes/stray.md", "a stray note")
    steps = [
        epic, a, b, stray,
        beads_steps.children(run, epic.bead),
        beads_steps.retitle(run, a.bead, "Ticket a renamed"),
        beads_steps.retype(run, b.bead, "spike"),
        beads_steps.depend(run, b.bead, a.bead),
        beads_steps.undepend(run, b.bead, a.bead),
        beads_steps.undepend(run, b.bead, a.bead),   # an edge that is gone answers the same way
        beads_steps.undepend(run, b.bead, "t-9"),     # an unknown blocker
        beads_steps.undepend(run, "t-9", a.bead),     # an unknown dependent
        beads_steps.mark(run, a.bead, [("todo_added_at", "2026-11-17T00:00:00Z"), ("todo_added_reason", "new scope")]),
        beads_steps.mark(run, epic.bead, [("todo_original", "3"), ("todo_added", "1"), ("todo_cancelled", "1")]),
        beads_steps.close(run, a.bead, "landed"),
        beads_steps.retitle(run, a.bead, "closed and renamed"),  # update answers a closed bead too
        beads_steps.children(run, epic.bead),
    ]  # fmt: skip
    return [step.happened for step in steps]


def sync_shown(text):
    """What an export says of each bead, by the file it names: title, kind, status, marks and links."""
    all_beads = [json.loads(line) for line in text.splitlines() if line.strip()]
    all_beads = [b for b in all_beads if b.get("_type", "issue") == "issue"]
    spec = {b["id"]: b["spec_id"] for b in all_beads}
    parent_of = {b["id"]: next((d["depends_on_id"] for d in b.get("dependencies", [])
                              if d["type"] == "parent-child"), "") for b in all_beads}
    return {
        b["spec_id"]: {
            "title": b["title"], "issue_type": b["issue_type"], "status": b["status"],
            "metadata": b.get("metadata"), "under": spec.get(parent_of[b["id"]]),
            "waits": sorted(spec.get(d["depends_on_id"], "?") for d in b.get("dependencies", [])
                            if d["type"] == "blocks"),
        }
        for b in all_beads
    }


HAPPENED = [True] * 10 + [False] * 2 + [True] * 5


