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
import os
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
@pytest.mark.parametrize(("state", "refusal"), [
    ("inside-worker", "caller is inside recorded worker"),
    ("agent-local-tracked", ".agent-local/ must be ignored"),
    ("baseline-unfinished", "missing finished Baseline-Log"),
])
def test_cancel_refuses_where_dispatch_would_not_write(root, observed, write_state, state, refusal):
    """cancel runs the drive-wide write checks dispatch runs before its first write."""
    edit(ticket(root, "a"), "Stage: NEW", 'Stage: "BUILD"\nWorktree: "' + str(hand_built.worker_path(root)) + '"')
    write_state(state)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=re.escape(refusal)):
        run(root, "B", "no longer needed")
    assert snapshot(root) == before


@pytest.mark.pure
def test_cancel_refuses_a_drive_that_stops_being_writable_before_it_writes(root, observed, monkeypatch):
    """The gather that confirms the plan is checked again, as dispatch checks its fresh gather."""
    looks = iter(["healthy", "baseline-unfinished"])
    monkeypatch.setattr(drive_ops, "observe_write", lambda facts: hand_built.write_seen(next(looks), root))
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=re.escape("missing finished Baseline-Log")):
        run(root, "B", "no longer needed")
    assert snapshot(root) == before


@pytest.mark.pure
@pytest.mark.parametrize("state", ["directory-gone", "never-added"])
def test_cancel_winds_down_a_plan_whose_feature_worktree_is_broken(root, monkeypatch, state):
    """A missing or unregistered feature worktree refuses dispatch and append, never cancel:
    cancel is how such a plan is wound down."""
    broken = hand_built.feature_state(state, root)
    edit(root / hand_built.DAG, f"Feature-Worktree: {root}/feature", f"Feature-Worktree: {broken.header['Feature-Worktree']}")

    def gathered(dag):
        header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
        return todo.drive_facts(root / hand_built.DAG, header, entries, broken.worktrees, broken.seen)

    monkeypatch.setattr(drive_ops, "gather", gathered)
    assert gathered(None).feature_errors
    output = run(root, "B", "the plan is wound down")
    assert fields(root, "b")["Stage"] == "CANCELLED" and "B: CANCELLED" in output


@pytest.mark.pure
def test_cancel_closes_the_bead_with_the_reason(root, bd, observed):
    dispatch(root)
    record(root, "RESULT: A BUILD halted")
    bead = fields(root)["Bead"]
    output = run(root, "A", "dropped from the plan")
    assert "A: CANCELLED (dropped from the plan)" in output.splitlines()
    held = beads(bd)[bead]
    assert (held["status"], held["close_reason"]) == (
        "closed", "Cancelled by the plan: dropped from the plan")
    # The drive's table has no Intent column: the fields are written and no mark is added.
    assert "| A | .agent-local/tickets/a.md |" in (root / hand_built.DAG).read_text().splitlines()


@pytest.mark.pure
def test_cancel_refuses_a_ticket_in_flight(root, observed):
    left_as(root, "a", "BUILD", Worktree="/work-a", Branch="feature-a")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="A: its builder may still be running"):
        run(root, "A", "dropped")
    assert snapshot(root) == before


@pytest.mark.pure
@pytest.mark.parametrize("state, refusal", [
    pytest.param("complete", "A: already complete", id="complete"),
    pytest.param("landing", "A: its landing has begun", id="landing"),
    pytest.param("landing-pending", "A: its landing has begun", id="landing-pending"),
    pytest.param("scratch", "A: landing scratch is still on disk", id="scratch"),
])
def test_cancel_refuses_a_landed_or_landing_ticket(root, observed, state, refusal):
    if state == "complete":
        left_as(root, "a", "COMPLETE", Landed="abc on feature",
                Completed_At="2026-11-05T12:00:00+00:00")
    elif state == "landing":
        left_as(root, "a", "BUILD", Worktree="/work-a", Branch="feature-a", Landed="abc on feature")
    elif state == "landing-pending":
        left_as(root, "a", "BUILD", Worktree="/work-a", Branch="feature-a",
                Builder_Result="COMPLETE " + "b" * 40 + " (2026-11-05T12:00:00+00:00)",
                Review="VERIFIED (2026-11-05T12:00:00+00:00)")
        hand_built.worker_path(root).with_name("example-a-land").mkdir(parents=True)
    else:
        returned(root)
        hand_built.worker_path(root).with_name("example-a-land").mkdir(parents=True)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=refusal):
        run(root, "A", "dropped")
    assert snapshot(root) == before


