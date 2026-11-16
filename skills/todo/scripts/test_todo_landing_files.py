"""What todo.py's landing reads from and writes to the disk, on records built by hand: no Git, no process.

The files are real, under a temporary directory: the archive's copies of the evidence, the paths land owns
and the ticket it writes its fields into. test_todo_landing.py holds the decision itself.
"""

import importlib
import re
import sys
import tempfile
from dataclasses import replace
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure

CANDIDATE = hand_built.CANDIDATE
# The paths the refusals name; ROOT stands for the drive's root.
REPORTS = "ROOT/repo/.agent-local/plan/example/reports"
ARCHIVE = f"{REPORTS}/A-1-{CANDIDATE}.log"


def landing(tmp_path, moment, **differs):
    """One moment of the landing as hand-built records, in a drive of its own under tmp_path."""
    return hand_built.landing_state(moment, Path(tempfile.mkdtemp(dir=tmp_path.resolve())), **differs)


def archived(tmp_path, moment="evidence-archived", **differs):
    """A moment with both copies of the evidence in reports/ and those two files on the disk: the state
    and the copies' paths."""
    state = landing(tmp_path, moment, **differs)
    archive = state.facts.dag.parent / f"reports/A-1-{CANDIDATE}.log"
    copies = {"log": archive, "exit": Path(f"{archive}.exit")}
    archive.parent.mkdir()
    copies["log"].write_bytes(hand_built.LOG)
    copies["exit"].write_bytes(b"0\n")
    return state, copies


def read_refusal(tmp_path, state, read, seen=None):
    """What land refuses with once `read`, the function it reads that evidence with, has read the disk:
    what is read there goes to the decision in place of the hand-built record. ROOT is the drive's root."""
    with pytest.raises(todo.TodoError) as refused:
        seen = read(state.facts, state.ticket, state.worker, seen or state.seen, state.log)
        todo.landing_step(state.facts, state.ticket, state.worker, seen, state.log)
    return re.sub(rf"{re.escape(str(tmp_path.resolve()))}/[^/' ]+", "ROOT", str(refused.value))


@pytest.mark.parametrize("copy", ["log", "exit"])
def test_a_symlinked_archive_copy_refuses_a_rerun(tmp_path, copy):
    # red-first: exempt preservation; moved from test_todo_landing.py; the states and texts are the same
    # Both copies hold the right bytes; one is a symlink to a file beside it in reports/.
    state, copies = archived(tmp_path, supplied=True)
    linked = copies[copy]
    linked.rename(linked.with_name(f"kept-{copy}"))
    linked.symlink_to(linked.with_name(f"kept-{copy}"))
    unread = replace(state.seen, copies=None)
    assert read_refusal(tmp_path, state, todo.observe_copies, unread) == f"symlink in owned path: {ARCHIVE}" + (
        ".exit" if copy == "exit" else "")


@pytest.mark.parametrize("copy", ["log", "exit"])
def test_an_archive_copy_linked_out_of_its_folder_refuses_a_rerun(tmp_path, copy):
    # red-first: exempt preservation; moved from test_todo_landing.py; the log's copy is refused as the sidecar's was
    # One copy is a symlink to the right bytes kept outside reports/: the refusal names the folder it left.
    state, copies = archived(tmp_path, supplied=True)
    copies[copy].rename(copies[copy].parents[1] / f"kept-{copy}")
    copies[copy].symlink_to(copies[copy].parents[1] / f"kept-{copy}")
    unread = replace(state.seen, copies=None)
    assert read_refusal(tmp_path, state, todo.observe_copies, unread) == (
        f"owned path must stay under {REPORTS}: {ARCHIVE}" + (".exit" if copy == "exit" else ""))


def test_a_log_copy_linked_out_of_the_repository_refuses_where_land_first_looks_for_it(tmp_path):
    # red-first: exempt preservation; the look is unchanged and had no test
    # A rerun without the log looks for the archived one before Git is asked whether the feature holds the
    # candidate, and refuses a path that leaves the repository there.
    state, copies = archived(tmp_path, "picked", read="patch")
    copies["log"].rename(state.facts.primary.parent / "kept.log")
    copies["log"].symlink_to(state.facts.primary.parent / "kept.log")
    assert read_refusal(tmp_path, state, lambda *args: todo.next_step(*args)[1]) == (
        f"owned path must stay under ROOT/repo: {ARCHIVE}")


@pytest.mark.parametrize("owned", ["example-a", "example-a-land"])
def test_a_symlink_at_the_worker_or_the_scratch_path_refuses_before_anything_is_read(tmp_path, owned):
    # red-first: exempt preservation; the refusal is unchanged
    # The drive cannot even be gathered: no verb goes past a link where a worktree of its own belongs.
    link = tmp_path.resolve() / "repo/.worktrees" / owned
    link.parent.mkdir(parents=True)
    (link.parent / "elsewhere").mkdir()
    link.symlink_to(link.parent / "elsewhere")
    with pytest.raises(todo.TodoError) as refused:
        hand_built.landing_state("verified", tmp_path.resolve())
    assert str(refused.value) == f"symlink in owned path: {link}"


