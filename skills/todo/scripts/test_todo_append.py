"""todo.py append: a written ticket joins a plan under way, its neighbours made to wait on it.

The verb runs on records built by hand (hand_built.py): gather() and the bead settle are replaced
so no process starts, and the tests check what append prints, refuses and leaves in the repository
and the plan files, never which command read a fact. The one end-to-end test drives a real
repository through main and is marked slow.
"""

import importlib
import json
import os
import re
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
plan_io = importlib.import_module("plan_io")
drive_ops = importlib.import_module("drive_ops")
sync = importlib.import_module("sync")
hand_built = importlib.import_module("hand_built")
append = importlib.import_module("append")
cancel = importlib.import_module("cancel")

edit, ticket, snapshot = hand_built.edit, hand_built.ticket, hand_built.snapshot
NOW = hand_built.NOW

ROWS = [
    "A | .agent-local/tickets/a.md | the first ticket | - | low",
    "B | .agent-local/tickets/b.md | the second ticket | - | low",
    "C | .agent-local/tickets/c.md | the third ticket | - | low",
]


class Clock(datetime):
    """The one time append stamps: facts.now, so the row's date is fixed."""

    @classmethod
    def now(cls, tz=None):
        return datetime.fromisoformat(NOW)


def plan(root, rows, *extra_columns):
    """The example drive's DAG, with a table of the five columns append's row fills, plus any extra."""
    dag = root / hand_built.DAG
    header = dag.read_text().split("| Ticket")[0]
    cols = ["Ticket", "Path", "Intent", "Depends-On", "Risk", *extra_columns]
    dag.write_text(header + "| " + " | ".join(cols) + " |\n" + "|" + "---|" * len(cols) + "\n"
                   + "".join(f"| {row} |\n" for row in rows))


def drive(root):
    """Facts of the drive on disk, as gather() builds them."""
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def fields(path):
    return todo.parse_ticket(path.read_text())


def row_of(root, ticket_id):
    """The DAG's lines and the index of ticket_id's row."""
    lines = (root / hand_built.DAG).read_text().splitlines()
    return lines, next(i for i, line in enumerate(lines) if line.startswith(f"| {ticket_id} |"))


def left_as(root, name, stage, **more):
    """A ticket as a verb's write leaves it at `stage`, none of the verb's bead steps run."""
    text = ticket(root, name).read_text()
    start = text.index("Stage: ")
    extra = "".join(f"\n{key.replace('_', '-')}: {json.dumps(item)}" for key, item in more.items())
    ticket(root, name).write_text(text[:start] + f'Stage: "{stage}"{extra}' + text[text.index("\n", start):])