@pytest.mark.pure
def test_cancel_refuses_while_a_live_ticket_depends_on_it(root, observed):
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=re.escape("A: live tickets depend on it: B, C")):
        run(root, "A", "dropped")
    assert snapshot(root) == before


@pytest.mark.pure
def test_with_dependents_cancels_each_and_names_them(root, observed):
    intent_column(root)
    add_row(root, "C")
    gate(root, ["A", "B", "C"])
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    output = run(root, "A", "not needed", with_dependents=True)
    lines = output.splitlines()
    assert "A: CANCELLED (not needed)" in lines
    assert "B: CANCELLED (depends on cancelled A)" in lines
    assert "C: CANCELLED (depends on cancelled A)" in lines
    for name in ("a", "b", "c"):
        written = fields(root, name)
        assert written["Stage"] == "CANCELLED"
        assert written["Cancelled-Reason"] == ("not needed" if name == "a" else "depends on cancelled A")
    dag = (root / hand_built.DAG).read_text()
    for ticket_id in ("A", "B", "C"):
        row = next(line for line in dag.splitlines() if line.startswith(f"| {ticket_id} |"))
        assert "(cancelled " in row
    # The gate waited on them but is never a dependent: it stays NEW and is named in the warning.
    assert fields(root, "g")["Stage"] == "NEW"
    assert any(line.startswith("WARNING: G:") for line in lines)
    assert "Growth: original=3 added=0 cancelled=3" in lines


@pytest.mark.pure
def test_one_dependent_in_flight_refuses_the_whole_call(root, observed):
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    left_as(root, "b", "BUILD", Worktree="/work-b", Branch="feature-b")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="B: its builder may still be running"):
        run(root, "A", "dropped", with_dependents=True)
    assert snapshot(root) == before


@pytest.mark.pure
def test_a_cancelled_tickets_work_is_kept_and_named(root, observed):
    worker = hand_built.worker_path(root)
    worker.mkdir(parents=True)
    returned(root, worker=worker)
    output = run(root, "A", "dropped")
    assert f"A: worker kept at {worker} on feature-a" in output.splitlines()
    written = fields(root)
    assert worker.is_dir() and (written["Worktree"], written["Branch"]) == (str(worker), "feature-a")


@pytest.mark.pure
def test_cancelling_twice_changes_nothing(root, observed, capsys):
    intent_column(root)
    run(root, "A", "first")
    first = fields(root)
    ticket_text, dag_text = ticket(root).read_text(), (root / hand_built.DAG).read_text()
    # A rerun after an interrupted call restores a missing mark, with the first time and reason.
    dag = root / hand_built.DAG
    dag.write_text(re.sub(r" \(cancelled [^)]*\)", "", dag_text))
    assert todo.main(["cancel", str(dag), "A", "--reason", "second"]) == 0
    assert "A: CANCELLED (unchanged)" in capsys.readouterr().out.splitlines()
    written = fields(root)
    assert (written["Cancelled-Reason"], written["Cancelled-At"]) == (
        "first", first["Cancelled-At"])
    assert ticket(root).read_text() == ticket_text and dag.read_text() == dag_text


