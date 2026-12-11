"""act/owed.py's `reopened`: a Reopen cancels the clean-up a Cancel still owes — the mark is forgotten, and
the worktree a process still runs in is not retried away at the next look at the board (`hooks.settle` with
what the look read). `host` keeps runs, the tracker and the processes of each worktree (`host.users`) in
memory. Pure: no process starts.
"""

import pytest
from act_support import Host, Tracker, meta
from avlib import runs
from avlib.act import hooks
from avlib.act.landing import step
from avlib.board import inputs
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


def read(tracker: Tracker) -> dict:
    """What a look at the board reads now."""
    got = inputs.collect(tracker.project, now=tracker.bd.now)
    assert got is not None
    return got[1]


def test_reopen_cancels_an_owed_clean_up(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    # A process still works in the task's worktree at the Cancel: the clean-up keeps it, and owes it one.
    host.users[worktree] = [("zsh", 5150)]

    answer = step(tracker.project, "cancel", bead)

    assert answer.done, answer.said
    assert "were kept" in answer.said and meta(tracker, bead)[runs.CLEANUP] == "cancel"
    assert host.worktrees == {worktree: f"task/{bead}"}

    answer = step(tracker.project, "reopen", bead)

    # The clean-up it was owed is cancelled with the reopen: the mark is gone, and a look removes nothing.
    assert answer.done, answer.said
    assert runs.CLEANUP not in meta(tracker, bead)
    hooks.settle(tracker.project, read(tracker), lambda project: None)
    assert host.worktrees == {worktree: f"task/{bead}"} and runs.CLEANUP not in meta(tracker, bead)


def test_an_owed_clean_up_waits_for_a_tracker_that_cannot_be_read(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
                                                                  capsys: pytest.CaptureFixture[str]):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    host.users[worktree] = [("zsh", 5150)]
    assert step(tracker.project, "cancel", bead).done and meta(tracker, bead)[runs.CLEANUP] == "cancel"

    # Nothing runs there now, but the tracker gives no answer when the task is read again: the look removes
    # nothing, and says why in one line.
    host.users[worktree] = []
    data = read(tracker)
    capsys.readouterr()
    answer_reads(monkeypatch, lambda project, *args: None)
    hooks.settle(tracker.project, data, lambda project: None)

    said = [line for line in capsys.readouterr().out.splitlines() if line.startswith(f"av: {bead}:")]
    assert said == [f"av: {bead}: the clean-up it is owed waits: the project's tracker could not be read."]
    assert host.worktrees == {worktree: f"task/{bead}"} and meta(tracker, bead)[runs.CLEANUP] == "cancel"

