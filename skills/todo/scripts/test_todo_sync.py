"""What a settle writes beyond each ticket's own bead: the sync rules of sync.py, run by
settle_beads at the end of status.

Each test puts a drive where a change to the plan leaves it (hand_built.py), runs the settle
status runs, and asks what the tracker and the tickets then hold - never which arguments `bd`
got. The last test runs the five new steps of beads.py on the installed `bd` and on the tracker
in memory, and requires the two to agree, as test_beads.py does for the steps that were.
"""

import importlib
import json
import shutil
import subprocess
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


@pytest.mark.pure
def test_status_makes_the_bead_a_new_ticket_lacks(root, bd, capsys):
    dispatch(root)
    grow_dag(root, "C")
    todo.settle_beads(drive(root))
    bead = fields(root, "c")["Bead"]
    held = beads(bd)[bead]
    assert (held["spec_id"], held["title"], held["status"], held["issue_type"]) == (
        f"{TICKETS}c.md", "C: C", "open", "task")
    assert held["dependencies"] == [{"issue_id": bead, "depends_on_id": epic_of(bd), "type": "parent-child"}]
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_status_makes_the_first_beads_under_an_epic_no_ticket_names_yet(root, bd, capsys):
    """A dispatch whose epic was made but whose ticket create was refused leaves no ticket with a
    Bead: the settle still finds the plan's epic and makes each live ticket's bead under it."""
    epic = beads_steps.epic(bd, DAG, "example").bead
    todo.settle_beads(drive(root))
    for name in ("a", "b"):
        held = beads(bd)[fields(root, name)["Bead"]]
        assert (held["spec_id"], held["status"]) == (f"{TICKETS}{name}.md", "open")
        assert {"issue_id": held["id"], "depends_on_id": epic, "type": "parent-child"} in held["dependencies"]
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_changed_title_reaches_the_bead(root, bd, capsys):
    dispatch(root)
    edit(ticket(root), "title: A", "title: A redone")
    todo.settle_beads(drive(root))
    assert beads(bd)[fields(root)["Bead"]]["title"] == "A: A redone"
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_links_follow_depends_on_both_ways(root, bd, capsys):
    """B waits on A; then its Depends-On drops A and gains C, a ticket without a bead yet. A settle
    makes C's bead, waits B's on it and not on A's, and leaves an edge to a bead outside the plan."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    dispatch(root)
    a, b = (fields(root, name)["Bead"] for name in ("a", "b"))
    other = beads_steps.epic(bd, ".agent-local/plan/other/task-sequence.md", "other plan").bead
    outside = beads_steps.ticket(bd, other, "notes/t.md", "not of this plan").bead
    assert beads_steps.depend(bd, b, outside).happened
    grow_dag(root, "C")
    edit(ticket(root, "b"), "Depends-On: [A]", "Depends-On: [C]")
    todo.settle_beads(drive(root))
    waits = [d["depends_on_id"] for d in beads(bd)[b]["dependencies"] if d["type"] == "blocks"]
    assert sorted(waits) == sorted([fields(root, "c")["Bead"], outside])
    assert a not in waits and capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_removed_tickets_bead_is_closed_and_strangers_are_left(root, bd, capsys):
    dispatch(root)
    b = fields(root, "b")["Bead"]
    stray = beads_steps.ticket(bd, epic_of(bd), "notes/stray.md", "a stray note").bead
    edit(root / hand_built.DAG, "| B | - |\n", "")
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert (held[b]["status"], held[b]["close_reason"]) == ("closed", REMOVED)
    assert held[stray]["status"] == "open" and capsys.readouterr().err == ""


@pytest.mark.pure
def test_only_a_bead_the_plan_closed_is_opened_again(root, bd, capsys):
    dispatch(root)
    b = fields(root, "b")["Bead"]
    dag = root / hand_built.DAG
    edit(dag, "| B | - |\n", "")
    todo.settle_beads(drive(root))
    assert beads(bd)[b]["status"] == "closed"
    edit(dag, "| A | .agent-local/tickets/a.md |\n", "| A | .agent-local/tickets/a.md |\n| B | - |\n")
    todo.settle_beads(drive(root))
    assert beads(bd)[b]["status"] == "open"
    assert capsys.readouterr().err == ""
    # A bead another hand closed is left as it is, with one warning naming its ticket and the reason.
    assert beads_steps.close(bd, b, "done elsewhere").happened
    todo.settle_beads(drive(root))
    assert beads(bd)[b]["status"] == "closed" and beads(bd)[b]["close_reason"] == "done elsewhere"
    assert capsys.readouterr().err.splitlines() == [
        "todo: warning: B: bead step 'reopen' did not happen: another hand closed it: done elsewhere"]


@pytest.mark.pure
def test_a_spikes_bead_has_the_spike_type(root, bd, capsys):
    dispatch(root)
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: []\nType: spike")
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert held[fields(root, "b")["Bead"]]["issue_type"] == "spike"
    assert held[fields(root)["Bead"]]["issue_type"] == "task"
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_the_tracker_holds_the_added_marks_and_the_counts(root, bd, capsys):
    dispatch(root)
    grow_dag(root, "C", "D")
    source = ticket(root, "c").read_text()
    ticket(root, "c").write_text(source.replace("Stage: NEW", 'Stage: "CANCELLED"'))
    ticket(root, "d").write_text(source.replace("id: C", "id: D").replace("title: C", "title: D").replace(
        "Stage: NEW", 'Stage: NEW\nAdded-At: "2026-11-17T00:00:00Z"\nAdded-Reason: "new scope"'))
    todo.settle_beads(drive(root))
    held = beads(bd)
    marks = held[fields(root, "d")["Bead"]]["metadata"]
    assert (marks["todo_added_at"], marks["todo_added_reason"]) == ("2026-11-17T00:00:00Z", "new scope")
    counts = held[epic_of(bd)]["metadata"]
    assert (counts["todo_original"], counts["todo_added"], counts["todo_cancelled"]) == (3, 1, 1)
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_finished_plan_that_grows_is_open_again(root, bd, capsys):
    epic = land_all(root, bd, "A", "B")["id"]
    assert beads(bd)[epic]["status"] == "closed"
    grow_dag(root, "C")
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert held[epic]["status"] == "open"
    assert {d["depends_on_id"] for d in held[fields(root, "c")["Bead"]]["dependencies"]} == {epic}
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_second_status_changes_nothing(root, bd, capsys):
    # red-first: exempt idempotence pin - a settle at rest asks nothing of the tracker on the old
    # stub by construction; the pin is that the new settle reaches rest and stays there.
    land_all(root, bd, "A", "B")
    # The settle that writes what the beads still owed the plan; the snapshot is taken after it.
    todo.settle_beads(drive(root))
    before = bd.export()
    todo.settle_beads(drive(root))
    assert bd.export() == before and capsys.readouterr().err == ""
    todo.settle_beads(drive(root))
    assert bd.export() == before and capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_refused_step_warns_and_is_made_up(root, bd, monkeypatch, capsys):
    dispatch(root)
    dag = str(root / hand_built.DAG)
    monkeypatch.setattr(drive_ops, "gather", lambda path: drive(root))
    monkeypatch.setattr(todo, "observe_baseline", lambda facts: None)
    assert todo.main(["status", dag]) == 0
    baseline = capsys.readouterr().out
    edit(ticket(root), "title: A", "title: A redone")
    a = fields(root)["Bead"]

    def refusing(args):
        if args[:3] == ["update", a, "--title"]:
            return False, "Error: the tracker is full"
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: refusing)
    assert todo.main(["status", dag]) == 0
    out, err = capsys.readouterr()
    assert out == baseline
    assert err.splitlines() == [
        "todo: warning: A: bead step 'retitle' did not happen: Error: the tracker is full"]
    monkeypatch.setattr(sync, "tracker", lambda project: bd)
    assert todo.main(["status", dag]) == 0
    _, err = capsys.readouterr()
    assert beads(bd)[a]["title"] == "A: A redone" and err == ""


@pytest.mark.pure
def test_a_plan_with_no_epic_gets_no_bead(root, bd, monkeypatch, capsys):
    """Only a dispatch makes the epic: the settle looks for one, and writes nothing when there is none."""
    asked = []

    def watched(args):
        asked.append(args)
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: watched)
    todo.settle_beads(drive(root))
    assert asked and all(args[0] == "list" for args in asked) and bd.beads == {} and capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_plan_with_no_bead_and_no_tracker_settles_without_a_word(root, monkeypatch, capsys):
    """Where `bd` does not start, a plan no ticket names a bead of is still looked for, and gets no
    warning from status."""
    asked = []

    def absent(args):
        asked.append(args)
        return False, "bd did not start: no such file"

    monkeypatch.setattr(sync, "tracker", lambda project: absent)
    todo.settle_beads(drive(root))
    assert asked and capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_found_epic_whose_look_fails_gets_one_warning(root, bd, monkeypatch, capsys):
    """The epic is found by its spec but the look at it gets no answer: the settle writes nothing and
    says so once, as a look with no answer does when tickets name their beads."""
    epic = beads_steps.epic(bd, DAG, "example").bead
    before = bd.export()

    def refusing(args):
        if args[:3] == ["list", "--id", epic]:
            return False, "Error: the tracker is busy"
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: refusing)
    todo.settle_beads(drive(root))
    assert bd.export() == before
    assert capsys.readouterr().err.splitlines() == [
        f"todo: warning: {DAG}: bead step 'look' did not happen: Error: the tracker is busy"]


@pytest.mark.pure
def test_another_plans_epic_gets_none_of_this_settles_writes(root, bd, capsys):
    """Ticket files copied from a recut plan name that plan's beads, which sit under that plan's
    epic: there is one parent and it is not this plan's. The settle warns once and writes nothing -
    not the beads' titles, not the epic's counts, and not the other plan's removed row."""
    other = beads_steps.epic(bd, ".agent-local/plan/other/task-sequence.md", "Other plan").bead
    made = {name: beads_steps.ticket(bd, other, f"{TICKETS}{name}.md", f"Other {name}").bead
            for name in ("a", "b", "c")}
    for name in ("a", "b"):
        edit(ticket(root, name), "Stage: NEW", f"Stage: CANCELLED\nBead: {made[name]}")
    before = bd.export()
    todo.settle_beads(drive(root))
    err = capsys.readouterr().err
    assert bd.export() == before
    assert err.splitlines() == [
        "todo: warning: .agent-local/plan/example/task-sequence.md: bead step 'epic' "
        "did not happen: the beads' parent is not this plan's epic"]