@pytest.mark.pure
def test_a_gate_with_nothing_left_is_named(root, observed):
    intent_column(root)
    gate(root, ["A"])
    output = run(root, "A", "dropped")
    assert "WARNING: G: every dependency is cancelled; the gate can never pass" in output.splitlines()
    assert fields(root, "g")["Stage"] == "NEW" and fields(root)["Stage"] == "CANCELLED"


@pytest.mark.pure
@pytest.mark.parametrize("written", [[], ["a"], ["a", "b"], ["a", "b", "c"]],
                         ids=["none", "first", "first+second", "all"])
def test_an_interrupted_call_with_dependents_is_finished_by_the_same_command(root, observed, written):
    """cancel A --with-dependents writes a.md, b.md, c.md, then the DAG. Stopped after any ticket
    file (the fields on disk, no marks yet), the same command finishes: every dependent still live
    is cancelled and every missing mark is added."""
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    at = "2026-11-05T12:00:00+00:00"
    reasons = {"a": "not needed", "b": "depends on cancelled A", "c": "depends on cancelled A"}
    for name in written:
        left_as(root, name, "CANCELLED", Cancelled_At=at, Cancelled_Reason=reasons[name])
    lines = run(root, "A", "not needed", with_dependents=True).splitlines()
    dag = (root / hand_built.DAG).read_text()
    for name, ticket_id in (("a", "A"), ("b", "B"), ("c", "C")):
        written_fields = fields(root, name)
        assert written_fields["Stage"] == "CANCELLED" and written_fields["Cancelled-Reason"] == reasons[name]
        row = next(line for line in dag.splitlines() if line.startswith(f"| {ticket_id} |"))
        assert row.count("(cancelled ") == 1
    assert f"A: CANCELLED ({'unchanged' if 'a' in written else 'not needed'})" in lines
    assert "Growth: original=3 added=0 cancelled=3" in lines


@pytest.mark.pure
def test_an_interrupted_call_with_dependents_in_any_plan_order(root, observed):
    """An interrupted call wrote B though B's row precedes C, the ticket it waits on: on the rerun
    B is still a member (its Depends-On reaches A through C), so it prints unchanged and gets the
    mark the interrupt left out."""
    # red-first: exempt pins plan-order behavior the original membership had; guards the regression
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [C]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [A]")
    left_as(root, "b", "CANCELLED", Cancelled_At="2026-11-05T12:00:00+00:00",
            Cancelled_Reason="depends on cancelled A")
    lines = run(root, "A", "not needed", with_dependents=True).splitlines()
    assert "A: CANCELLED (not needed)" in lines
    assert "B: CANCELLED (unchanged)" in lines
    assert "C: CANCELLED (depends on cancelled A)" in lines
    dag = (root / hand_built.DAG).read_text()
    row = next(line for line in dag.splitlines() if line.startswith("| B |"))
    assert row.count("(cancelled ") == 1


@pytest.mark.pure
def test_a_matching_reason_without_the_dependency_takes_no_dependent(root, observed):
    """--reason is free text: C cancelled by hand with 'depends on cancelled A' but no Depends-On
    on A is not A's dependent, so B waiting on C is neither reached nor taken with A."""
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [C]")
    left_as(root, "c", "CANCELLED", Cancelled_At="2026-11-05T12:00:00+00:00",
            Cancelled_Reason="depends on cancelled A")
    lines = run(root, "A", "dropped", with_dependents=True).splitlines()
    assert "A: CANCELLED (dropped)" in lines
    written = fields(root, "b")
    assert written["Stage"] == "NEW" and "Cancelled-Reason" not in written


@pytest.mark.pure
def test_a_matching_reason_behind_a_gate_takes_no_dependent(root, observed):
    """B waits on gate G, G on A; B was cancelled by hand with 'depends on cancelled A'. A real call
    never passes a gate, so B is no member of A's and C waiting on B is not taken with A."""
    intent_column(root)
    add_row(root, "C")
    gate(root, ["A"])
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [G]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    left_as(root, "b", "CANCELLED", Cancelled_At="2026-11-05T12:00:00+00:00",
            Cancelled_Reason="depends on cancelled A")
    assert "A: CANCELLED (dropped)" in run(root, "A", "dropped", with_dependents=True).splitlines()
    written = fields(root, "c")
    assert written["Stage"] == "NEW" and "Cancelled-Reason" not in written


