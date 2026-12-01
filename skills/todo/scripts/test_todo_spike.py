"""A spike: a ticket with Type: spike and a Time-Box that reads only, is dispatched with no
worktree or branch, ends in its note under the plan's reports/, and is never reviewed or landed.

All but one test give the rules records built by hand (hand_built.py) and the tracker of
fake_beads.py: no Git, no process. The one real check drives a dispatch and a record through
todo.main in a repository this file builds, marked slow.
"""

import contextlib
import importlib
import io
import json
import os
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
@pytest.mark.parametrize(("old", "new", "refusal"), [
    pytest.param("action: VERIFY", "action: MODIFY", "a spike's Files only read",
                 id="written-path"),
    pytest.param("Time-Box: 2h\n", "", "a spike needs a Time-Box", id="no-time-box"),
    pytest.param("Time-Box: 2h", "Time-Box: soon", "a spike needs a Time-Box", id="time-box-word"),
])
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


@pytest.mark.pure
def test_a_dispatched_spike_is_in_flight_until_it_answers(root):
    spike(root)
    facts, (first,) = dispatch_plan(root)
    applied(facts, [first])
    states = {state.id: state.state for state in todo.plan(drive(root))}
    assert states["S"] == todo.TicketState.IN_FLIGHT
    row = next(line for line in todo.status(drive(root)).splitlines() if line.startswith("S\t"))
    assert "\tKind=spike" in row
    before = ticket(root, "s").read_text()
    facts, (second,) = dispatch_plan(root)
    assert second.updates == {} and second.output == first.output
    assert ticket(root, "s").read_text() == before


@pytest.mark.pure
def test_a_spikes_answer_completes_it_with_its_note(root):
    spike(root)
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [S]")
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    note = paths(root)["reports"] / "S-note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("the answer, at length\n")
    (change,) = record(root, "RESULT: S COMPLETE the answer, short")
    assert change.updates["Builder-Result"] == f"COMPLETE the answer, short ({NOW})"
    assert (change.updates["Report"], change.updates["Stage"], change.updates["Completed-At"]) == (
        str(note), todo.Stage.COMPLETE, NOW)
    held = fields(root, "s")
    assert held["Stage"] == "COMPLETE" and held["Report"] == str(note)
    assert {state.id: state.state for state in todo.plan(drive(root))}["B"] == todo.TicketState.READY


@pytest.mark.pure
def test_a_spike_without_its_note_is_not_complete(root):
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    before = ticket(root, "s").read_text()
    for leg in ("missing", "empty"):
        note = paths(root)["reports"] / "S-note.md"
        assert not note.exists() or leg == "empty"
        if leg == "empty":
            note.parent.mkdir(exist_ok=True)
            note.write_text("   \n")
        records = todo.parse_records("RESULT: S COMPLETE the answer")
        facts = spike_facts(root, ["S"], records=records)
        with pytest.raises(todo.TodoError, match="RESULT: S BUILD"):
            todo.plan_record(facts, records)
        assert ticket(root, "s").read_text() == before


@pytest.mark.pure
def test_a_finished_spikes_bead_is_closed_with_its_answer(root, bd):
    spike(root)
    dispatch(root)
    bead = fields(root, "s")["Bead"]
    note = paths(root)["reports"] / "S-note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("the answer, at length\n")
    record(root, "RESULT: S COMPLETE the answer, short")
    held = beads(bd)[bead]
    assert (held["status"], held["close_reason"]) == ("closed", "Spike answered: the answer, short")
    # The same close is made up by the next status when record's step did not happen.
    bd(["reopen", bead])
    todo.settle_beads(drive(root))
    assert beads(bd)[bead]["close_reason"] == "Spike answered: the answer, short"


@pytest.mark.pure
def test_a_spike_is_never_reviewed_or_landed(root):
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    before = snapshot(root)
    facts = drive(root)
    facts.templates = SPIKE_TEMPLATES
    for verb in (
            lambda: todo.land(facts, "S", None),
            lambda: todo.briefs(facts, "review", ["S"]),
            lambda: todo.plan_record(spike_facts(root, ["S"], records=todo.parse_records("# VERDICT S: VERIFIED")),
                                   todo.parse_records("# VERDICT S: VERIFIED"))):
        with pytest.raises(todo.TodoError, match="a spike ends in a note"):
            verb()
    assert snapshot(root) == before
    edit(ticket(root, "s"), 'Stage: "BUILD"', 'Stage: "COMPLETE"')
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="a spike ends in a note"):
        todo.land(drive(root), "S", None)
    assert snapshot(root) == before


