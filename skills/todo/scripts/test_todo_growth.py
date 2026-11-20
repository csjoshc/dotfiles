"""What a plan that grew or retired tickets shows in status, stats and the tracker: the cancelled
stage, the growth counts, the verb files loaded by path, and the sync hook status hands its look to.
All on records built by hand (hand_built.py) and the tracker of fake_beads.py: no Git, no process.
"""

import importlib
import json
import sys
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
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
    monkeypatch.setattr(todo, "tracker", lambda project: tracker)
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


def test_a_gate_with_nothing_left_to_prove_cannot_pass(root):
    # red-first: exempt at base a cancelled dependency already read as not COMPLETE, so the same refusal
    # fired with the same words; what is new is the path through the live-dependency rule.
    gate(root, ["A"])
    edit(ticket(root), "Stage: NEW", 'Stage: "CANCELLED"')
    before = ticket(root, "g").read_text()
    records = todo.parse_records("GATE G: PASS")
    facts = hand_built.write_facts(root, ["G"], {}, records=records)
    with pytest.raises(todo.TodoError, match="gate needs COMPLETE dependencies"):
        todo.plan_record(facts, records)
    assert ticket(root, "g").read_text() == before


def test_a_ticket_waiting_on_a_cancelled_one_is_named_and_not_dispatched(root):
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root), "Stage: NEW", 'Stage: "CANCELLED"')
    states = {state.id: state.state for state in todo.plan(drive(root))}
    assert states["B"] == todo.TicketState.WAITING
    facts = hand_built.write_facts(root, ["B"], {"B": hand_built.worker_state("absent", root, "B")})
    with pytest.raises(todo.TodoError, match="B: depends on cancelled A"):
        todo.plan_dispatch(facts, ["B"])
    warnings = [line for line in todo.status(drive(root)).splitlines() if line.startswith("WARNING: B")]
    assert warnings == ["WARNING: B: depends on cancelled A; change its Depends-On or cancel it"]


def test_no_verb_acts_on_a_cancelled_ticket(tmp_path):
    """A ticket cancelled after a COMPLETE result and a VERIFIED review: the dispatch, each record
    line and the landing's entry still refuse it, and its file is unchanged."""
    root = Path(tempfile.mkdtemp(dir=tmp_path.resolve()))
    state = hand_built.landing_state(
        "verified", root,
        edits=[('Stage: "BUILD"', 'Stage: "CANCELLED"\nCancelled-Reason: "the plan dropped it"')])
    before = ticket(root).read_text()
    with pytest.raises(todo.TodoError, match="A: dispatch requires NEW or unlanded BUILD"):
        todo.plan_dispatch(state.facts, ["A"])
    with pytest.raises(todo.TodoError, match="land requires a VERIFIED worker"):
        todo.landing_step(state.facts, state.ticket, state.worker, state.seen, state.log)
    for line, refusal in (("RESULT: A COMPLETE " + "b" * 40, "A: RESULT needs a dispatched builder"),
                          ("# VERDICT A: VERIFIED", "A: verdict needs an earlier COMPLETE"),
                          ("STAGE A: FAILED why", "A: cannot change a cancelled ticket")):
        records = todo.parse_records(line)
        facts = hand_built.write_facts(
            root, ["A"], {"A": hand_built.worker_state("absent", root)}, records=records)
        with pytest.raises(todo.TodoError, match=refusal):
            todo.plan_record(facts, records)
    assert ticket(root).read_text() == before


def test_a_cancelled_tickets_worker_blocks_no_wave(root):
    """A cancelled ticket's recorded Worktree no longer counts: B writes the path A's worker did and
    its dispatch is still planned."""
    edit(ticket(root), "Stage: NEW", 'Stage: "CANCELLED"\nWorktree: /work')
    edit(ticket(root, "b"), "path: b.py", "path: a.py")
    facts = hand_built.write_facts(root, ["B"], {"B": hand_built.worker_state("absent", root, "B")})
    changes = todo.plan_dispatch(facts, ["B"])
    assert [change.ticket.id for change in changes] == ["B"]


