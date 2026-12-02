"""A spike: a ticket with Type: spike and a Time-Box that reads only, is dispatched with no
worktree or branch, ends in its note under the plan's reports/, and is never reviewed or landed.

All but one test give the rules records built by hand (hand_built.py) and the tracker of
fake_beads.py: no Git, no process. The one real check drives a dispatch and a record through
todo.main in a repository this file builds, marked slow.
"""

import importlib
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
fake_beads = importlib.import_module("fake_beads")

edit, snapshot, ticket, paths = hand_built.edit, hand_built.snapshot, hand_built.ticket, hand_built.paths
NOW = hand_built.NOW
# What main() composes for facts.templates: the shared brief file plus the spike companion.
SPIKE_TEMPLATES = hand_built.TEMPLATES + "\n" + (
    Path(__file__).resolve().parents[1] / "references/spike-templates.md").read_text()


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


def spike(root, name="s", deps="[]", time_box="2h"):
    """A spike ticket's row in the plan's table and its file on disk: Type: spike, the Time-Box
    given, and Files that only VERIFY."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + f"| {name.upper()} | .agent-local/tickets/{name}.md |\n")
    (root / hand_built.TICKETS / f"{name}.md").write_text(
        f"---\nid: {name.upper()}\ntitle: question\nStage: NEW\nType: spike\nRisk: low\n"
        f"Depends-On: {deps}\nTime-Box: {time_box}\n"
        "Files:\n  - action: VERIFY\n    path: source.py\n---\n## Scope\nTest\n"
        "\n## Acceptance Criteria → Tests\nWorks\n\n## Verify\ntrue\n")


def drive(root):
    """Facts of the drive on disk, as status reads them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def spike_facts(root, ids, records=None, **given):
    """The write-verb facts a spike is selected for: no worker record is handed in, since a
    spike's dispatch and record never judge one."""
    facts = hand_built.write_facts(root, ids, {}, records=records, **given)
    facts.templates = SPIKE_TEMPLATES
    return facts


def dispatch_plan(root, ticket_id="S", gone=False):
    return spike_facts(root, [ticket_id]), todo.plan_dispatch(spike_facts(root, [ticket_id]), [ticket_id], gone)


def applied(facts, changes):
    """What act_dispatch and act_record write: each change's updates, in order."""
    for change in changes:
        if change.updates:
            change.ticket.path.write_text(todo.updated_text(change.ticket, change.updates))


def dispatch(root, ticket_id="S", gone=False):
    """The verb's whole dispatch for a spike: the change written, then the bead steps. Needs bd."""
    facts, changes = dispatch_plan(root, ticket_id, gone)
    applied(facts, changes)
    todo.dispatch_beads(facts, changes)
    return changes


def record(root, line):
    """The verb's whole record of one returned line: the changes written, then the bead steps."""
    records = todo.parse_records(line)
    facts = spike_facts(root, [item.id for item in records], records=records)
    changes = todo.plan_record(facts, records)
    applied(facts, changes)
    todo.record_beads(facts, changes, records)
    return changes


@pytest.mark.pure
@pytest.mark.parametrize(("old", "new", "refusal"), [pytest.param("action: VERIFY", "action: MODIFY", "a spike's Files only read",
                 id="written-path")])
def test_a_spike_needs_a_time_box_and_writes_nothing(root, old, new, refusal):
    """check_form passes a well-formed spike and refuses each fault by its own name."""
    spike(root)
    ticket_s = next(item for item in drive(root).tickets if item.id == "S")
    todo.check_form(ticket_s)
    edit(ticket(root, "s"), old, new)
    ticket_s = next(item for item in drive(root).tickets if item.id == "S")
    with pytest.raises(todo.TodoError, match=refusal):
        todo.check_form(ticket_s)


@pytest.mark.pure
def test_dispatching_a_spike_cuts_no_worktree_and_prints_its_brief(root):
    spike(root)
    facts, (change,) = dispatch_plan(root)
    # The act would run no Git write: its change is the ticket fields and the brief alone.
    assert change.operation == ""
    assert set(change.updates) == {"Stage", "Dispatched-At", "Dispatches", "Ticket-Hash"}
    assert (change.updates["Stage"], change.updates["Dispatched-At"], change.updates["Dispatches"]) == (
        todo.Stage.BUILD, NOW, "1")
    brief = change.output
    for expected in (str(ticket(root, "s")), f"{root}/feature",
                     str(paths(root)["reports"] / "S-note.md"), "2h", "RESULT: S COMPLETE"):
        assert expected in brief
    applied(facts, [change])
    held = fields(root, "s")
    assert held["Stage"] == "BUILD" and "Worktree" not in held and "Branch" not in held and "Base" not in held








































def setup_git(cwd, *args, input=None):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True, timeout=10,
                            input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


def build_repository(root):
    """The repository of hand_built.py, for real: a primary `repo` cloned from a bare origin, and two
    linked worktrees, `feature` and `other`, each on a branch of its name, all at one commit."""
    origin = root / "origin.git"
    origin.mkdir(parents=True)
    setup_git(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
    setup_git(origin, "fast-import", "--quiet", "--done", input=(
        "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
        "data 4\nbase\n\ndone\n"))
    primary = root / "repo"
    setup_git(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(primary))
    (primary / ".git/info").mkdir(parents=True, exist_ok=True)
    (primary / ".git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
    setup_git(primary, "worktree", "add", "-qb", "feature", str(root / "feature"))
    setup_git(primary, "worktree", "add", "-qb", "other", str(root / "other"))