def gate(root, deps):
    """Append gate ticket G to the plan, waiting on deps."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text() + "| G | .agent-local/tickets/g.md | the gate | A | - |\n")
    source = ticket(root).read_text()
    (root / hand_built.TICKETS / "g.md").write_text(
        source.replace("id: A", "id: G").replace("Stage: NEW", 'Stage: NEW\nType: "integration-gate"')
              .replace("Depends-On: []", f"Depends-On: [{', '.join(deps)}]")
              .replace("path: a.py", "path: g.py"))


def new_ticket(root, name="N", extra="", deps="[]", files="n.py"):
    """A spec-written NEW ticket on disk under the tickets folder, not yet a row of the plan."""
    path = root / hand_built.TICKETS / f"{name.lower()}.md"
    path.write_text(
        f"---\nid: {name}\ntitle: the missing piece\nStage: NEW\nDepends-On: {deps}\nRisk: low\n{extra}"
        f"Files:\n  - action: MODIFY\n    path: {files}\n---\n"
        "## Scope\nAdd what the plan missed.\n\n## Acceptance Criteria → Tests\nIt works.\n\n## Verify\ntrue\n")
    return path


def args_for(root, path, reason="why it joined", after=None):
    argv = ["append", str(root / hand_built.DAG), str(path), "--reason", reason]
    if after is not None:
        argv += ["--after", after]
    return todo.build_parser()[0].parse_args(argv)


def appended(root, path, **kw):
    return append.run(args_for(root, path, **kw))


@pytest.fixture
def root(tmp_path):
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    plan(root, ROWS)
    return root


@pytest.fixture(autouse=True)
def write_state(request, monkeypatch):
    """The drive-wide write check answered as a healthy drive, for every test on the hand-built drive."""
    if "root" in request.fixturenames:
        return hand_built.write_states(monkeypatch, request.getfixturevalue("root"))
    return None


@pytest.fixture
def gathered(root, monkeypatch):
    """gather() replaced by the hand-built drive, the time fixed, and the bead settle recorded."""
    calls = []
    monkeypatch.setattr(drive_ops, "gather", lambda dag: drive(root))
    monkeypatch.setattr(
        sync, "settle_beads",
        lambda facts: calls.append((facts, (root / hand_built.DAG).read_text())))
    monkeypatch.setattr(append, "datetime", Clock)
    return calls


@pytest.mark.pure
def test_an_indented_fence_hides_its_sample_rows_from_every_dag_read():
    # A plan documents its table shape with an example fenced inside a list; those rows are not tickets.
    plan = (
        "1. Paste this shape:\n"
        "   ```md\n"
        "| Ticket | Intent |\n"
        "|---|---|\n"
        "| Z | sample |\n"
        "   ```\n"
        "\n"
        "| Ticket | Intent |\n"
        "|---|---|\n"
        "| A | One |\n"
    )
    _, rows = plan_io.scan_dag(plan)
    assert [row[0] for row in rows] == ["A"]
    columns, found = append.table(plan)
    assert columns == ["ticket", "intent"] and [row[1] for row in found] == ["A"]
    marked = cancel.dag_marked(plan, {"A": "(cancelled)"})
    assert "| A | One (cancelled) |" in marked
    assert "| Z | sample |" in marked


@pytest.mark.pure
def test_append_refuses_an_original_ticket_of_the_plan(root, gathered):
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="already a ticket"):
        appended(root, ticket(root, "b"))
    assert snapshot(root) == before


@pytest.mark.pure
@pytest.mark.parametrize(("state", "refusal"), [
    ("inside-worker", "caller is inside recorded worker"),
    ("agent-local-tracked", ".agent-local/ must be ignored"),
    ("baseline-unfinished", "missing finished Baseline-Log"),
])
def test_append_refuses_where_dispatch_would_not_write(root, gathered, write_state, state, refusal):
    """append runs the drive-wide write checks dispatch runs before its first write."""
    edit(ticket(root, "a"), "Stage: NEW", 'Stage: "BUILD"\nWorktree: "' + str(hand_built.worker_path(root)) + '"')
    path = new_ticket(root)
    write_state(state)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=re.escape(refusal)):
        appended(root, path)
    assert snapshot(root) == before and gathered == []


@pytest.mark.pure
def test_append_refuses_a_drive_that_stops_being_writable_before_it_writes(root, gathered, monkeypatch):
    """The gather that confirms the plan is checked again, as dispatch checks its fresh gather."""
    path = new_ticket(root)
    looks = iter(["healthy", "baseline-unfinished"])
    monkeypatch.setattr(drive_ops, "observe_write", lambda facts: hand_built.write_seen(next(looks), root))
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=re.escape("missing finished Baseline-Log")):
        appended(root, path)
    assert snapshot(root) == before and gathered == []


@pytest.mark.pure
def test_append_refuses_a_plan_whose_feature_worktree_is_gone(root, gathered, monkeypatch):
    """The work append adds would need the feature worktree, so a missing one refuses it, as it
    refuses dispatch; cancel takes such a plan (test_todo_cancel.py)."""
    broken = hand_built.feature_state("directory-gone", root)

    def gone(dag):
        header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
        return todo.drive_facts(root / hand_built.DAG, header, entries, broken.worktrees, broken.seen)

    monkeypatch.setattr(drive_ops, "gather", gone)
    path = new_ticket(root)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="is not a linked worktree"):
        appended(root, path)
    assert snapshot(root) == before and gathered == []


@pytest.mark.pure
def test_append_adds_the_row_and_records_when_and_why(root, gathered):
    left_as(root, "a", "COMPLETE", Landed="abc on feature")
    path = new_ticket(root, deps="[A]")
    out = appended(root, path)
    found = fields(path)
    assert (found["Added-At"], found["Added-Reason"]) == (NOW, "why it joined")
    lines, at = row_of(root, "N")
    assert at == len(lines) - 1
    assert lines[at] == ("| N | .agent-local/tickets/n.md | the missing piece "
                         "(added 2026-11-05: why it joined) | A | low |")
    assert "N: appended" in out and "Growth: original=3 added=1 cancelled=0" in out


@pytest.mark.pure
def test_after_places_the_row_and_keeps_the_tables_shape(root, gathered):
    plan(root, [row + " | -" for row in ROWS], "Gate")
    path = new_ticket(root)
    appended(root, path, after="B")
    lines, at = row_of(root, "N")
    cells = [cell.strip() for cell in lines[at].strip("|").split("|")]
    assert lines[at - 1].startswith("| B |") and cells[-1] == "-"


@pytest.mark.pure
def test_the_tickets_it_blocks_and_its_gate_now_wait_for_it(root, gathered):
    gate(root, ["A"])
    path = new_ticket(root, extra="Blocks: [C]\nGate: G\n")
    appended(root, path)
    assert fields(ticket(root, "c"))["Depends-On"] == ["N"]
    assert fields(ticket(root, "g"))["Depends-On"] == ["A", "N"]
    lines, at = row_of(root, "C")
    assert lines[at].split("|")[4].strip() == "N"
    lines, at = row_of(root, "G")
    assert lines[at].split("|")[4].strip() == "A, N"
    status_row = next(line for line in todo.status(drive(root)).splitlines() if line.startswith("C\t"))
    assert "state=waiting" in status_row


@pytest.mark.pure
def test_append_refuses_a_path_a_ticket_in_flight_writes(root, gathered):
    left_as(root, "a", "BUILD", Worktree="/work")
    path = new_ticket(root, files="a.py")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match=r"N.*A.*a\.py"):
        appended(root, path)
    assert snapshot(root) == before


@pytest.mark.pure
def test_an_overlap_with_a_ticket_it_waits_for_is_allowed(root, gathered):
    left_as(root, "a", "BUILD", Worktree="/work")
    path = new_ticket(root, files="a.py", deps="[A]")
    out = appended(root, path)
    assert "N: appended" in out
    lines, at = row_of(root, "N")
    assert lines[at].split("|")[4].strip() == "A"


@pytest.mark.pure
def test_append_refuses_a_ticket_that_can_never_start(root, gathered):
    left_as(root, "c", "CANCELLED", Cancelled_Reason="dropped")
    path = new_ticket(root, deps="[C]")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="could never start"):
        appended(root, path)
    assert snapshot(root) == before
    # Through another ticket: N waits on B, which waits on cancelled C.
    edit(ticket(root, "b"), "Depends-On: []", "Depends-On: [C]")
    path.write_text(path.read_text().replace("Depends-On: [C]", "Depends-On: [B]"))
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="could never start"):
        appended(root, path)
    assert snapshot(root) == before


@pytest.mark.pure
def test_append_refuses_a_malformed_ticket_and_changes_nothing(root, gathered):
    cases = [
        ("id: N\n", "id: A\n", "already a ticket"),
        ("Depends-On: []", "Depends-On: [ZZ]", "ZZ"),
        ("Depends-On: []", "Depends-On: [C]\nBlocks: [C]", "cycle"),
        ("Risk: low\n", "", "Files and Risk are required"),
        ("\n## Verify\n", "\n## Noverify\n", "expected one ## Verify section"),
        ("path: n.py", "path: ../n.py", "unsafe Files path"),
        ("Stage: NEW", "Stage: BUILD", "NEW ticket"),
    ]
    for old, new, match in cases:
        path = new_ticket(root)
        edit(path, old, new)
        before = snapshot(root)
        with pytest.raises(todo.TodoError, match=match):
            appended(root, path)
        assert snapshot(root) == before
        path.unlink()
    # A file outside the tickets folder is refused the same way.
    outside = root / "elsewhere.md"
    outside.write_text(new_ticket(root).read_text())
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="ticket path must stay under"):
        appended(root, outside)
    assert snapshot(root) == before


@pytest.mark.pure
def test_append_refuses_to_hold_back_work_that_started(root, gathered):
    left_as(root, "c", "BUILD", Worktree="/work", Dispatches="1")
    path = new_ticket(root, extra="Blocks: [C]\n")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="C"):
        appended(root, path)
    assert snapshot(root) == before
    gate(root, ["A"])
    edit(ticket(root, "g"), "Stage: NEW", 'Stage: "COMPLETE"')
    other = new_ticket(root, "M", extra="Gate: G\n")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="G"):
        appended(root, other)
    assert snapshot(root) == before


@pytest.mark.pure
def test_append_refuses_a_reason_the_table_cannot_hold(root, gathered):
    path = new_ticket(root)
    before = snapshot(root)
    for reason in ("", "two\nlines", "holds a | mark"):
        with pytest.raises(todo.TodoError, match="one line"):
            appended(root, path, reason=reason)
    assert snapshot(root) == before


@pytest.mark.pure
def test_a_rerun_finishes_an_interrupted_append(root, gathered, monkeypatch):
    path = new_ticket(root, extra="Blocks: [C]\n")
    moments = iter(["2026-11-05T12:00:00+00:00", "2026-11-05T13:00:00+00:00"])

    class Moments(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.fromisoformat(next(moments))

    monkeypatch.setattr(append, "datetime", Moments)
    calls = []
    real_write = todo.atomic_write

    def interrupted(target, data, **kw):
        calls.append(target)
        if len(calls) == 2:
            raise OSError("interrupted")
        return real_write(target, data, **kw)

    monkeypatch.setattr(plan_io, "atomic_write", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        appended(root, path)
    first = fields(path)["Added-At"]
    monkeypatch.setattr(plan_io, "atomic_write", real_write)
    out = appended(root, path)
    lines = (root / hand_built.DAG).read_text().splitlines()
    assert sum(line.startswith("| N |") for line in lines) == 1
    assert fields(path)["Added-At"] == first and fields(ticket(root, "c"))["Depends-On"] == ["N"]
    assert "N: appended" in out


@pytest.mark.pure
def test_append_refuses_when_the_plan_moved_under_it(root, monkeypatch):
    calls = []

    def gathering(dag):
        calls.append(dag)
        if len(calls) == 2:
            edit(root / hand_built.DAG, "the second ticket", "moved under append")
        return drive(root)

    monkeypatch.setattr(drive_ops, "gather", gathering)
    monkeypatch.setattr(append, "datetime", Clock)
    path = new_ticket(root)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="moved"):
        appended(root, path)
    after = snapshot(root)
    # The DAG differs only by the row the test itself changed mid-flight; append wrote nothing.
    before.pop(str(hand_built.DAG)), after.pop(str(hand_built.DAG))
    assert after == before


@pytest.mark.pure
def test_append_hands_the_grown_plan_to_the_bead_settle(root, gathered):
    appended(root, new_ticket(root))
    assert len(gathered) == 1
    facts, dag_text = gathered[0]
    assert "N" in {item.id for item in facts.tickets} and "| N |" in dag_text


@pytest.mark.pure
def test_the_task_sequence_is_written_before_the_neighbours_files(root, gathered, monkeypatch):
    """The ticket's write order: the new ticket's fields, the DAG, then each file that gains the id.
    Stopping after the row still leaves a plan status reads and a rerun can finish."""
    gate(root, ["A"])
    path = new_ticket(root, extra="Blocks: [C]\nGate: G\n")
    writes = []
    real_write = todo.atomic_write

    def recording(target, data, **kw):
        writes.append(Path(target))
        return real_write(target, data, **kw)

    monkeypatch.setattr(plan_io, "atomic_write", recording)
    appended(root, path)
    tickets = root / hand_built.TICKETS
    assert writes == [tickets / "n.md", root / hand_built.DAG,
                      tickets / "c.md", tickets / "g.md"]


@pytest.mark.pure
def test_the_writes_are_parsed_before_the_first_write(root, gathered, monkeypatch):
    """A result that does not parse is a refusal before any write, not a broken file on disk."""
    path = new_ticket(root, extra="Blocks: [C]\n")
    real_parse = todo.parse_dag

    def refusing(text):
        if "| N |" in text:
            raise todo.TodoError("the grown table does not parse")
        return real_parse(text)

    monkeypatch.setattr(plan_io, "parse_dag", refusing)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="does not parse"):
        appended(root, path)
    assert snapshot(root) == before


@pytest.mark.pure
def test_after_must_name_a_ticket_of_the_plan(root, gathered):
    path = new_ticket(root)
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="--after ZZ is not a ticket of this plan"):
        appended(root, path, after="ZZ")
    assert snapshot(root) == before


@pytest.mark.pure
def test_append_refuses_a_helper_field_already_on_the_ticket(root, gathered):
    """A field the helper owns and append did not write is a refusal; Bead too, on a first call."""
    for extra, match in [('Bead: "x-1"\n', "Bead"), ('Dispatches: "1"\n', "Dispatches")]:
        path = new_ticket(root, extra=extra)
        before = snapshot(root)
        with pytest.raises(todo.TodoError, match=f"helper's fields.*{match}"):
            appended(root, path)
        assert snapshot(root) == before
        path.unlink()


@pytest.mark.pure
def test_a_table_with_no_path_column_finds_the_new_ticket_by_its_id(root, gathered):
    """Without a Path column the id alone must find this file; two files holding it is a refusal."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text().split("| Ticket")[0]
                   + "| Ticket | Intent | Depends-On |\n|---|---|---|\n"
                   + "| A | the first ticket | - |\n| B | the second ticket | - |\n"
                   + "| C | the third ticket | - |\n")
    out = appended(root, new_ticket(root))
    lines, at = row_of(root, "N")
    assert "n.md" not in lines[at] and "N: appended" in out
    other = new_ticket(root, "M")
    (root / hand_built.TICKETS / "m-dup.md").write_text(other.read_text())
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="expected one ticket by id"):
        appended(root, other)
    assert snapshot(root) == before


