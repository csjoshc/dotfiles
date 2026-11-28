"""routes/joined.py snapshot: a task is pending on the joined board when, and only when, the repo board
shows its agent's permission request (a task that Needs you or is In review). In-process, no server."""

import pytest
from avlib.routes import board_repos, joined  # link-ok: the snapshot's own unit test, gather is its seam

pytestmark = pytest.mark.pure

CARD = {"id": "r1", "kind": "execute", "title": "Run ls", "shown": "ls", "allow": "o1", "deny": "o2"}


def pending(monkeypatch, issue: dict, runs: dict) -> dict | None:
    data = {"issues": [issue], "agents": {issue["id"]: {"status": "waiting", "request": CARD}},
            "runs": runs, "pulls": {}, "blocked": {}, "trust": {}, "prefix": ""}
    monkeypatch.setattr(board_repos, "gather", lambda: [("k", "north", data)])
    return joined.snapshot()["tasks"][0]["pending"]


def test_a_running_task_whose_agent_asks_a_permission_is_pending(monkeypatch):
    # red-first: exempt the half of the rule the gate keeps; the two tests below pin the change
    assert pending(monkeypatch, {"id": "a", "title": "t", "status": "in_progress"}, {"a": {}}) == {"id": "r1", "title": "Run ls"}


def test_a_closed_task_is_not_pending_though_its_agent_still_asks(monkeypatch):
    assert pending(monkeypatch, {"id": "a", "title": "t", "status": "closed"}, {"a": {}}) is None


def test_a_task_with_no_run_is_not_pending_though_an_agent_asks(monkeypatch):
    assert pending(monkeypatch, {"id": "a", "title": "t", "status": "open"}, {}) is None
