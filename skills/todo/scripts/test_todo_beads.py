"""What a drive leaves in the beads tracker, on records built by hand and the tracker in fake_beads.py:
no Git, no process.

Each test puts a ticket where a verb leaves it (hand_built.py), runs the bead steps todo.main runs once
that verb succeeded, and asks what the tracker and the ticket then hold. test_todo_git.py proves the
wiring through main on a real repository.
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
    monkeypatch.setattr(sync, "linked_head", lambda *_: "")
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


def test_a_second_dispatch_wires_again_and_claims_only_its_own_ticket(root, bd, capsys):
    """A complete, B dispatched next: dep add is asked again - bd answers an edge that exists the
    same way - and only B's bead gets the claim step."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    dispatch(root, "A")
    before = dict(beads(bd)[fields(root)["Bead"]])
    edit(ticket(root), 'Stage: "BUILD"', 'Stage: "COMPLETE"')
    dispatch(root, "B")
    b = beads(bd)[fields(root, "b")["Bead"]]
    assert (b["status"], b["assignee"]) == ("in_progress", "tester")
    assert sum(d["type"] == "blocks" for d in b["dependencies"]) == 1
    assert beads(bd)[before["id"]] == before and capsys.readouterr().err == ""


def test_a_bead_whose_create_was_refused_is_made_at_the_next_dispatch(root, bd, monkeypatch, capsys):
    """B's create refuses once: dispatch of A warns of the bead and of the edge it could not wire,
    and ends as it would have; with the refusal lifted, B's dispatch makes both."""
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")

    def refusing(args):
        if args[:1] == ["create"] and args[-2].endswith("b.md"):
            return False, "Error: the tracker is full"
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: refusing)
    dispatch(root, "A")
    assert "Bead" not in fields(root, "b")
    assert fields(root)["Stage"] == "BUILD" and beads(bd)[fields(root)["Bead"]]["assignee"]
    assert capsys.readouterr().err.splitlines() == [
        "todo: warning: B: bead step 'create' did not happen: Error: the tracker is full",
        "todo: warning: B: bead step 'depend' did not happen: B records no Bead; retried at the next dispatch"]

    monkeypatch.setattr(sync, "tracker", lambda project: bd)
    edit(ticket(root), 'Stage: "BUILD"', 'Stage: "COMPLETE"')
    dispatch(root, "B")
    a, b = (beads(bd)[fields(root, name)["Bead"]] for name in ("a", "b"))
    assert {"issue_id": b["id"], "depends_on_id": a["id"], "type": "blocks"} in b["dependencies"]
    assert b["assignee"] and capsys.readouterr().err == ""


def test_the_tickets_of_a_plan_share_one_epic(root, bd):
    dispatch(root, "A")
    dispatch(root, "B")
    kinds = [(item["issue_type"], item["spec_id"]) for item in beads(bd).values()]
    assert sorted(kinds) == [("epic", DAG), ("task", ".agent-local/tickets/a.md"), ("task", ".agent-local/tickets/b.md")]
    (epic,) = [item["id"] for item in beads(bd).values() if item["issue_type"] == "epic"]
    for name in ("a", "b"):
        assert beads(bd)[fields(root, name)["Bead"]]["dependencies"][0]["depends_on_id"] == epic


def test_a_ticket_dispatched_again_keeps_its_bead(root, bd, capsys):
    dispatch(root)
    bead = fields(root)["Bead"]
    record(root, "STAGE A: FAILED the builder halted")
    assert "assignee" not in beads(bd)[bead]
    count = len(beads(bd))
    # Dispatch refuses a FAILED ticket: putting it back to NEW is the user's decision, made by hand.
    edit(ticket(root), 'Stage: "FAILED"', 'Stage: "NEW"')
    dispatch(root)
    assert fields(root)["Bead"] == bead and fields(root)["Dispatches"] == "2"
    assert len(beads(bd)) == count and beads(bd)[bead]["status"] == "in_progress" and beads(bd)[bead]["assignee"]
    assert capsys.readouterr().err == ""