@pytest.mark.pure
def test_the_gate_field_must_name_a_gate_of_the_plan(root, gathered):
    """B is a ticket of the plan but no gate; ZZ is no ticket at all. Both refuse."""
    path = new_ticket(root, extra="Gate: B\n")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="Gate B is not a gate of this plan"):
        appended(root, path)
    assert snapshot(root) == before
    edit(path, "Gate: B", "Gate: ZZ")
    before = snapshot(root)
    with pytest.raises(todo.TodoError, match="Gate ZZ is not a gate of this plan"):
        appended(root, path)
    assert snapshot(root) == before


@pytest.mark.pure
def test_a_gate_already_waiting_through_another_ticket_gains_no_id(root, gathered):
    """G waits on C, and C is held back on N: the gate already waits on N through C, so its file
    and its row are left alone."""
    gate(root, ["C"])
    edit(root / hand_built.DAG, "the gate | A |", "the gate | C |")
    path = new_ticket(root, extra="Blocks: [C]\nGate: G\n")
    before = ticket(root, "g").read_bytes()
    appended(root, path)
    assert fields(ticket(root, "c"))["Depends-On"] == ["N"]
    assert fields(ticket(root, "g"))["Depends-On"] == ["C"]
    assert ticket(root, "g").read_bytes() == before
    lines, at = row_of(root, "G")
    assert lines[at].split("|")[4].strip() == "C"