def test_a_dispatch_leaves_a_cancelled_ticket_out_of_the_tracker(root, bd, capsys):
    """A cancelled ticket gets no bead made and no `blocks` edge wired when another ticket
    dispatches, and its skip prints no warning."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "b"), "Stage: NEW", 'Stage: "CANCELLED"')
    dispatch(root, "A")
    held = beads(bd)
    assert "Bead" not in fields(root, "b")
    assert set(held) == {fields(root)["Bead"],
                       next(item["id"] for item in held.values() if item["issue_type"] == "epic")}
    assert not [edge for item in held.values() for edge in item["dependencies"] if edge["type"] == "blocks"]
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize(("old", "new", "refusal"), [
    pytest.param("Depends-On: []\n", "", "A: Depends-On is required", id="no-depends-on"),
    pytest.param("Risk: low\n", "", "A: Files and Risk are required", id="no-risk"),
    pytest.param("Files:\n  - action: MODIFY\n    path: a.py\n", "", "A: Files and Risk are required",
                 id="no-files"),
    pytest.param("## Scope\nTest\n", "", "A: expected one ## Scope section", id="section-missing"),
    pytest.param("## Scope\nTest\n", "## Scope\nTest\n## Scope\nAgain\n", "A: expected one ## Scope section",
                 id="section-twice"),
    pytest.param("path: a.py", "path: ../a.py", "unsafe Files path", id="unsafe-path"),
])
def test_check_form_refuses_each_fault_on_its_own(root, old, new, refusal):
    """Called on a ticket, check_form itself refuses each of its faults; in a dispatch another
    check can name the same fault first, which is why these legs stand on their own."""
    edit(ticket(root), old, new)
    ticket_a = next(item for item in drive(root).tickets if item.id == "A")
    with pytest.raises(todo.TodoError, match=refusal):
        todo.check_form(ticket_a)


def test_status_prints_the_growth_line(root):
    grown(root)
    lines = todo.status(drive(root)).splitlines()
    assert "Growth: original=3 added=1 cancelled=1" in lines
    identity = next(line for line in lines if line.startswith("Feature identity:"))
    first_row = next(line for line in lines if line.startswith("A\t"))
    assert lines.index(identity) < lines.index("Growth: original=3 added=1 cancelled=1") < lines.index(first_row)


def test_stats_counts_growth_per_plan(root):
    grown(root)
    row = todo.stats([root / hand_built.DAG], False).splitlines()[0]
    assert "impl=0/3" in row and "gates=0/1" in row
    assert "original=3" in row and "added=1" in row and "cancelled=1" in row
    data = json.loads(todo.stats([root / hand_built.DAG], True))
    assert {key: data["plans"][0][key] for key in ("original", "added", "cancelled")} == {
        "original": 3, "added": 1, "cancelled": 1}


def test_status_closes_a_cancelled_tickets_bead_with_its_reason(root, bd, capsys):
    dispatch(root, "A")
    bead = fields(root)["Bead"]
    left_as(root, "a", "CANCELLED", Cancelled_Reason="the plan dropped it")
    todo.settle_beads(drive(root))
    held = beads(bd)[bead]
    assert (held["status"], held["close_reason"]) == ("closed", "Cancelled by the plan: the plan dropped it")
    before = beads(bd)
    todo.settle_beads(drive(root))
    assert beads(bd) == before and capsys.readouterr().err == ""


def test_the_epic_closes_once_nothing_is_left_to_build(root, bd, capsys):
    dispatch(root, "A")
    dispatch(root, "B")
    (epic,) = [item["id"] for item in beads(bd).values() if item["issue_type"] == "epic"]
    left_as(root, "a", "COMPLETE", Landed="abc on feature")
    left_as(root, "b", "CANCELLED", Cancelled_Reason="dropped")
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert (held[epic]["status"], held[epic]["close_reason"]) == ("closed", "every ticket landed")
    assert capsys.readouterr().err == ""


def test_the_epic_closes_at_land_when_the_rest_is_cancelled(root, bd, capsys):
    """The epic close landed_bead makes counts a cancelled ticket as done too: landing the last
    complete ticket with the other one cancelled closes the plan's epic."""
    left_as(root, "b", "CANCELLED", Cancelled_Reason="dropped")
    dispatch(root, "A")
    (epic,) = [item["id"] for item in beads(bd).values() if item["issue_type"] == "epic"]
    left_as(root, "a", "COMPLETE", Landed="1111 on feature")
    todo.landed_bead(drive(root), "A")
    held = beads(bd)
    assert (held[epic]["status"], held[epic]["close_reason"]) == ("closed", "every ticket landed")
    assert capsys.readouterr().err == ""