def test_cleanup_refuses_an_owned_path_that_became_a_symlink_before_it_starts_anything(tmp_path):
    # red-first: exempt preservation; the refusals are unchanged and had no test
    # Land found no link where its worktrees belong when it began. By the time cleanup begins one is there.
    # At the scratch's path it is refused before Git is asked for the worktrees again, and at either path
    # before the worktree is looked into. No process starts, which this tier fails a test for.
    for owned, unread in (("example-a-land", {"worktrees": None, "scratch_removal": None}),
                          ("example-a-land", {"scratch_removal": None}),
                          ("example-a", {"worker_removal": None})):
        state = landing(tmp_path, "landed")
        link = state.facts.primary / ".worktrees" / owned
        link.parent.mkdir()
        (link.parent / "elsewhere").mkdir()
        link.symlink_to(link.parent / "elsewhere")
        assert read_refusal(tmp_path, state, todo.observe_cleanup, replace(state.seen, **unread)) == (
            f"symlink in owned path: ROOT/repo/.worktrees/{owned}"), unread


def test_cleanup_refuses_an_archived_report_that_became_a_symlink(tmp_path):
    # red-first: exempt preservation; the refusal is unchanged and had no test
    # The Report field names the archive and the worker was judged on its bytes. Then the archive became a
    # link to the same bytes, kept beside it: cleanup refuses where it reads the copy, before any removal.
    state = landing(tmp_path, "report-archived")
    assert todo.landing_step(state.facts, state.ticket, state.worker, state.seen, state.log) == "remove the scratch"
    archive = state.facts.dag.parent / "reports/A-1-report.md"
    archive.parent.mkdir()
    archive.with_name("kept-report.md").write_bytes(hand_built.REPORT)
    archive.symlink_to(archive.with_name("kept-report.md"))
    unread = replace(state.seen, report_copy=None, report_edited=None)
    assert read_refusal(tmp_path, state, todo.observe_cleanup, unread) == (
        f"symlink in owned path: {REPORTS}/A-1-report.md")


def test_the_git_file_is_looked_at_only_inside_a_path_git_registers(tmp_path):
    # A directory without a .git file sits where land's scratch belongs. First Git registers nothing there
    # and the directory may not be searched: up to Python 3.13 a look for a file inside it raises. Neither
    # land nor its cleanup looks, and each record holds no answer. Then Git lists it as land's scratch, and
    # both look. Either way each rule refuses the path in its own words, and no command runs inside it.
    state = landing(tmp_path, "verified")
    scratch = todo.scratch_path(state.facts, state.ticket)
    scratch.mkdir(parents=True)
    listed = [*state.facts.worktrees, {"worktree": str(scratch), "HEAD": CANDIDATE, "detached": ""}]
    for worktrees, mode in ((state.facts.worktrees, 0), (listed, 0o755)):
        scratch.chmod(mode)
        try:
            seen = todo.observe_scratch(scratch, worktrees)
            removal = todo.observe_removal(state.facts, worktrees, scratch, CANDIDATE)
        finally:
            scratch.chmod(0o755)
        with pytest.raises(todo.TodoError) as refused:
            todo.landing_step(state.facts, state.ticket, state.worker, seen, state.log)
        assert str(refused.value) == f"foreign, missing or locked scratch: {scratch}"
        with pytest.raises(todo.TodoError) as refused:
            todo.cleanup_guard(worktrees, removal, scratch, CANDIDATE)
        assert str(refused.value) == f"foreign cleanup path: {scratch}"


def test_land_writes_a_field_only_into_the_ticket_it_read(tmp_path):
    # red-first: exempt preservation; the field write is unchanged
    # A value no ticket field can hold is refused before the file is touched, and so is any write over a
    # ticket file that changed, or went, since land read it.
    ticket = landing(tmp_path, "evidence-archived").ticket
    with pytest.raises(todo.TodoError) as refused:
        todo.land_fields(ticket, {"Landing-Log": "plan/odd\x1fname/reports/A-1.log"})
    assert str(refused.value) == "expected a nonempty single-line string" and ticket.path.read_text() == ticket.text
    edited = ticket.text.replace("## Scope\nTest", "## Scope\nChanged")
    ticket.path.write_text(edited)
    with pytest.raises(todo.TodoError) as refused:
        todo.land_fields(ticket, {"Landed": f"{CANDIDATE} on feature"})
    assert str(refused.value) == "A: ticket changed during landing" and ticket.path.read_text() == edited
    ticket.path.unlink()
    with pytest.raises(todo.TodoError) as refused:
        todo.land_fields(ticket, {"Landed": f"{CANDIDATE} on feature"})
    assert str(refused.value) == f"cannot read {ticket.path}: [Errno 2] No such file or directory: '{ticket.path}'"