@pytest.mark.pure
def test_a_spike_that_needs_more_time_is_dispatched_again(root):
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    record(root, "RESULT: S BUILD still unclear")
    assert fields(root, "s")["Builder-Result"].startswith("BUILD")
    facts = spike_facts(root, ["S"])
    facts.now = "2026-11-05T14:00:00+00:00"
    (change,) = todo.plan_dispatch(facts, ["S"], gone=True)
    assert (change.updates["Dispatches"], change.updates["Dispatched-At"]) == ("2", facts.now)
    assert change.updates["Builder-Result"] is None and change.updates["Report"] is None
    applied(facts, [change])
    held = fields(root, "s")
    assert "Builder-Result" not in held and held["Dispatches"] == "2"
    assert {state.id: state.state for state in todo.plan(drive(root))}["S"] == todo.TicketState.IN_FLIGHT


@pytest.mark.pure
def test_status_warns_once_a_spike_is_past_its_time_box(root):
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    facts = drive(root)
    facts.now = "2026-11-05T15:00:00+00:00"  # three hours into a 2h box
    warnings = [line for line in todo.status(facts).splitlines() if "time box" in line]
    assert warnings == [f"WARNING: S: spike is past its time box (2h since {NOW})"]
    facts.now = "2026-11-05T13:00:00+00:00"  # one hour into it
    assert not [line for line in todo.status(facts).splitlines() if "time box" in line]
    edit(ticket(root, "s"), 'Stage: "BUILD"', 'Stage: "COMPLETE"')
    facts = drive(root)
    facts.now = "2026-11-05T15:00:00+00:00"
    assert "time box" not in todo.status(facts)


@pytest.mark.pure
def test_a_spike_that_wrote_in_the_feature_worktree_stops_its_own_record(root):
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    note = paths(root)["reports"] / "S-note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("the answer\n")
    before = ticket(root, "s").read_text()
    records = todo.parse_records("RESULT: S COMPLETE the answer")
    facts = spike_facts(root, ["S"], records=records, feature="dirty")
    with pytest.raises(todo.TodoError, match="is not clean") as caught:
        todo.plan_record(facts, records)
    assert f"{root}/feature" in str(caught.value)
    assert "RESULT: S BUILD" in str(todo.with_build_lines(caught.value, records))
    assert ticket(root, "s").read_text() == before


@pytest.mark.pure
def test_the_spike_brief_fills_every_label(root):
    spike(root)
    source = todo.template(SPIKE_TEMPLATES, "spike")
    assert set(todo.LABEL.findall(source)) == todo.LABELS["spike"]
    _, (change,) = dispatch_plan(root)
    assert not [line for line in change.output.splitlines() if line.startswith("**") and "<" in line]


@pytest.mark.pure
@pytest.mark.parametrize(("deps", "written", "refusal"), [
    pytest.param("[B]", "action: VERIFY", "Depends-On must be COMPLETE", id="waiting"),
    pytest.param("[]", "action: MODIFY", "a spike's Files only read", id="malformed"),
])
def test_a_spike_is_refused_at_dispatch_like_a_builder(root, deps, written, refusal):
    """A dispatch runs the same gates for a spike as for a builder: a malformed ticket and one
    whose dependency is not COMPLETE are both refused by name, before anything is written."""
    spike(root, deps=deps)
    edit(ticket(root, "s"), "action: VERIFY", written)
    with pytest.raises(todo.TodoError, match=refusal):
        todo.plan_dispatch(spike_facts(root, ["S"]), ["S"])


@pytest.mark.pure
def test_a_spike_in_flight_restarts_only_with_gone(root):
    """dispatch --gone on a spike in flight starts a new attempt - a second count and a fresh
    dispatch time and box - where the plain dispatch only reprinted its brief."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    facts = spike_facts(root, ["S"])
    facts.now = "2026-11-05T14:00:00+00:00"
    (change,) = todo.plan_dispatch(facts, ["S"], gone=True)
    assert (change.updates["Dispatches"], change.updates["Dispatched-At"]) == ("2", facts.now)


@pytest.mark.pure
def test_a_spike_edited_since_dispatch_takes_no_complete(root):
    """A spike's COMPLETE compares the Ticket-Hash dispatch stamped, as a builder's does: a ticket
    edited since refuses, and stays BUILD."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    note = paths(root)["reports"] / "S-note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("the answer, at length\n")
    edit(ticket(root, "s"), "## Scope\nTest", "## Scope\nA different question")
    records = todo.parse_records("RESULT: S COMPLETE yes")
    with pytest.raises(todo.TodoError, match="Ticket-Hash changed"):
        todo.plan_record(spike_facts(root, ["S"], records=records), records)
    assert fields(root, "s")["Stage"] == "BUILD"


@pytest.mark.pure
@pytest.mark.parametrize("stage", ["NEW", "COMPLETE"], ids=["new", "complete"])
def test_a_result_line_on_a_spike_that_is_not_dispatched_is_refused(root, stage):
    """RESULT needs a dispatched builder: a spike never dispatched takes no line, and one already
    complete takes no second one."""
    spike(root)
    if stage == "COMPLETE":
        edit(ticket(root, "s"), "Stage: NEW", 'Stage: "COMPLETE"')
    records = todo.parse_records("RESULT: S COMPLETE the answer")
    with pytest.raises(todo.TodoError, match="RESULT needs a dispatched builder"):
        todo.plan_record(spike_facts(root, ["S"], records=records), records)