@pytest.mark.pure
def test_a_matching_reason_behind_another_cancel_takes_no_dependent(root, observed):
    """B waits on A but was cancelled for another reason, so it hands nothing on; C waiting on B
    and cancelled by hand with 'depends on cancelled A' is no member, and D waiting on C is not
    taken with A."""
    intent_column(root)
    add_row(root, "C")
    add_row(root, "D")
    ticket(root, "d").write_text(ticket(root, "c").read_text().replace("id: C", "id: D"))
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    edit(ticket(root, "d"), "Depends-On: []", "Depends-On: [C]")
    left_as(root, "b", "CANCELLED", Cancelled_At="2026-11-04T12:00:00+00:00", Cancelled_Reason="superseded")
    left_as(root, "c", "CANCELLED", Cancelled_At="2026-11-05T12:00:00+00:00",
            Cancelled_Reason="depends on cancelled A")
    assert "A: CANCELLED (dropped)" in run(root, "A", "dropped", with_dependents=True).splitlines()
    written = fields(root, "d")
    assert written["Stage"] == "NEW" and "Cancelled-Reason" not in written


@pytest.mark.pure
def test_a_matching_reason_without_the_dependency_stops_no_cancel(root, observed):
    """The same hand-cancelled C hands no wait on to A: cancelling A alone is not refused."""
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [C]")
    left_as(root, "c", "CANCELLED", Cancelled_At="2026-11-05T12:00:00+00:00",
            Cancelled_Reason="depends on cancelled A")
    assert "A: CANCELLED (dropped)" in run(root, "A", "dropped").splitlines()


