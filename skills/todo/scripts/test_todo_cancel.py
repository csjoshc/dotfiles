"""todo.py cancel: a ticket that will not be built is marked CANCELLED with its time and reason,
keeps its row in the DAG with a (cancelled ...) mark, and its bead closes with the reason.
--with-dependents takes the live tickets that wait on it; a gate is never one of them.

The pure tests run the verb on records built by hand (hand_built.py), with gather() replaced by a
fresh read of the drive on disk and the tracker of fake_beads.py where a bead is in play; a refusal
is checked against a byte-for-byte snapshot of the whole drive. The last test builds a real
repository and drives cancel through main, as test_todo_git.py does for the other verbs.
"""

import contextlib
import importlib
import io
import json
import re
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
plan_io = importlib.import_module("plan_io")
drive_ops = importlib.import_module("drive_ops")
sync = importlib.import_module("sync")
cancel = importlib.import_module("cancel")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")

edit, ticket, snapshot = hand_built.edit, hand_built.ticket, hand_built.snapshot


@pytest.fixture
def root(tmp_path):
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    return root


@pytest.fixture(autouse=True)
def bd(monkeypatch) -> Any:
    """The tracker of the drive's primary checkout, in memory, for every test: cancel's settle looks
    for the plan's epic even when no ticket names a bead, and a test must not reach the real `bd`."""
    tracker = fake_beads.FakeBeads(datetime(2026, 11, 5, 12, 0, tzinfo=UTC))
    monkeypatch.setattr(sync, "tracker", lambda project: tracker)
    return tracker


@pytest.fixture(autouse=True)
def write_state(request, monkeypatch):
    """The drive-wide write check answered as a healthy drive, for every test on the hand-built drive."""
    if "root" in request.fixturenames:
        return hand_built.write_states(monkeypatch, request.getfixturevalue("root"))
    return None


@pytest.fixture
def observed(root, monkeypatch):
    """gather() answered by a fresh read of the drive on disk, so run() gathers, asks and gathers
    again against what the writes leave."""
    monkeypatch.setattr(drive_ops, "gather", lambda dag: drive(root))


def fields(root, name="a"):
    return todo.parse_ticket(ticket(root, name).read_text())


def beads(bd):
    return {bead["id"]: bead for bead in map(json.loads, bd.export().splitlines())}


def drive(root):
    """Facts of the drive on disk, as gather() reads them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def args(dag, ticket_id, reason, with_dependents=False):
    argv = ["cancel", str(dag), ticket_id, "--reason", reason]
    if with_dependents:
        argv.append("--with-dependents")
    return todo.build_parser()[0].parse_args(argv)


def run(root, ticket_id, reason, with_dependents=False):
    return cancel.run(args(root / hand_built.DAG, ticket_id, reason, with_dependents))


def intent_column(root):
    """Give the drive's ticket table the Intent column the real DAGs carry, so the mark has a cell."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text().replace(
        "| Ticket | Path |\n|---|---|", "| Ticket | Path | Intent |\n|---|---|---|")
        .replace("| A | .agent-local/tickets/a.md |", "| A | .agent-local/tickets/a.md | build A |")
        .replace("| B | - |", "| B | - | build B |"))


def dag_row(dag_text, *cells):
    """One ticket-table row, with an Intent cell when the table has the column."""
    return "| " + " | ".join([*cells, *(["-"] if "| Intent |" in dag_text else [])]) + " |\n"


def add_row(root, ticket_id):
    dag = root / hand_built.DAG
    dag.write_text(
        dag.read_text() + dag_row(dag.read_text(), ticket_id, f".agent-local/tickets/{ticket_id.lower()}.md"))


