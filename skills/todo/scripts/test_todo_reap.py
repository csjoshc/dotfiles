"""todo.py reap, on records built by hand: which processes it ends and when it refuses. No process
is started or signalled: the process list and the signal are replaced.
"""

import importlib
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
hand_built = importlib.import_module("hand_built")

pytestmark = pytest.mark.pure

edit, ticket = hand_built.edit, hand_built.ticket


@pytest.fixture
def root(tmp_path):
    root = tmp_path.resolve()
    hand_built.drive_files(root)
    return root


@pytest.fixture
def ended(monkeypatch):
    """The pids reap signalled, in order; none is."""
    pids: list[int] = []
    monkeypatch.setattr(todo, "end_process", pids.append)
    return pids


def running(monkeypatch, *processes):
    """The process list reap reads: (pid, parent, command, cwd) each."""
    safety = todo.tidy_safety()
    monkeypatch.setattr(safety, "processes", lambda lsof: {p[0]: safety.Process(*p) for p in processes})


def returned(root, result='Builder-Result: "COMPLETE abc"\n', worktree=None):
    """Ticket A as a dispatch and its builder's return leave it."""
    worktree = worktree or hand_built.worker_path(root)
    edit(ticket(root), "Stage: NEW\n", f"Stage: BUILD\nWorktree: {worktree}\n{result}")


def drive(root):
    state = hand_built.feature_state("healthy", root)
    header, entries = todo.parse_dag((root / hand_built.DAG).read_text())
    return todo.drive_facts(root / hand_built.DAG, header, entries, state.worktrees, state.seen)


def test_reap_ends_each_process_in_the_worker_or_its_scratch_and_says_which(root, ended, monkeypatch):
    worker = hand_built.worker_path(root)
    returned(root)
    running(monkeypatch,
            (40, 1, "node", f"{worker}/web"), (41, 1, "esbuild", f"{worker}-land"), (42, 1, "pytest", str(worker)),
            # Not the ticket's: the primary, another ticket's worker, a path that only starts with the worker's.
            (50, 1, "zsh", str(root / "repo")), (51, 1, "node", str(hand_built.worker_path(root, "B"))),
            (52, 1, "vim", f"{worker}-landing"), (53, 1, "sleep", ""))
    assert todo.reap(drive(root), "A") == (
        f"ended node (pid 40) in {worker}/web\nended esbuild (pid 41) in {worker}-land\nended pytest (pid 42) in {worker}\n")
    assert ended == [40, 41, 42]


def test_reap_with_nothing_to_end_prints_nothing(root, ended, monkeypatch):
    returned(root)
    running(monkeypatch, (50, 1, "zsh", str(root / "repo")))
    assert todo.reap(drive(root), "A") == "" and ended == []


def test_reap_never_ends_its_caller_or_a_parent_of_it(root, ended, monkeypatch):
    worker, me = str(hand_built.worker_path(root)), os.getpid()
    returned(root)
    running(monkeypatch, (me, 61, "python3", worker), (61, 62, "zsh", worker), (62, 1, "claude", worker),
            (63, 62, "node", worker))
    assert todo.reap(drive(root), "A") == f"ended node (pid 63) in {worker}\n" and ended == [63]
    # A caller the list does not hold still spares its own parent.
    ended.clear()
    running(monkeypatch, (os.getppid(), 1, "zsh", worker))
    assert todo.reap(drive(root), "A") == "" and ended == []


def test_a_process_that_ended_by_itself_is_not_reported(root, monkeypatch):
    worker = str(hand_built.worker_path(root))
    returned(root)
    running(monkeypatch, (40, 1, "node", worker), (41, 1, "sleep", worker))

    def end(pid):
        if pid == 40:
            raise ProcessLookupError(3, "No such process")

    monkeypatch.setattr(todo, "end_process", end)
    assert todo.reap(drive(root), "A") == f"ended sleep (pid 41) in {worker}\n"


@pytest.mark.parametrize(("state", "reason"), [
    ("new", "A: no recorded Worktree; reap ends processes only in a dispatched ticket's worktrees"),
    ("in-flight", "A: the builder has not returned; reap would end it"),
    ("elsewhere", "A: recorded Worktree is not the ticket's own: {root}/feature"),
])
def test_reap_refuses_and_ends_nothing(root, ended, monkeypatch, state, reason):
    if state == "in-flight":
        returned(root, result="")
    elif state == "elsewhere":
        returned(root, worktree=root / "feature")
    worker = str(hand_built.worker_path(root))
    running(monkeypatch, (40, 1, "node", worker), (41, 1, "node", str(root / "feature")))
    with pytest.raises(todo.TodoError) as refused:
        todo.reap(drive(root), "A")
    assert str(refused.value) == reason.format(root=root) and ended == []