def test_a_failed_or_blocked_ticket_leaves_a_note_and_releases_its_bead(root, bd, capsys):
    dispatch(root, "A")
    dispatch(root, "B")
    record(root, "STAGE A: FAILED the builder halted")
    record(root, "STAGE B: BLOCKED needs a decision UNBLOCK-CHECK test -f decided")
    failed, blocked = (beads(bd)[fields(root, name)["Bead"]] for name in ("a", "b"))
    assert failed["notes"] == "FAILED: the builder halted"
    assert blocked["notes"] == "BLOCKED: needs a decision UNBLOCK-CHECK test -f decided"
    assert [(item["status"], "assignee" in item) for item in (failed, blocked)] == [("open", False)] * 2
    # The same line again changes no ticket, and so leaves no second note.
    record(root, "STAGE A: FAILED the builder halted")
    assert beads(bd)[fields(root)["Bead"]]["notes"] == "FAILED: the builder halted"
    assert capsys.readouterr().err == ""


def test_bead_is_an_orchestrator_field_outside_the_ticket_hash(root, bd):
    facts = drive(root)
    before = todo.ticket_hash(facts.tickets[0])
    dispatch(root)
    after = drive(root).tickets[0]
    assert after.fields["Bead"] and after.fields["Ticket-Hash"] == before == todo.ticket_hash(after)
    # The helper's writer takes the field, and nothing else of a ticket changes with it.
    text = todo.updated_text(after, {"Bead": "t-9"})
    assert todo.parse_ticket(text) == {**after.fields, "Bead": "t-9"}
    assert "Bead" in todo.OWNED_KEYS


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


def test_status_warns_of_a_dispatched_ticket_with_no_bead(root, bd):
    four_tickets(root, bd)
    lines = todo.status(drive(root)).splitlines()
    warnings = [line for line in lines if line.startswith("WARNING:")]
    assert warnings == ["WARNING: BARE: dispatched with no Bead, so it is not on the board; "
                        "a dispatch gives it one (dispatch --gone once its builder is gone)"]
    assert lines.index(warnings[0]) == 5
    # Every other line is what status prints when BARE has a bead too.
    edit(ticket(root, "bare"), "Stage: BUILD", "Stage: BUILD\nBead: t-1.9")
    assert todo.status(drive(root)).splitlines() == [line for line in lines if line not in warnings]


def test_status_touches_the_bead_of_each_ticket_in_flight(root, bd, capsys):
    # red-first: exempt preservation re-pin - same assertions as before, taken after the settle
    # the ticket adds, which passes on the old stub by design.
    made = four_tickets(root, bd)
    # A settle gives a bead to every live ticket that names none: BARE is taken out of the plan's rows
    # so the fixture keeps a drive of beads that agree. The first settle also gives N its bead.
    edit(root / hand_built.DAG, "| BARE | .agent-local/tickets/bare.md |\n", "")
    todo.settle_beads(drive(root))
    before = beads(bd)
    bd.pass_time(hours=30)
    facts = drive(root)
    facts.now = bd.now.isoformat()
    todo.settle_beads(facts)
    after = beads(bd)
    assert {name for name in before if after[name] != before[name]} == {made["HELD"]}
    held = after[made["HELD"]]
    assert held["updated_at"] == bd.now.isoformat() and (held["status"], held["assignee"]) == ("in_progress", "tester")
    assert capsys.readouterr().err == ""


def left_as(root, name, stage, **more):
    """A ticket as a verb's write leaves it at `stage`, with none of that verb's bead steps run: what a
    tracker that refused them, or a verb ended before them, leaves behind."""
    text = ticket(root, name).read_text()
    start = text.index("Stage: ")
    fields = "".join(f"\n{key.replace('_', '-')}: {json.dumps(item)}" for key, item in more.items())
    ticket(root, name).write_text(text[:start] + f'Stage: "{stage}"{fields}' + text[text.index("\n", start):])


def test_status_closes_the_bead_of_a_landed_ticket_whose_close_did_not_happen(root, bd, capsys):
    dispatch(root, "A")
    dispatch(root, "B")
    a, b = (fields(root, name)["Bead"] for name in ("a", "b"))
    (epic,) = [item["id"] for item in beads(bd).values() if item["issue_type"] == "epic"]
    left_as(root, "a", "COMPLETE", Landed="abc on feature")
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert (held[a]["status"], held[a]["close_reason"]) == ("closed", "landed abc on feature")
    # B is still in flight and held: its bead and the plan's epic are as they were.
    assert (held[b]["status"], held[epic]["status"]) == ("in_progress", "open")
    # The last ticket lands the same way: its bead closes, and then the plan's epic does.
    left_as(root, "b", "COMPLETE", Landed="def on feature")
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert (held[b]["status"], held[b]["close_reason"]) == ("closed", "landed def on feature")
    assert (held[epic]["status"], held[epic]["close_reason"]) == ("closed", "every ticket landed")
    assert capsys.readouterr().err == ""