@pytest.mark.pure
def test_a_landed_or_cancelled_tickets_written_paths_are_free(root, gathered):
    """Only a dispatched, unlanded, uncancelled ticket's paths may collide; landed and cancelled
    tickets no longer write."""
    left_as(root, "a", "COMPLETE", Worktree="/work", Landed="abc on feature")
    left_as(root, "c", "CANCELLED", Worktree="/work2", Cancelled_Reason="dropped")
    assert "N: appended" in appended(root, new_ticket(root, files="a.py"))
    assert "M: appended" in appended(root, new_ticket(root, "M", files="source.py"))


@pytest.mark.pure
def test_a_reruns_row_carries_the_first_calls_reason(root, gathered, monkeypatch):
    """The fields the first call wrote are the stamp: a rerun under another reason still writes
    the row with the first."""
    path = new_ticket(root)
    calls = []
    real_write = todo.atomic_write

    def interrupted(target, data, **kw):
        calls.append(target)
        if len(calls) == 2:
            raise OSError("interrupted")
        return real_write(target, data, **kw)

    monkeypatch.setattr(plan_io, "atomic_write", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        appended(root, path, reason="first reason")
    monkeypatch.setattr(plan_io, "atomic_write", real_write)
    appended(root, path, reason="a different reason")
    lines, at = row_of(root, "N")
    assert "first reason" in lines[at] and "a different reason" not in lines[at]
    assert fields(path)["Added-Reason"] == "first reason"


@pytest.mark.pure
def test_the_same_command_twice_adds_no_second_row(root, gathered):
    path = new_ticket(root)
    appended(root, path)
    out = appended(root, path)
    lines = (root / hand_built.DAG).read_text().splitlines()
    assert sum(line.startswith("| N |") for line in lines) == 1 and "N: appended" in out


@pytest.mark.pure
def test_a_pipe_in_the_title_becomes_a_slash_in_the_row(root, gathered):
    path = new_ticket(root)
    edit(path, "title: the missing piece", "title: join a | b")
    out = appended(root, path)
    lines, at = row_of(root, "N")
    cells = [cell.strip() for cell in lines[at].strip("|").split("|")]
    assert cells[2] == "join a / b (added 2026-11-05: why it joined)" and "N: appended" in out


@pytest.mark.pure
def test_a_plan_may_have_text_and_a_second_table_after_its_tickets(root, gathered):
    """The ticket table is the header's run of row lines; prose, a blank line, a heading and another
    table after it are the plan's, not the table's. The row lands after the last ticket row."""
    dag = root / hand_built.DAG
    dag.write_text(dag.read_text()
                   + "\nNotes on the wave.\n\n## Waves\n\n| Wave | Tickets |\n|---|---|\n"
                   + "| 1 | A, B |\n| 2 | C |\n")
    out = appended(root, new_ticket(root))
    lines, at = row_of(root, "N")
    assert lines[at - 1].startswith("| C |") and "## Waves" in "\n".join(lines[at + 1:])
    assert "N: appended" in out


@pytest.mark.pure
def test_a_rerun_finishes_when_the_ticket_gained_a_bead(root, gathered, monkeypatch):
    """A dispatch meanwhile writes every ticket of the plan a bead; the rerun still finishes what
    the interrupted call left."""
    path = new_ticket(root, extra="Blocks: [C]\n")
    calls = []
    real_write = todo.atomic_write

    def interrupted(target, data, **kw):
        calls.append(target)
        if len(calls) == 2:
            raise OSError("interrupted")
        return real_write(target, data, **kw)

    monkeypatch.setattr(plan_io, "atomic_write", interrupted)
    with pytest.raises(OSError, match="interrupted"):
        appended(root, path)
    monkeypatch.setattr(plan_io, "atomic_write", real_write)
    edit(path, "Added-Reason:", 'Bead: "dotfiles-x.9"\nAdded-Reason:')
    out = appended(root, path)
    assert fields(path)["Bead"] == "dotfiles-x.9"
    assert fields(ticket(root, "c"))["Depends-On"] == ["N"] and "N: appended" in out


@pytest.mark.pure
def test_a_file_with_crlf_line_ends_keeps_them(root, gathered):
    dag = root / hand_built.DAG
    dag.write_bytes(dag.read_bytes().replace(b"\n", b"\r\n"))
    path = new_ticket(root, extra="Blocks: [C]\n")
    target = ticket(root, "c")
    target.write_bytes(target.read_bytes().replace(b"\n", b"\r\n"))
    appended(root, path)
    for file in (dag, target):
        data = file.read_bytes()
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b"")


