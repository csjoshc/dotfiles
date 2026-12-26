"""runs: the run record's names, the one reader of its marks, the one write of a key, and the two reads act
makes of a worktree and a bead id. bd is FakeBd and git's answers are the test's, so no process starts. Pure."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from avlib import runs
from avlib import tracker as avlib_tracker
from fake_bd import FakeBd

pytestmark = pytest.mark.pure

TODO = "2026-11-18T10:00:00Z"  # the time /todo's touch left on a bead
RUN = {"av_worktree": "/repo/.worktrees/t-1", "av_branch": "task/t-1", "av_base": "main", "av_harness": "codex", "av_session": "019a-session"}


def refuse_to_run(*_args):
    raise AssertionError("a process was started")


def test_the_record_declares_every_key_and_value():
    declared = {name: getattr(runs, name, None) for name in (
        "RUN_KEYS", "HARNESS", "TERMINAL", "COPIED", "CUT", "ATTACHED", "TAKEN", "DRIVER", "TODO_DRIVE", "BEHIND", "CLEANUP", "BLOCKER_OVERRIDE", "CLEANUPS",
        "HANDOFF_AT", "HANDOFF_AGENT", "HANDOFF_LEADERS", "HANDOFF_KEYS", "CONTINUES", "ASKED", "RETRY", "REATTACH_FAILED", "OPS", "MARKS",
    )}

    assert declared == {
        "RUN_KEYS": ("av_worktree", "av_branch", "av_base", "av_harness", "av_session"),
        "HARNESS": "av_harness",
        "TERMINAL": "av_terminal",
        "COPIED": "copied",
        "CUT": "cut",
        "ATTACHED": "attached",
        "TAKEN": "taken",
        "DRIVER": "av_driver",
        "TODO_DRIVE": "todo",
        "BEHIND": "av_behind",
        "CLEANUP": "av_cleanup",
        "BLOCKER_OVERRIDE": "av_blocker_override",
        "CLEANUPS": ("merge", "cancel"),
        "HANDOFF_AT": "av_handoff_at",
        "HANDOFF_AGENT": "av_handoff_agent",
        "HANDOFF_LEADERS": "av_handoff_leaders",
        "HANDOFF_KEYS": ("av_terminal", "av_handoff_at", "av_handoff_agent", "av_handoff_leaders"),
        "CONTINUES": "av_continues",
        "ASKED": "av_asked",
        "RETRY": "av_retry",
        "REATTACH_FAILED": "av_reattach_failed",
        "OPS": ("av_handoff_at", "av_handoff_agent", "av_handoff_leaders", "av_continues", "av_asked", "av_retry", "av_reattach_failed"),
        "MARKS": ("av_terminal", "av_driver", "av_behind", "av_cleanup", "av_blocker_override", "av_handoff_at", "av_handoff_agent", "av_handoff_leaders", "av_continues", "av_asked", "av_retry", "av_reattach_failed"),
    }


@pytest.mark.slow
def test_marks_reads_the_marks_that_are_set_as_text():
    # bd types a value it can read as a number: the pull's number it was given as text comes back as 512.
    row = {"id": "t-1", "metadata": {**RUN, "av_terminal": "cut", "av_behind": 512, "todo_touched": TODO}}

    assert runs.marks(row) == {"av_terminal": "cut", "av_behind": "512"}
    assert runs.marks({"id": "t-2"}) == {}
    # A key kept with no value is not a mark that is set, as a run with an empty branch is no run.
    assert runs.marks({"id": "t-3", "metadata": {**RUN, "av_terminal": "", "av_cleanup": None}}) == {}


@pytest.mark.slow
def test_marker_is_the_hand_off_marker_or_nothing():
    assert runs.marker({"id": "t-1", "metadata": {**RUN, "av_terminal": "cut"}}) == "cut"
    assert runs.marker({"id": "t-1", "metadata": {**RUN, "av_driver": "todo"}}) == ""
    assert runs.marker({"id": "t-2"}) == ""


@pytest.fixture()
def tracker(monkeypatch: pytest.MonkeyPatch) -> tuple[FakeBd, list[list[str]]]:
    """A tracker with one bead, `t-1`, that holds a run and /todo's touch, and every call bd got after that."""
    bd = FakeBd(datetime(2026, 11, 18, 12, 0, tzinfo=UTC))
    bd.create("a task", metadata={**RUN, "todo_touched": TODO})
    calls: list[list[str]] = []

    def run(_project: Path, argv: list[str]) -> tuple[int, str]:
        calls.append(argv)
        return bd.run(argv), ""

    monkeypatch.setattr(avlib_tracker, "run", run)
    return bd, calls


@pytest.mark.slow
def test_a_mark_writes_one_key(tracker):
    bd, calls = tracker

    assert runs.mark(Path("/repo"), "t-1", "av_terminal", "cut") is None

    assert calls == [["bd", "update", "t-1", "--set-metadata", "av_terminal=cut"]]
    assert bd.beads["t-1"]["metadata"] == {**RUN, "todo_touched": TODO, "av_terminal": "cut"}


@pytest.mark.slow
def test_a_mark_refuses_a_key_that_is_not_avs(tracker, monkeypatch):
    bd, _calls = tracker
    monkeypatch.setattr(avlib_tracker, "run", refuse_to_run)

    for key in ("todo_touched", "terminal", ""):
        assert isinstance(runs.mark(Path("/repo"), "t-1", key, "x"), runs.Refusal), key
    # Nor is a key written on a name that is not a bead id.
    assert isinstance(runs.mark(Path("/repo"), "../escape", "av_terminal", "cut"), runs.Refusal)
    assert bd.beads["t-1"]["metadata"] == {**RUN, "todo_touched": TODO}


@pytest.mark.slow
def test_uncommitted_lists_what_would_keep_a_worktree(tmp_path, monkeypatch):
    worktree = tmp_path / "t-1"
    (worktree / ".agent-local").mkdir(parents=True)
    (worktree / ".agent-local" / "notes.md").write_text("kept\n")
    asked = []

    def status(cwd: Path, argv: list[str], _timeout: float) -> tuple[int, str]:
        asked.append((cwd, argv[:2]))
        return 0, " M page.txt\0"  # git status -z: one modified file, and nothing of .agent-local/, which is ignored

    monkeypatch.setattr(runs, "_run", status)
    assert runs.uncommitted(worktree) == ["page.txt", ".agent-local/notes.md"]
    assert asked == [(worktree, ["git", "status"])]

    monkeypatch.setattr(runs, "_run", lambda _cwd, _argv, _timeout: (128, "fatal: not a git repository\n"))
    refused = runs.uncommitted(tmp_path)
    assert isinstance(refused, runs.Refusal) and "not a git repository" in refused.said


@pytest.mark.slow
def test_is_bead_takes_a_whole_bead_id_only():
    assert runs.is_bead("t-1") and runs.is_bead("dotfiles-agl.1")
    for text in ("t-1/x", "../escape", "--force", "-t-1", "t-1\n", "", None):
        assert not runs.is_bead(text), repr(text)