@pytest.mark.pure
def test_a_step_on_another_plans_bead_does_not_happen(root, bd, capsys):
    """A ticket file copied from a recut plan names that plan's bead. A dispatch's claim, a record's
    note and a land's close all go through `bead_steps`, which writes only under this plan's epic."""
    other = beads_steps.epic(bd, ".agent-local/plan/other/task-sequence.md", "Other plan").bead
    foreign = beads_steps.ticket(bd, other, f"{TICKETS}a.md", "Other a").bead
    edit(ticket(root, "a"), "Stage: NEW", f"Stage: NEW\nBead: {foreign}")
    facts = drive(root)
    named = next(one for one in facts.tickets if one.fields.get("Bead") == foreign)
    before = bd.export()
    for step in (("claim",), ("note", "FAILED: no"), ("close", "landed abc on feature")):
        assert not todo.bead_steps(facts, named, foreign, step)
    assert bd.export() == before
    assert capsys.readouterr().err.count("the bead is not under this plan's epic") == 3


@pytest.mark.pure
def test_beads_under_two_parents_stop_the_sync(root, bd, capsys):
    """One bead under this plan's epic and one under another's: there is no one epic to work from,
    so the settle warns once and writes nothing."""
    mine = beads_steps.epic(bd, DAG, "example").bead
    other = beads_steps.epic(bd, ".agent-local/plan/other/task-sequence.md", "other plan").bead
    a = beads_steps.ticket(bd, mine, f"{TICKETS}a.md", "A: A").bead
    b = beads_steps.ticket(bd, other, f"{TICKETS}b.md", "B: B").bead
    for name, bead in (("a", a), ("b", b)):
        edit(ticket(root, name), "Stage: NEW", f"Stage: NEW\nBead: {bead}")
    before = bd.export()
    todo.settle_beads(drive(root))
    err = capsys.readouterr().err
    assert bd.export() == before
    assert err.splitlines() == [
        "todo: warning: .agent-local/plan/example/task-sequence.md: bead step 'children' "
        "did not happen: the plan's beads name more than one parent"]