def setup_git(cwd, *args, input=None):
    result = subprocess.run(["git", "-C", str(cwd), *args], capture_output=True, text=True,
                            timeout=10, input=input)
    assert result.returncode == 0, result.stderr
    return result.stdout


def build_repository(root):
    """A primary `repo` cloned from a bare origin, and the `feature` and `other` worktrees the example
    drive names, all at one commit."""
    origin = root / "origin.git"
    origin.mkdir(parents=True)
    setup_git(origin, "init", "-q", "--bare", "--template=", "--initial-branch=main")
    setup_git(origin, "fast-import", "--quiet", "--done", input=(
        "commit refs/heads/main\ncommitter Test <test@example.invalid> 1700000000 +0000\n"
        "data 4\nbase\n\ndone\n"
    ))
    setup_git(root, "clone", "-q", "--local", "--no-hardlinks", "--template=", str(origin), str(root / "repo"))
    (root / "repo/.git/info").mkdir(exist_ok=True)
    (root / "repo/.git/info/exclude").write_text(".agent-local/\n.worktrees/\n")
    setup_git(root / "repo", "worktree", "add", "-qb", "feature", str(root / "feature"))
    setup_git(root / "repo", "worktree", "add", "-qb", "other", str(root / "other"))


@pytest.mark.slow
def test_append_through_main_on_a_real_repository(tmp_path, monkeypatch, capsys):
    root = tmp_path.resolve()
    build_repository(root)
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setattr(sync, "tracker", lambda project: lambda args: (False, "this world has no tracker"))
    monkeypatch.chdir(root)
    dag = root / hand_built.DAG
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    assert todo.main(["append", str(dag), str(new_ticket(root)), "--reason", "why it joined"]) == 0
    assert "N: appended" in capsys.readouterr().out
    assert todo.main(["status", str(dag)]) == 0
    out = capsys.readouterr().out
    row = next(line for line in out.splitlines() if line.startswith("N\t"))
    assert "state=ready" in row
    assert "Next: N: python3 " in out and f"dispatch {dag} N" in out


