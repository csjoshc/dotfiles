"""A resume refusal's `gone`: what tells the press whether the conversation itself is gone, so a fresh
agent is briefed, or only failed, so the conversation is kept and Try again resumes it. A timeout, an
agent's own session-gone answer (-32002 by protocol, codex-acp's -32603 naming the thread) and a
harness that cannot continue are the three shapes. Pure: no process starts."""

import pytest
from acp_support import status
from avlib.acp import client, supervisor
from fake_acp import FakeAgent

pytestmark = pytest.mark.pure


def test_a_resume_that_times_out_is_not_gone(monkeypatch, task):
    def silent(fake, process, rid, params):
        return True  # the request was taken, and is never answered

    fake = FakeAgent(answers={"session/resume": silent})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)
    monkeypatch.setattr(supervisor, "SETUP_WAIT", 0.5)

    said = supervisor.resume(client.AgentSpec(task["project"], task["bead"], task["worktree"], "opencode"), "sess-1")

    # A transient refusal: the conversation may still be there, so nothing about it is gone.
    assert isinstance(said, supervisor.Refusal) and said.gone is False and "had no answer" in said.said
    assert fake.process.ended.is_set()


def test_a_resume_of_an_unknown_session_is_gone(monkeypatch, task):
    def gone(fake, process, rid, params):
        process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32002, "message": "Session not found"}})
        return True

    fake = FakeAgent(answers={"session/resume": gone})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    said = supervisor.resume(client.AgentSpec(task["project"], task["bead"], task["worktree"], "opencode"), "sess-1")

    assert isinstance(said, supervisor.Refusal) and said.gone is True and "Session not found" in said.said
    assert fake.process.ended.is_set() and "session/prompt" not in fake.methods()



def test_a_harness_that_cannot_continue_is_gone(monkeypatch, task):
    fake = FakeAgent(resume=False, load=False)
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    said = supervisor.resume(client.AgentSpec(task["project"], task["bead"], task["worktree"], "opencode"), "sess-1", "carry on")

    assert isinstance(said, supervisor.Refusal) and said.gone is True and "cannot continue a conversation" in said.said
    assert fake.methods() == ["initialize"] and fake.process.ended.is_set() and status(task) is None



@pytest.mark.parametrize(("harness", "gone"), [("codex", True), ("opencode", False)])
def test_an_adapter_s_own_answer_for_an_unknown_session(monkeypatch, task, harness, gone):
    """codex-acp 2.6.0 answers a resume of a session it has no rollout for with -32603 whose data
    names the thread, not ACP's -32002; an internal error of another harness is not gone."""
    def lost(fake, process, rid, params):
        process.say({"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": "Internal error",
                     "data": {"details": "no rollout found for thread id sess-1"}}})
        return True

    fake = FakeAgent(answers={"session/resume": lost})
    monkeypatch.setattr(supervisor, "_spawn", fake.spawn)

    said = supervisor.resume(client.AgentSpec(task["project"], task["bead"], task["worktree"], harness), "sess-1")

    assert isinstance(said, supervisor.Refusal) and said.gone is gone
    assert fake.process.ended.is_set()

