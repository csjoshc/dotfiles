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


@pytest.mark.parametrize("copy", ["log"])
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


@pytest.mark.parametrize("copy", ["log"])
def test_an_archive_copy_linked_out_of_its_folder_refuses_a_rerun(tmp_path, copy):
    # red-first: exempt preservation; moved from test_todo_landing.py; the log's copy is refused as the sidecar's was
    # One copy is a symlink to the right bytes kept outside reports/: the refusal names the folder it left.
    state, copies = archived(tmp_path, supplied=True)
    copies[copy].rename(copies[copy].parents[1] / f"kept-{copy}")
    copies[copy].symlink_to(copies[copy].parents[1] / f"kept-{copy}")
    unread = replace(state.seen, copies=None)
    assert read_refusal(tmp_path, state, todo.observe_copies, unread) == (
        f"owned path must stay under {REPORTS}: {ARCHIVE}" + (".exit" if copy == "exit" else ""))














class FilledAfterTheLook(type(Path())):  # type: ignore[misc]
    """An archive path another writer fills right after archive_bytes() looked: the look itself is honest."""
    other = b""

    def exists(self, **kwargs):
        there = super().exists(**kwargs)
        if not there:
            self.write_bytes(self.other)
        return there




def beside_the_report(state, files):
    """Files a builder left beside its report, in the worker's reviews folder: what it wrote and where."""
    reviews = state.worker.path / ".agent-local/reviews"
    for name, data in files.items():
        (reviews / name).parent.mkdir(parents=True, exist_ok=True)
        (reviews / name).write_bytes(data)
    return reviews






def landing_again(state):
    """The same moment with the ticket read again from the disk, as a rerun of land reads it."""
    text = state.ticket.path.read_text()
    return replace(state, ticket=todo.Ticket("A", state.ticket.path, todo.parse_ticket(text), text=text))