@pytest.mark.slow
def test_readonly_status_leaves_tickets_board_and_leases_unchanged(tmp_path, monkeypatch, capsys):
    """`status --readonly` only reports: no tracker call, no ticket write, no lease renewal.

    Plain status keeps its recovery role: it still settles the board after reporting.
    """
    fake_beads = importlib.import_module("fake_beads")
    root = tmp_path.resolve()
    build_repository(root)
    hand_built.drive_files(root)
    hand_built.prepare_dispatch(root)
    for key in list(os.environ):
        if key.startswith("GIT_"):
            monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    tracker = fake_beads.FakeBeads(datetime.fromisoformat(hand_built.NOW))
    asked = []

    def watched(args):
        asked.append(args)
        return tracker(args)

    monkeypatch.setattr(sync, "tracker", lambda project: watched)
    monkeypatch.setattr(sync, "linked_head", lambda *_: "")
    monkeypatch.chdir(root)
    dag = root / hand_built.DAG
    assert todo.main(["dispatch", str(dag), "A"]) == 0
    capsys.readouterr()
    ticket_bytes = ticket(root).read_bytes()
    board_before = tracker.export()
    asked.clear()
    assert todo.main(["status", "--readonly", str(dag)]) == 0
    out = capsys.readouterr().out
    assert "A\tStage=" in out, out
    assert asked == [], f"readonly status still called the tracker: {asked}"
    assert ticket(root).read_bytes() == ticket_bytes
    assert tracker.export() == board_before, "readonly status changed a board record or lease"
    assert todo.main(["status", str(dag)]) == 0
    capsys.readouterr()
    assert asked, "plain status no longer settles the board"