class FilledAfterTheLook(type(Path())):  # type: ignore[misc]
    """An archive path another writer fills right after archive_bytes() looked: the look itself is honest."""
    other = b""

    def exists(self, **kwargs):
        there = super().exists(**kwargs)
        if not there:
            self.write_bytes(self.other)
        return there


@pytest.mark.parametrize("other", [b"another writer's evidence\n", hand_built.REPORT])
def test_an_archive_that_appears_during_the_write_is_not_overwritten(tmp_path, other):
    # red-first: exempt preservation; the refusal is unchanged; the real-git case that reached it retired
    # The exclusive write finds the file that was not there a moment ago. Other bytes refuse and stay;
    # the same bytes are the archive already, and no temporary file is left either way.
    reports = tmp_path.resolve() / "reports"
    archive = FilledAfterTheLook(reports / "A-1-report.md")
    archive.other = other
    reports.mkdir()
    if other == hand_built.REPORT:
        todo.archive_bytes(archive, hand_built.REPORT, reports)
    else:
        with pytest.raises(todo.TodoError) as refused:
            todo.archive_bytes(archive, hand_built.REPORT, reports)
        assert str(refused.value) == f"archive collision: {archive}"
    assert [(path.name, path.read_bytes()) for path in reports.iterdir()] == [("A-1-report.md", other)]


def beside_the_report(state, files):
    """Files a builder left beside its report, in the worker's reviews folder: what it wrote and where."""
    reviews = state.worker.path / ".agent-local/reviews"
    for name, data in files.items():
        (reviews / name).parent.mkdir(parents=True, exist_ok=True)
        (reviews / name).write_bytes(data)
    return reviews


def test_land_keeps_what_the_builder_left_beside_its_report(tmp_path):
    # A plan asked for a screenshot in the pull request. The builder left it beside its report, land
    # archived the report alone and removed the worktree, and the screenshot was gone.
    state = landing(tmp_path, "landed")
    assert todo.landing_step(state.facts, state.ticket, state.worker, state.seen, state.log) == "archive the report"
    shots = {"highlighted-dark.png": b"\x89PNG dark", "shots/toggle-on.png": b"\x89PNG on", "A-1-result.md": b"RESULT\n"}
    reviews = beside_the_report(state, {**shots, "A-report.md": hand_built.REPORT})
    outside = tmp_path.resolve() / "not-the-builders.txt"
    outside.write_bytes(b"a file outside the worktree\n")
    (reviews / "linked.txt").symlink_to(outside)
    todo.act_landing(state.facts, state.ticket, state.worker, state.seen, state.log, todo.Step.REPORT)
    reports = state.facts.dag.parent / "reports"
    kept = {str(path.relative_to(reports)): path.read_bytes() for path in reports.rglob("*") if path.is_file()}
    # The report keeps its own name; everything else is under one folder for this attempt. A link is not
    # followed: what it points at is not the builder's to hand over.
    assert kept == {"A-1-report.md": hand_built.REPORT, **{f"A-1-files/{name}": data for name, data in shots.items()}}


def test_archiving_again_after_an_interruption_keeps_the_same_files(tmp_path):
    # Land stopped after the files and before the Report field. The step runs again: the same bytes are
    # the archive already, and a file that changed in between is refused, as a changed report is.
    state = landing(tmp_path, "landed")
    reviews = beside_the_report(state, {"shot.png": b"\x89PNG first", "A-report.md": hand_built.REPORT})
    for _ in range(2):
        state = landing_again(state)
        todo.act_landing(state.facts, state.ticket, state.worker, state.seen, state.log, todo.Step.REPORT)
    assert (state.facts.dag.parent / "reports/A-1-files/shot.png").read_bytes() == b"\x89PNG first"
    (reviews / "shot.png").write_bytes(b"\x89PNG second")
    state = landing_again(state)
    with pytest.raises(todo.TodoError) as refused:
        todo.act_landing(state.facts, state.ticket, state.worker, state.seen, state.log, todo.Step.REPORT)
    assert re.sub(rf"{re.escape(str(tmp_path.resolve()))}/[^/' ]+", "ROOT", str(refused.value)) == (
        f"archive collision: {REPORTS}/A-1-files/shot.png")


def landing_again(state):
    """The same moment with the ticket read again from the disk, as a rerun of land reads it."""
    text = state.ticket.path.read_text()
    return replace(state, ticket=todo.Ticket("A", state.ticket.path, todo.parse_ticket(text), text=text))