def test_the_new_verbs_parse_and_their_stubs_refuse(root, capsys):
    dag = str(root / hand_built.DAG)
    before = hand_built.snapshot(root)
    for argv in (["append", dag, "new-ticket.md", "--reason", "why"], ["cancel", dag, "A", "--reason", "why"]):
        assert todo.main(argv) == 1
        out, err = capsys.readouterr()
        assert out == "" and err.startswith("todo: ") and "not built yet" in err
    for argv in (["append", dag, "new-ticket.md"], ["cancel", dag, "A"]):
        with pytest.raises(SystemExit):
            todo.main(argv)
    assert hand_built.snapshot(root) == before


def test_a_verb_in_its_own_file_runs_with_the_helper_handed_in(root, monkeypatch, capsys):
    seen = {}

    class Verb:
        @staticmethod
        def run(helper, args):
            seen["helper"], seen["args"] = helper, args
            return "one line\n"

    monkeypatch.setattr(todo, "verb_file", lambda name: Verb)
    dag = str(root / hand_built.DAG)
    assert todo.main(["append", dag, "new-ticket.md", "--reason", "why", "--after", "A"]) == 0
    assert capsys.readouterr().out == "one line\n"
    assert seen["helper"] is todo
    args = seen["args"]
    assert (args.verb, args.ticket, args.reason, args.after) == ("append", Path("new-ticket.md"), "why", "A")
    assert todo.main(["cancel", dag, "B", "--reason", "dropped", "--with-dependents"]) == 0
    args = seen["args"]
    assert (args.verb, args.id, args.reason, args.with_dependents) == ("cancel", "B", "dropped", True)


def test_status_hands_the_plan_to_sync_once(root, bd, monkeypatch):
    dispatch(root, "A")
    bead = fields(root)["Bead"]
    left_as(root, "a", "CANCELLED", Cancelled_Reason="dropped")
    calls = []

    class Sync:
        @staticmethod
        def settle(helper, facts, run, seen):
            calls.append((helper, facts, run, seen, beads(bd)[bead]["status"]))

    monkeypatch.setattr(todo, "verb_file", lambda name: Sync)
    facts = drive(root)
    todo.settle_beads(facts)
    assert len(calls) == 1
    helper, handed, run, seen, status_when_called = calls[0]
    # After the helper's own bead steps: the cancelled ticket's bead was already closed.
    assert helper is todo and handed is facts and run is bd and status_when_called == "closed"
    assert seen.happened and bead in seen.beads


def test_status_touches_a_bead_in_flight_with_the_time(root, bd, monkeypatch):
    dispatch(root, "A")
    bead = fields(root)["Bead"]
    monkeypatch.setattr(todo, "gather", lambda dag: drive(root))
    monkeypatch.setattr(todo, "observe_baseline", lambda facts: None)
    times = iter(["2026-11-05T12:00:00+00:00", "2026-11-05T12:01:00+00:00"])

    class Clock(datetime):
        """Still a datetime, so any other datetime call on the status path keeps working."""

        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(next(times))

    monkeypatch.setattr(todo, "datetime", Clock)
    assert todo.main(["status", str(root / hand_built.DAG)]) == 0
    first = dict(beads(bd)[bead])
    assert first["metadata"]["todo_touched"] == "2026-11-05T12:00:00.000000+00:00"
    assert first["updated_at"] == bd.now.isoformat()
    bd.pass_time(minutes=1)
    assert todo.main(["status", str(root / hand_built.DAG)]) == 0
    moved = beads(bd)[bead]
    assert moved["metadata"]["todo_touched"] == "2026-11-05T12:01:00.000000+00:00"
    assert moved["updated_at"] == bd.now.isoformat() != first["updated_at"]