@pytest.mark.pure
@pytest.mark.parametrize("state, refusal", [
    pytest.param("complete", "B: already complete", id="landed"),
    pytest.param("landing", "B: its landing has begun", id="landing"),
    pytest.param("landing-pending", "B: its landing has begun", id="landing-pending"),
])
def test_a_landed_or_landing_dependent_refuses_the_whole_call(root, observed, state, refusal):
    """The PRD's rule: one of them landed refuses the whole --with-dependents call."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    if state == "complete":
        left_as(root, "b", "COMPLETE", Landed="abc on feature",
                Completed_At="2026-11-05T12:00:00+00:00")
    elif state == "landing":
        left_as(root, "b", "BUILD", Worktree="/work-b", Branch="feature-b", Landed="abc on feature")
    else:
        left_as(root, "b", "BUILD", Worktree="/work-b", Branch="feature-b",
                Builder_Result="COMPLETE " + "b" * 40 + " (2026-11-05T12:00:00+00:00)",
                Review="VERIFIED (2026-11-05T12:00:00+00:00)")
        hand_built.worker_path(root).with_name("example-b-land").mkdir(parents=True)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=refusal):
        run(root, "A", "dropped", with_dependents=True)
    assert snapshot(root) == before


@pytest.mark.pure
def test_cancel_refuses_a_gate(root, observed):
    """A gate is never cancelled, by flag or by hand."""
    gate(root, ["A"])
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="G: a gate is never cancelled"):
        run(root, "G", "dropped")
    assert snapshot(root) == before


@pytest.mark.pure
def test_a_dag_with_crlf_line_ends_keeps_them(root, observed):
    intent_column(root)
    dag = root / hand_built.DAG
    dag.write_bytes(dag.read_bytes().replace(b"\n", b"\r\n"))
    run(root, "A", "dropped")
    raw = dag.read_bytes()
    assert b"(cancelled " in raw and b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")


@pytest.mark.pure
def test_the_ticket_files_are_written_before_the_dag(root, observed, monkeypatch):
    """The write order is the crash-resume contract: ticket files first, the DAG last."""
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    writes = []
    real_write = todo.atomic_write

    def recording(path, data, **kw):
        writes.append(Path(path).name)
        return real_write(path, data, **kw)

    monkeypatch.setattr(plan_io, "atomic_write", recording)
    run(root, "A", "dropped", with_dependents=True)
    dag_name = (root / hand_built.DAG).name
    assert writes.index(dag_name) == len(writes) - 1
    assert writes[:-1] == ["a.md", "b.md", "c.md"]


@pytest.mark.pure
def test_a_plan_that_moves_between_gathers_refuses(root, observed, monkeypatch):
    """A row edited between the two gathers makes the second plan different: refuse rather than
    write the first."""
    intent_column(root)
    dag_reads = 0
    real_read = todo.read

    def moved(path):
        nonlocal dag_reads
        text = real_read(path)
        if Path(path).name == (root / hand_built.DAG).name:
            dag_reads += 1
            if dag_reads == 2:
                return text.replace("build A", "build A, moved")
        return text

    monkeypatch.setattr(plan_io, "read", moved)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="facts changed before cancelling"):
        run(root, "A", "dropped")
    assert snapshot(root) == before


@pytest.mark.pure
def test_a_plan_changed_during_the_ticket_writes_keeps_its_change(root, observed, monkeypatch):
    """The DAG is written last, after the ticket files: an edit to it since the second gather read it
    refuses the DAG write, as a changed ticket refuses its own, and the edit stays on disk."""
    intent_column(root)
    dag = root / hand_built.DAG
    real_write = todo.atomic_write

    def edited_meanwhile(path, data, **kw):
        result = real_write(path, data, **kw)
        if Path(path).name == "a.md":
            edit(dag, "build B", "build B, edited meanwhile")
        return result

    monkeypatch.setattr(plan_io, "atomic_write", edited_meanwhile)
    with pytest.raises(todo.TodoError, match="task sequence changed before cancelling"):
        run(root, "A", "dropped")
    assert "build B, edited meanwhile" in dag.read_text() and "(cancelled" not in dag.read_text()


@pytest.mark.pure
def test_a_ticket_changed_before_its_write_refuses(root, observed, monkeypatch):
    """The pre-write check re-reads the file: a change since the gather refuses."""
    dag_reads = 0
    real_read = todo.read

    def stale(path):
        nonlocal dag_reads
        text = real_read(path)
        if Path(path).name == (root / hand_built.DAG).name:
            dag_reads += 1
            return text
        # the pre-write check of a.md comes after the two plan reads of the DAG
        return text + "changed\n" if Path(path).name == "a.md" and dag_reads >= 2 else text

    monkeypatch.setattr(plan_io, "read", stale)
    with pytest.raises(todo.TodoError, match="A: ticket changed before cancelling"):
        run(root, "A", "dropped")
    assert "Stage: CANCELLED" not in ticket(root).read_text()


@pytest.mark.pure
@pytest.mark.parametrize("stage", ["COMPLETE", "CANCELLED"])
def test_a_done_ticket_is_no_dependent_and_hands_nothing_on(root, observed, stage):
    """B names A but is done; C waits on B. A done ticket is no dependent, and a cancelled end of an
    edge releases what waited on it: C does not reach A through B."""
    intent_column(root)
    add_row(root, "C")
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "c"), "Depends-On: []", "Depends-On: [B]")
    if stage == "COMPLETE":
        left_as(root, "b", "COMPLETE", Landed="abc on feature",
                Completed_At="2026-11-05T12:00:00+00:00")
    else:
        left_as(root, "b", "CANCELLED", Cancelled_At="2026-11-05T12:00:00+00:00",
                Cancelled_Reason="dropped earlier")
    run(root, "A", "gone")
    assert fields(root)["Stage"] == "CANCELLED"
    assert fields(root, "b")["Stage"] == stage and fields(root, "c")["Stage"] == "NEW"


@pytest.mark.pure
def test_a_gate_is_never_named_a_dependent(root, observed):
    """A gate that waits on the target is not counted among the live dependents a refusal names."""
    gate(root, ["A"])
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    with pytest.raises(todo.TodoError, match=re.escape("A: live tickets depend on it: B;")):
        run(root, "A", "dropped")


@pytest.mark.pure
def test_a_gate_with_a_live_dependency_gets_no_warning(root, observed):
    """Only a gate whose every dependency is cancelled is named; one live dependency is enough."""
    intent_column(root)
    gate(root, ["A", "B"])
    output = run(root, "A", "dropped")
    assert "WARNING: G" not in output
    assert fields(root, "g")["Stage"] == "NEW" and fields(root)["Stage"] == "CANCELLED"


@pytest.mark.pure
def test_a_second_call_with_the_mark_in_place_adds_no_second_mark(root, observed):
    intent_column(root)
    run(root, "A", "first")
    dag_text = (root / hand_built.DAG).read_text()
    run(root, "A", "second")
    assert (root / hand_built.DAG).read_text() == dag_text


@pytest.mark.pure
def test_a_row_of_another_table_is_not_marked(root, observed):
    """Only the ticket table's rows are walked; a look-alike row in another table keeps its text."""
    intent_column(root)
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + "\n| Name | Path | Intent |\n|---|---|---|\n"
                   "| A | elsewhere.md | another row |\n")
    run(root, "A", "dropped")
    assert "| A | elsewhere.md | another row |" in dag.read_text()
    assert dag.read_text().count("(cancelled ") == 1