def test_status_closes_a_finished_plans_epic_unless_it_waits_for_its_pull_request(root, bd, capsys, monkeypatch):
    epic = land_all(root, bd, "A", "B")["id"]
    # Open again with nothing to wait for (its close taken back by hand): status closes it.
    assert beads_steps.reopen(bd, epic).happened
    todo.settle_beads(drive(root))
    assert (beads(bd)[epic]["status"], beads(bd)[epic]["close_reason"]) == ("closed", "every ticket landed")
    # Opened again for its pull request: the merge is what closes it, so status leaves it open.
    todo.link(root / hand_built.DAG, "7")
    before = beads(bd)
    monkeypatch.setattr(sync, "pull_merged", lambda *_: False)
    todo.settle_beads(drive(root))
    assert beads(bd) == before and before[epic]["status"] == "open" and capsys.readouterr().err == ""
    monkeypatch.setattr(sync, "pull_merged", lambda *_: None)
    todo.settle_beads(drive(root))
    assert beads(bd) == before and "could not verify PR #7" in capsys.readouterr().err
    monkeypatch.setattr(sync, "pull_merged", lambda *_: True)
    todo.settle_beads(drive(root))
    assert (beads(bd)[epic]["status"], beads(bd)[epic]["close_reason"]) == ("closed", "PR #7 merged")


def test_land_keeps_a_linked_epic_open_until_its_pull_merges(root, bd, monkeypatch):
    epic = land_all(root, bd, "A")["id"]
    todo.link(root / hand_built.DAG, "7")
    left_as(root, "b", "COMPLETE", Landed="def on feature")
    monkeypatch.setattr(sync, "pull_merged", lambda *_: False, raising=False)
    todo.landed_bead(drive(root), "B")
    assert beads(bd)[fields(root, "b")["Bead"]]["status"] == "closed"
    assert beads(bd)[epic]["status"] == "open"
    monkeypatch.setattr(sync, "pull_merged", lambda *_: True)
    todo.landed_bead(drive(root), "B")
    assert beads(bd)[epic]["close_reason"] == "PR #7 merged"


def test_status_repairs_an_epic_closed_just_as_its_pull_was_linked(root, bd, monkeypatch):
    epic = land_all(root, bd, "A", "B")
    assert epic["status"] == "closed" and epic["close_reason"] == "every ticket landed"
    assert beads_steps.link(bd, epic["id"], 7).happened
    monkeypatch.setattr(sync, "pull_merged", lambda *_: False)

    todo.settle_beads(drive(root))

    assert beads(bd)[epic["id"]]["status"] == "open"


def test_the_linked_head_is_for_work_that_had_landed_when_it_was_linked(root, bd, monkeypatch):
    land_all(root, bd, "A", "B")
    head = "b" * 40
    digest = sync.landing_digest(drive(root).tickets)
    monkeypatch.setattr(sync, "linked_head", lambda *_: f"{head}:{digest}")
    todo.link(root / hand_built.DAG, "7")
    checkpoints = []

    def open_pull(facts, number, checkpoint):
        checkpoints.append(checkpoint)
        return False

    monkeypatch.setattr(sync, "pull_merged", open_pull)
    todo.settle_beads(drive(root))
    edit(ticket(root, "b"), "abc on feature", "def on feature")
    todo.settle_beads(drive(root))

    assert checkpoints == [head, ""]


def test_status_renews_the_held_lease_and_keeps_the_board_timestamp(root, bd, monkeypatch):
    dispatch(root)
    bead = fields(root)["Bead"]
    asked = []

    def watched(args):
        asked.append(args)
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda _: watched)
    facts = drive(root)
    facts.now = hand_built.NOW
    todo.settle_beads(facts)
    assert [call for call in asked if call[0] == "heartbeat"] == [["heartbeat", bead]]
    assert beads(bd)[bead]["metadata"]["todo_touched"] == hand_built.NOW


def test_status_leaves_another_actors_lease_and_run_record_alone(root, bd, monkeypatch, capsys):
    dispatch(root)
    bead = fields(root)["Bead"]
    bd.beads[bead]["assignee"] = "other-worker"
    before = beads(bd)[bead]
    monkeypatch.setattr(sync, "session_env", lambda: ("codex", "new-session"))

    todo.settle_beads(drive(root))

    assert beads(bd)[bead] == before
    assert "already claimed by other-worker" in capsys.readouterr().err