@pytest.mark.pure
def test_a_bead_made_for_a_gate_ticket_is_left_open(root, bd, capsys):
    # red-first: exempt preservation pin - a hand-made bead for a gate had nothing reach it before
    # this ticket either; the pin is the new close rule does not take it for a removed ticket's.
    """A bead someone made under the epic for the gate's ticket file, named by the gate's Bead
    field, is not a removed ticket's bead: the gate is a ticket of the plan, and it is left open."""
    dispatch(root)
    grow_dag(root, "G")
    source = ticket(root, "c").read_text()
    ticket(root, "g").write_text(source.replace("id: C", "id: G").replace("title: C", "title: G")
                                 .replace("Stage: NEW", 'Stage: NEW\nType: integration-gate'))
    gate_bead = beads_steps.ticket(bd, epic_of(bd), f"{TICKETS}g.md", "G: a hand-made bead").bead
    edit(ticket(root, "g"), "Stage: NEW", f"Stage: NEW\nBead: {gate_bead}")
    todo.settle_beads(drive(root))
    held = beads(bd)[gate_bead]
    assert (held["status"], held["title"]) == ("open", "G: a hand-made bead")
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_gate_gets_no_bead(root, bd, capsys):
    # red-first: exempt preservation pin - a gate had no bead before this ticket, so the stub
    # satisfies the pin by doing nothing; the new settle must keep making none.
    """A gate is a ticket of the plan but not of the board: a settle over a plan that has one makes
    it no bead."""
    dispatch(root)
    grow_dag(root, "G")
    source = ticket(root, "c").read_text()
    ticket(root, "g").write_text(source.replace("id: C", "id: G").replace("title: C", "title: G")
                                 .replace("Stage: NEW", 'Stage: NEW\nType: integration-gate'))
    todo.settle_beads(drive(root))
    assert "Bead" not in fields(root, "g")
    assert not [b for b in beads(bd).values() if b["spec_id"] == f"{TICKETS}g.md"]
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_complete_or_cancelled_ticket_gets_no_bead(root, bd, capsys):
    # red-first: exempt preservation pin - a finished ticket had no bead made for it before; the
    # pin is that the new settle keeps it so.
    """Tickets that are complete or cancelled and name no bead are out of the drive: a settle makes
    none for either."""
    dispatch(root)
    grow_dag(root, "C", "D")
    source = ticket(root, "c").read_text()
    ticket(root, "c").write_text(source.replace("Stage: NEW", 'Stage: "COMPLETE"'))
    ticket(root, "d").write_text(source.replace("id: C", "id: D").replace("title: C", "title: D")
                                 .replace("Stage: NEW", 'Stage: "CANCELLED"'))
    todo.settle_beads(drive(root))
    assert "Bead" not in fields(root, "c") and "Bead" not in fields(root, "d")
    specs = {b["spec_id"] for b in beads(bd).values()}
    assert f"{TICKETS}c.md" not in specs and f"{TICKETS}d.md" not in specs
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_closed_bead_is_not_closed_again(root, bd, monkeypatch, capsys):
    # red-first: exempt preservation pin - the stub closed nothing, so a bead another hand closed
    # kept its reason; the pin is the new close rule leaves a closed bead closed as it is.
    """A removed row whose bead another hand already closed keeps that hand's reason: the settle
    closes a closed bead not even once more."""
    dispatch(root)
    b = fields(root, "b")["Bead"]
    edit(ticket(root), 'Stage: "BUILD"', 'Stage: "NEW"')
    assert beads_steps.close(bd, b, "done elsewhere").happened
    edit(root / hand_built.DAG, "| B | - |\n", "")
    todo.settle_beads(drive(root))  # this one reaches rest; the watch is on the one after
    assert capsys.readouterr().err == ""
    calls = []

    def watched(args):
        calls.append(args)
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: watched)
    todo.settle_beads(drive(root))
    assert all(call[:1] == ["list"] for call in calls)
    held = beads(bd)[b]
    assert (held["status"], held["close_reason"]) == ("closed", "done elsewhere")
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_refused_close_warns_and_is_made_up(root, bd, monkeypatch, capsys):
    """The removal close counts for no ticket, so its one warning names the file the bead tracked;
    a tracker that refuses it owes it again, and the next settle that reaches it closes the bead."""
    dispatch(root)
    b = fields(root, "b")["Bead"]
    edit(root / hand_built.DAG, "| B | - |\n", "")

    def refusing(args):
        if args[:1] == ["close"]:
            return False, "Error: the tracker is full"
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: refusing)
    todo.settle_beads(drive(root))
    err = capsys.readouterr().err
    assert beads(bd)[b]["status"] == "open"
    assert err.splitlines() == [
        "todo: warning: .agent-local/tickets/b.md: bead step 'close' did not happen: "
        "Error: the tracker is full"]
    monkeypatch.setattr(sync, "tracker", lambda project: bd)
    todo.settle_beads(drive(root))
    held = beads(bd)[b]
    assert (held["status"], held["close_reason"]) == ("closed", REMOVED)
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_cancelled_tickets_links_are_left(root, bd, capsys):
    # red-first: exempt preservation pin - the stub wired nothing, so a cancelled ticket's bead
    # kept its edges; the pin is that the new link rule does not run for one.
    """A cancelled ticket is out of the drive: even with a Depends-On naming a live ticket, its
    bead's edges are left as they are - none is wired and none is dropped."""
    dispatch(root)
    b = fields(root, "b")["Bead"]
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root, "b"), "Stage: NEW", 'Stage: "CANCELLED"')
    todo.settle_beads(drive(root))
    held = beads(bd)[b]
    assert held["status"] == "closed"
    assert not [d for d in held["dependencies"] if d["type"] == "blocks"]
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_no_link_is_wired_to_a_cancelled_dependency(root, bd, capsys):
    # red-first: exempt preservation pin - the stub wired nothing, so no link appeared; the pin is
    # that the new link rule does not wire to a cancelled ticket's bead either.
    """A live ticket whose Depends-On names a cancelled one has no link to wire: the pair is out of
    the drive, as it was at dispatch."""
    dispatch(root)
    b = fields(root, "b")["Bead"]
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    edit(ticket(root), 'Stage: "BUILD"', 'Stage: "CANCELLED"')
    todo.settle_beads(drive(root))
    held = beads(bd)[b]
    assert held["status"] == "open"
    assert not [d for d in held["dependencies"] if d["type"] == "blocks"]
    assert capsys.readouterr().err == ""