@pytest.mark.pure
def test_the_same_result_line_twice_leaves_a_spike_unchanged(root):
    """A returned message recorded again is 'unchanged', so a builder that ran record twice or
    repeated its final line changes nothing."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    record(root, "RESULT: S BUILD still unclear")
    records = todo.parse_records("RESULT: S BUILD still unclear")
    (change,) = todo.plan_record(spike_facts(root, ["S"], records=records), records)
    assert change.updates == {} and "unchanged" in change.output


@pytest.mark.pure
def test_the_same_complete_line_twice_leaves_a_spike_unchanged(root):
    """A COMPLETE line recorded again after it completed the spike is 'unchanged', as a BUILD
    line's rerun is."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    note = paths(root)["reports"] / "S-note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("the answer, at length\n")
    record(root, "RESULT: S COMPLETE yes")
    records = todo.parse_records("RESULT: S COMPLETE yes")
    (change,) = todo.plan_record(spike_facts(root, ["S"], records=records), records)
    assert change.updates == {} and "unchanged" in change.output


@pytest.mark.pure
def test_a_returned_spike_gets_no_time_box_warning(root):
    """The warning counts a spike in flight; one whose line came back is not warned past its box."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    record(root, "RESULT: S BUILD still unclear")
    facts = drive(root)
    facts.now = "2026-11-05T15:00:00+00:00"  # three hours into a 2h box
    assert "time box" not in todo.status(facts)


@pytest.mark.pure
def test_a_spikes_brief_file_names_its_kind(root):
    """write_briefs names a dispatch's brief files by kind: a spike's file is spike-<id>.md."""
    spike(root)
    ticket_s = next(item for item in drive(root).tickets if item.id == "S")
    assert todo.brief_name(ticket_s) == "spike-S.md"


@pytest.mark.pure
def test_a_hand_edited_complete_result_on_a_spike_in_flight_is_unknown(root):
    """A hand edit can leave a spike BUILD with a COMPLETE Builder-Result. Its state is unknown,
    never awaiting-review: a spike takes no review, so the builder's states do not apply."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    edit(ticket(root, "s"), "Dispatched-At",
         f'Builder-Result: "COMPLETE {"a" * 40} ({NOW})"\nDispatched-At')
    assert {s.id: s.state for s in todo.plan(drive(root))}["S"] == todo.TicketState.UNKNOWN


@pytest.mark.pure
def test_status_reads_a_dispatch_time_with_no_offset_as_utc(root):
    """A Dispatched-At a hand edit left with no offset still compares, as UTC: status warns past
    the box instead of stopping with a traceback."""
    spike(root)
    facts, (change,) = dispatch_plan(root)
    applied(facts, [change])
    edit(ticket(root, "s"), f'Dispatched-At: "{NOW}"', 'Dispatched-At: "2026-11-05T12:00:00"')
    facts = drive(root)
    facts.now = "2026-11-05T15:00:00+00:00"  # three hours into a 2h box
    warnings = [line for line in todo.status(facts).splitlines() if "time box" in line]
    assert warnings == ["WARNING: S: spike is past its time box (2h since 2026-11-05T12:00:00)"]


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


@pytest.mark.slow
def test_a_spike_through_main_makes_no_worktree_or_branch(tmp_path, monkeypatch):
    """The one real check: through main, a spike's dispatch and record touch Git only to read."""
    root, home = tmp_path / "world", tmp_path / "home"
    home.mkdir()
    root.mkdir()
    for key, item in {"HOME": str(home), "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
                      "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
                      "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}.items():
        monkeypatch.setenv(key, item)
    monkeypatch.setattr(sync, "tracker", lambda project: lambda args: (False, "this world has no tracker"))
    build_repository(root)
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    spike(root)
    monkeypatch.chdir(root)
    dag = str(root / hand_built.DAG)

    def listed():
        """Git's own account of the repository: every worktree it registers, every branch it holds."""
        return (setup_git(root / "repo", "worktree", "list", "--porcelain"),
                setup_git(root / "repo", "branch", "--list"))

    before = listed()
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert todo.main(["dispatch", dag, "S"]) == 0
    brief = out.getvalue()
    assert str(paths(root)["reports"] / "S-note.md") in brief and listed() == before
    # In flight, a second dispatch prints the brief again and changes nothing.
    with contextlib.redirect_stdout(io.StringIO()) as out:
        assert todo.main(["dispatch", dag, "S"]) == 0
    assert out.getvalue() == brief and listed() == before
    note = paths(root)["reports"] / "S-note.md"
    note.parent.mkdir(exist_ok=True)
    note.write_text("the answer\n")
    with contextlib.redirect_stdout(io.StringIO()):
        assert todo.main(["record", dag, "RESULT: S COMPLETE the answer"]) == 0
    assert fields(root, "s")["Stage"] == "COMPLETE" and listed() == before