A_SHA = "a" * 40
B_SHA = "b" * 40


@pytest.mark.parametrize(("state", "branch", "head", "tip", "closed"), [
    ("OPEN", "feature", A_SHA, A_SHA, False),
    ("CLOSED", "feature", A_SHA, A_SHA, False),
    ("MERGED", "other", A_SHA, A_SHA, False),
    ("MERGED", "feature", B_SHA, A_SHA, False),
    ("MERGED", "feature", A_SHA, A_SHA, True),
    ("MERGED", "feature", A_SHA, "", True),
    ("MERGED", "feature", B_SHA, "", False),
])
def test_the_merge_check_uses_origin_and_checks_the_feature_head(root, monkeypatch, state, branch, head, tip, closed):
    left_as(root, "a", "COMPLETE", Landed=f"{A_SHA} on feature")
    facts = drive(root)

    def git(cwd, *args, **kwargs):
        assert cwd == facts.primary
        if args == ("remote", "get-url", "origin"):
            return "git@github-second:owner/project.git\n"
        if args == ("merge-base", A_SHA, B_SHA):
            return ""
        assert args == ("rev-parse", "--verify", "refs/heads/feature")
        return tip

    def gh(argv, **kwargs):
        assert kwargs["cwd"] == facts.primary and kwargs["timeout"] == 5
        if argv == ["ssh", "-G", "github-second"]:
            return subprocess.CompletedProcess(argv, 0, "host github-second\nhostname github.com\n")
        assert argv == ["gh", "pr", "view", "7", "--repo", "github.com/owner/project", "--json",
                        "state,headRefName,headRefOid"]
        return subprocess.CompletedProcess(argv, 0, json.dumps({"state": state, "headRefName": branch, "headRefOid": head}))

    monkeypatch.setattr(sync.drive_ops, "run", git)
    monkeypatch.setattr(subprocess, "run", gh)
    assert sync.pull_merged(facts, "7") is closed
    if state == "MERGED" and branch == "feature" and not tip:
        assert sync.pull_merged(facts, "7", head)


def test_status_takes_the_claim_again_on_a_ticket_in_flight_that_no_one_holds(root, bd, capsys):
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [A]")
    dispatch(root, "A")
    a, b = (fields(root, name)["Bead"] for name in ("a", "b"))
    assert beads_steps.release(bd, a).happened  # the claim dispatch made is gone from the tracker
    todo.settle_beads(drive(root))
    held = beads(bd)
    assert (held[a]["status"], held[a]["assignee"]) == ("in_progress", "tester")
    # B was never dispatched: its bead waits, open and unheld.
    assert (held[b]["status"], held[b].get("assignee")) == ("open", None)
    assert capsys.readouterr().err == ""


def test_status_lets_go_of_a_failed_or_blocked_tickets_bead_and_says_why_on_it(root, bd, capsys):
    dispatch(root, "A")
    dispatch(root, "B")
    a, b = (fields(root, name)["Bead"] for name in ("a", "b"))
    left_as(root, "a", "FAILED")
    left_as(root, "b", "BLOCKED", Blocked_By="needs a decision", Unblock_Check="test -f decided")
    todo.settle_beads(drive(root))
    failed, blocked = beads(bd)[a], beads(bd)[b]
    assert [(item["status"], "assignee" in item) for item in (failed, blocked)] == [("open", False)] * 2
    # The marker the board reads: the outcome first. A blocked ticket keeps its reason; why one failed
    # was only ever in the note bd did not take.
    assert failed["notes"].startswith("FAILED: ") and "\n" not in failed["notes"]
    assert blocked["notes"] == "BLOCKED: needs a decision UNBLOCK-CHECK test -f decided"
    # A new claim on the failed task is someone's retry: the marker is its last word already, so the
    # next status leaves the claim and writes no second note.
    assert beads_steps.claim(bd, a).happened
    before = beads(bd)
    todo.settle_beads(drive(root))
    assert beads(bd) == before and capsys.readouterr().err == ""