@pytest.mark.pure
def test_marks_are_written_only_where_they_differ(root, bd, monkeypatch, capsys):
    """The settle after the one that writes an added ticket's marks finds them already there and
    asks nothing of the tracker but reads."""
    dispatch(root)
    grow_dag(root, "D")
    source = ticket(root, "c").read_text()
    ticket(root, "d").write_text(source.replace("id: C", "id: D").replace("title: C", "title: D").replace(
        "Stage: NEW", 'Stage: NEW\nAdded-At: "2026-11-17T00:00:00Z"\nAdded-Reason: "new scope"'))
    edit(ticket(root), 'Stage: "BUILD"', 'Stage: "COMPLETE"\nLanded: "abc on feature"')
    todo.settle_beads(drive(root))
    assert fields(root, "d")["Bead"] and capsys.readouterr().err == ""
    calls = []

    def watched(args):
        calls.append(args)
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: watched)
    todo.settle_beads(drive(root))
    assert all(call[:1] == ["list"] for call in calls) and capsys.readouterr().err == ""


@pytest.mark.pure
def test_a_refused_children_read_warns_and_writes_nothing(root, bd, monkeypatch, capsys):
    """Every ticket rule hangs off the one read of the epic's children: when the tracker refuses
    it, the settle warns once for the plan and makes no write at all."""
    epic = beads_steps.epic(bd, DAG, "example").bead
    for name in ("a", "b"):
        bead = beads_steps.ticket(bd, epic, f"{TICKETS}{name}.md", f"{name.upper()}: {name.upper()}").bead
        edit(ticket(root, name), "Stage: NEW", f"Stage: NEW\nBead: {bead}")

    def refusing(args):
        if args[:2] == ["list", "--parent"]:
            return False, "Error: the tracker is full"
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: refusing)
    before = bd.export()
    todo.settle_beads(drive(root))
    err = capsys.readouterr().err
    assert bd.export() == before
    assert err.splitlines() == [
        "todo: warning: .agent-local/plan/example/task-sequence.md: bead step 'children' "
        "did not happen: Error: the tracker is full"]


