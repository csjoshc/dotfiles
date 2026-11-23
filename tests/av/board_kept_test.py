"""The kept failure a board shows after a restart (`board.collect`): a task with a run, no live agent
and a kept cause shows Failed with Try again; In review it offers Try again in Reply's place. Pure."""

import json
from pathlib import Path

import pytest
from avlib import board
from board_support import _issue, _pull, _started, _tracked

pytestmark = pytest.mark.pure


def _kept(project: Path, bead: str, text: str = "the brief", failed: str = "the model is overloaded") -> Path:
    path = board.task_kept(project, bead)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"text": text, "failed": failed}))
    return path


def test_a_kept_failure_shows_failed_after_a_restart(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", status="in_progress", **_started("task/p-1"))]
    _kept(tmp_path, "p-1")

    _, data, _ = _tracked(tmp_path, monkeypatch, issues, [])

    # The kept cause stands in for the agent's status a restarted server no longer holds.
    assert data["agents"]["p-1"] == {"status": "failed", "cause": "the model is overloaded", "kept": True}
    [issue] = data["issues"]
    assert board.task_state(issue, data) == "failed"
    assert board.actions(issue, data)[0] == "try_again"
    assert board.label(issue, data, "failed") == "Failed: the model is overloaded"

    # A kept file with no failure to retry leaves the task Stopped, as before the restart.
    _kept(tmp_path, "p-1", failed="")
    _, data, _ = _tracked(tmp_path, monkeypatch, issues, [])
    [issue] = data["issues"]
    assert "p-1" not in data["agents"] and board.task_state(issue, data) == "stopped"


def test_a_kept_failure_in_review_offers_try_again_after_a_restart(tmp_path: Path, monkeypatch):
    issues = [_issue("p-1", status="in_progress", **_started("task/p-1"))]
    _kept(tmp_path, "p-1")

    _, data, _ = _tracked(tmp_path, monkeypatch, issues, [_pull(7, head="task/p-1")])

    [issue] = data["issues"]
    assert board.task_state(issue, data) == "in_review"
    assert board.actions(issue, data) == ("merge", "diff", "review", "try_again", "cancel")
    assert board.label(issue, data, "in_review") == "In review, its agent failed: the model is overloaded"