def gate(root, deps):
    """Append gate ticket G to the plan, waiting on deps."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + dag_row(dag.read_text(), "G", ".agent-local/tickets/g.md"))
    source = ticket(root).read_text()
    (root / hand_built.TICKETS / "g.md").write_text(
        source.replace("id: A", "id: G").replace("Stage: NEW", 'Stage: NEW\nType: "integration-gate"')
              .replace("Depends-On: []", f"Depends-On: [{', '.join(deps)}]"))


def left_as(root, name, stage, **more):
    """A ticket as a verb's write leaves it at `stage`, with none of the verb's bead steps run."""
    text = ticket(root, name).read_text()
    start = text.index("Stage: ")
    extra = "".join(f"\n{key.replace('_', '-')}: {json.dumps(item)}" for key, item in more.items())
    ticket(root, name).write_text(text[:start] + f'Stage: "{stage}"' + extra + text[text.index("\n", start):])


def dispatch(root, ticket_id="A"):
    """Dispatch one ticket as the verb does: the planner's change written, then the bead steps."""
    facts = hand_built.write_facts(
        root, [ticket_id], {ticket_id: hand_built.worker_state("absent", root, ticket_id)})
    changes = todo.plan_dispatch(facts, [ticket_id])
    for change in changes:
        change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.dispatch_beads(facts, changes)


def record(root, line):
    """Record one returned line the same way."""
    records = todo.parse_records(line)
    facts = hand_built.write_facts(root, [item.id for item in records], {}, records=records)
    changes = todo.plan_record(facts, records)
    for change in changes:
        if change.updates:
            change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))
    todo.record_beads(facts, changes, records)


def returned(root, name="a", worker=None):
    """A ticket whose builder returned: BUILD with its worktree and branch recorded, and a result."""
    left_as(root, name, "BUILD", Worktree=str(worker or f"/work-{name}"), Branch=f"feature-{name}",
            Builder_Result="BUILD halted (2026-11-05T12:00:00+00:00)")


@pytest.mark.pure
def test_cancel_marks_the_ticket_and_keeps_its_row(root, observed):
    intent_column(root)
    output = run(root, "A", "no longer needed")
    written = fields(root)
    assert (written["Stage"], written["Cancelled-Reason"]) == ("CANCELLED", "no longer needed")
    assert written["Cancelled-At"]
    row = next(line for line in (root / hand_built.DAG).read_text().splitlines()
               if line.startswith("| A |"))
    assert row.endswith(f"build A (cancelled {written['Cancelled-At'][:10]}: no longer needed) |")
    assert output.splitlines() == [
        "A: CANCELLED (no longer needed)",
        "Growth: original=2 added=0 cancelled=1",
    ]


@pytest.mark.pure
@pytest.mark.parametrize(("state", "refusal"), [("inside-worker", "caller is inside recorded worker")])
def test_cancel_refuses_where_dispatch_would_not_write(root, observed, write_state, state, refusal):
    """cancel runs the drive-wide write checks dispatch runs before its first write."""
    edit(ticket(root, "a"), "Stage: NEW", 'Stage: "BUILD"\nWorktree: "' + str(hand_built.worker_path(root)) + '"')
    write_state(state)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=re.escape(refusal)):
        run(root, "B", "no longer needed")
    assert snapshot(root) == before






























































def setup_git(cwd, *args, input=None):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                            timeout=10, input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


def build_repository(root):
    """A primary `repo` cloned from a bare origin, and two linked worktrees, `feature` and `other`,
    each on a branch of its own name, all at one commit."""
    origin = root / "origin.git"
    origin.mkdir(parents=True)
    setup_git(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
    setup_git(origin, "fast-import", "--quiet", "--done", input=(
        "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
        "data 4\nbase\n\ndone\n"))
    primary = root / "repo"
    setup_git(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(primary))
    (primary / ".git/info").mkdir(exist_ok=True)
    (primary / ".git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
    setup_git(primary, "worktree", "add", "-qb", "feature", str(root / "feature"))
    setup_git(primary, "worktree", "add", "-qb", "other", str(root / "other"))


def said(argv):
    """What todo.main prints when it accepts argv."""
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert todo.main(argv) == 0, argv
    return out.getvalue()