def test_status_changes_no_bead_that_agrees_with_its_ticket(root, bd, monkeypatch, capsys):
    # red-first: exempt preservation re-pin - the settle-first snapshot holds on the old stub too;
    # what it pins is that the new settle does no write once the tracker agrees.
    land_all(root, bd, "B")
    record(root, "STAGE A: FAILED the builder halted")
    # The first settle writes what the beads still owed the plan; the snapshot is taken after it.
    todo.settle_beads(drive(root))
    assert capsys.readouterr().err == ""
    before = beads(bd)
    asked: list[list[str]] = []

    def watched(args):
        asked.append(args)
        return bd(args)

    monkeypatch.setattr(sync, "tracker", lambda project: watched)
    todo.settle_beads(drive(root))
    # A settle on a tracker that agrees asks only to read: A is let go with its note, B is closed.
    assert beads(bd) == before and asked and all(call[:1] == ["list"] for call in asked)
    assert capsys.readouterr().err == ""


def test_status_says_nothing_of_a_finished_plan_whose_beads_a_prune_took(root, bd, capsys):
    # `bd prune --older-than 90d` deletes old closed beads: a finished plan's tickets and its epic with them.
    epic = land_all(root, bd, "A", "B")["id"]
    # While the tracker still holds them, a close taken back is made again.
    a = fields(root)["Bead"]
    assert beads_steps.reopen(bd, a).happened and beads_steps.reopen(bd, epic).happened
    todo.settle_beads(drive(root))
    assert (beads(bd)[a]["status"], beads(bd)[epic]["status"]) == ("closed", "closed")
    bd.beads.clear()
    todo.settle_beads(drive(root))
    assert bd.beads == {} and capsys.readouterr().err == ""


def test_a_tracker_that_gives_no_answer_gets_one_warning_and_no_step(root, bd, monkeypatch, capsys):
    dispatch(root, "A")
    left_as(root, "a", "COMPLETE", Landed="abc on feature")
    asked: list[list[str]] = []

    def silent(args):
        asked.append(args)
        return False, "bd gave no answer in 15 s"

    monkeypatch.setattr(sync, "tracker", lambda project: silent)
    todo.settle_beads(drive(root))
    assert len(asked) == 1
    assert capsys.readouterr().err.splitlines() == [
        f"todo: warning: {DAG}: bead step 'look' did not happen: bd gave no answer in 15 s"]


def land_all(root, bd, *done):
    """Tickets A and B dispatched, then each of `done` left as land leaves it, with land's bead steps run."""
    dispatch(root, "A")
    dispatch(root, "B")
    for name in done:
        edit(ticket(root, name.lower()), 'Stage: "BUILD"', 'Stage: "COMPLETE"\nLanded: "abc on feature"')
        todo.landed_bead(drive(root), name)
    (epic,) = [item for item in beads(bd).values() if item["issue_type"] == "epic"]
    return epic


def test_the_epic_closes_when_the_plans_last_ticket_lands(root, bd, capsys):
    # A gate is no implementation ticket: one still NEW does not keep the epic open.
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + "| 0G | .agent-local/tickets/0g.md |\n")
    ticket(root, "0g").write_text(ticket(root, "c").read_text().replace("id: C", "id: 0G"))
    assert land_all(root, bd, "A")["status"] == "open"
    edit(ticket(root, "b"), 'Stage: "BUILD"', 'Stage: "COMPLETE"')
    todo.landed_bead(drive(root), "B")
    (epic,) = [item for item in beads(bd).values() if item["issue_type"] == "epic"]
    assert (epic["status"], epic["close_reason"]) == ("closed", "every ticket landed")
    assert capsys.readouterr().err == ""


def test_a_ticket_whose_bead_did_not_close_leaves_the_epic_open_with_one_warning(root, bd, capsys):
    dispatch(root, "A")
    dispatch(root, "B")
    for name in ("a", "b"):
        edit(ticket(root, name), 'Stage: "BUILD"', 'Stage: "COMPLETE"')
    edit(ticket(root, "b"), f'Bead: "{fields(root, "b")["Bead"]}"', 'Bead: "t-9"')
    todo.landed_bead(drive(root), "B")
    (epic,) = [item for item in beads(bd).values() if item["issue_type"] == "epic"]
    assert epic["status"] == "open"
    assert capsys.readouterr().err.splitlines() == [
        "todo: warning: B: bead step 'close' did not happen: no issue found matching \"t-9\""]


def test_link_reopens_a_closed_epic_for_its_pull_request(root, bd, capsys):
    assert land_all(root, bd, "A", "B")["status"] == "closed"
    todo.link(root / hand_built.DAG, "7")
    (epic,) = [item for item in beads(bd).values() if item["issue_type"] == "epic"]
    assert (epic["status"], epic["external_ref"]) == ("open", "gh-7")
    assert capsys.readouterr().err == ""