@pytest.mark.pure
def test_cancel_refuses_a_bad_reason_or_id(root, observed):
    before = snapshot(root)
    for reason in ("", "two\nlines", "holds a |"):
        with pytest.raises(todo.TodoError, match="--reason must be one line without"):
            run(root, "A", reason)
    with pytest.raises(todo.TodoError, match="ids not in this DAG: ZZ"):
        run(root, "ZZ", "fine")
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


@pytest.mark.slow
def test_cancel_through_main_on_a_real_repository(tmp_path, monkeypatch):
    """One real drive: ticket A dispatched and returned, its gate G waiting on it. cancel through
    main keeps the worker and the branch, and a following status shows the ticket cancelled and the
    gate no longer waiting."""
    root = tmp_path.resolve() / "world"
    home = tmp_path / "home"
    home.mkdir()
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    for key, item in {"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                      "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                      "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}.items():
        monkeypatch.setenv(key, item)
    monkeypatch.setattr(drive_ops, "lsof_output", lambda: "")
    monkeypatch.setattr(sync, "tracker", lambda project: lambda args: (False, "this world has no tracker"))
    build_repository(root)
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    intent_column(root)
    gate(root, ["A"])
    monkeypatch.chdir(root)
    dag = str(root / hand_built.DAG)
    said(["dispatch", dag, "A"])
    said(["record", dag, "RESULT: A BUILD halted"])
    lines = said(["cancel", dag, "A", "--reason", "not needed"]).splitlines()
    worker = hand_built.worker_path(root)
    assert "A: CANCELLED (not needed)" in lines
    assert f"A: worker kept at {worker} on feature-a" in lines
    assert any(line.startswith("WARNING: G:") for line in lines)
    assert worker.is_dir()
    # The branch lives on: `+ ` is git's mark for one checked out in a linked worktree.
    listed = setup_git(root / "repo", "branch", "--list", "feature-a").strip()
    assert listed.lstrip("+ ") == "feature-a"
    rows = {line.split("\t")[0]: line for line in said(["status", dag]).splitlines() if "\t" in line}
    assert "Stage=CANCELLED" in rows["A"] and "state=cancelled" in rows["A"]
    assert "state=gate-pending" in rows["G"]