@pytest.mark.pure
def test_a_ticket_in_flight_with_no_bead_gets_one_and_its_touch(root, bd, capsys):
    """A ticket left in flight with no Bead - a dispatch ended before its bead steps, say - is put
    on the board by the settles that follow: the first makes its bead under the epic and writes the
    field, the next claims the bead and touches it like any other in flight."""
    dispatch(root)
    grow_dag(root, "C")
    edit(ticket(root, "c"), "Stage: NEW", 'Stage: "BUILD"')
    todo.settle_beads(drive(root))
    bead = fields(root, "c")["Bead"]
    held = beads(bd)[bead]
    assert (held["spec_id"], held["status"], held["issue_type"]) == (f"{TICKETS}c.md", "open", "task")
    assert held["dependencies"] == [{"issue_id": bead, "depends_on_id": epic_of(bd), "type": "parent-child"}]
    assert not held.get("metadata", {}).get("todo_touched")
    facts = drive(root)
    facts.now = hand_built.NOW
    todo.settle_beads(facts)
    held = beads(bd)[bead]
    assert (held["status"], held["assignee"]) == ("in_progress", "tester")
    assert held["metadata"]["todo_touched"] == hand_built.NOW
    assert capsys.readouterr().err == ""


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


@pytest.mark.e2e
@pytest.mark.skipif(not shutil.which("bd"), reason="missing: bd")
def test_the_installed_bd_takes_the_new_calls_as_the_fake_does(tmp_path, bd):
    def real(*args):
        return subprocess.run(args, cwd=tmp_path, capture_output=True, text=True, timeout=120)

    assert real("git", "init", "-q", ".").returncode == 0
    assert real("bd", "init", "--skip-agents", "--skip-hooks", "--prefix", "t").returncode == 0

    assert sync_steps(beads_steps.runner(tmp_path)) == HAPPENED
    assert sync_steps(bd) == HAPPENED
    assert sync_shown(real("bd", "export").stdout) == sync_shown(bd.export())
