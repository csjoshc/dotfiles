"""The fixtures the acp tests share: each test is the av server, a fake agent, and a task with a worktree."""

import pytest
from avlib.acp import harnesses, supervisor
from fake_acp import FakeAgent


@pytest.fixture(autouse=True)
def hosting(monkeypatch):
    """Each test is the av server: statuses are this process's own."""
    monkeypatch.setattr(supervisor, "_HOST", True)


@pytest.fixture()
def fake(monkeypatch):
    """A fake agent every start or resume spawns; whatever a test leaves running is ended after it."""
    agent = FakeAgent()
    monkeypatch.setattr(supervisor, "_spawn", agent.spawn)
    yield agent
    supervisor.end_all(0.5)


@pytest.fixture()
def task(tmp_path, monkeypatch):
    monkeypatch.setitem(harnesses.HARNESSES, "plain", harnesses.Harness("plain", "plain"))
    worktree = tmp_path / "repo" / ".worktrees" / "p-1"
    worktree.mkdir(parents=True)
    return {"project": tmp_path / "repo", "bead": "p-1", "worktree": worktree}
