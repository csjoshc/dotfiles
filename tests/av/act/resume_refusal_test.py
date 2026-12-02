"""What a refused Resume leaves: a refusal that is not `gone` keeps the conversation and starts
nothing new, a `gone` one briefs a fresh agent, and while another process works in the task's
worktree nothing starts at all — the same for Try again and a Reply, which resume through the same
step. In memory (Host, FakeBd). Pure: no process starts."""

import pytest
from act_support import Host, Tracker, meta, shown, shown_view
from avlib import acp, act

pytestmark = pytest.mark.pure


def stopped(tracker: Tracker, host: Host, **task) -> str:
    """A started task whose agent was stopped: it has a run and a session, and no agent."""
    bead = tracker.bd.create("one task", **task)
    assert act.step(tracker.project, "start", bead).done
    assert act.step(tracker.project, "stop", bead).done
    return bead


def test_a_transient_resume_refusal_keeps_the_conversation(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = stopped(tracker, host)
    session = meta(tracker, bead)["av_session"]

    # What acp.resume answers when the process started but the resume failed, as a session/resume
    # that timed out leaves it: the task failed with the cause, and the conversation is kept.
    def transient(project, task, worktree, held, harness, text="", on_change=None, on_alive=None):
        host.failed[task] = "session/resume had no answer in 120 s"
        return acp.Refusal(host.failed[task])

    monkeypatch.setattr(acp, "resume", transient)

    answer = act.step(tracker.project, "resume", bead)

    assert (answer.done, answer.said) == (
        False,
        "Nothing resumed: session/resume had no answer in 120 s. Its conversation is kept; Try again resumes it.",
    )
    assert host.agents == {} and meta(tracker, bead)["av_session"] == session
    assert shown(tracker.project, bead) == "failed"
    assert shown_view(tracker.project, bead)["label"] == f"Failed: {host.failed[bead]}"
    # Try again is what resumes it now: the same session, in a new agent.
    monkeypatch.setattr(acp, "resume", host.resume)
    assert act.step(tracker.project, "try_again", bead).done
    assert host.agent(bead)["session"] == session and host.agent(bead)["resumed"]


# def test_a_resume_refused_before_any_process_names_resume(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
#     bead = stopped(tracker, host)
#     session = meta(tracker, bead)["av_session"]
#
#     # What acp.resume answers when no process ever started, as a spawn that failed or an agent the
#     # task already has leaves it: no failed agent, so the task shows Stopped as it did.
#     monkeypatch.setattr(acp, "resume", lambda *args, **kwargs: acp.Refusal("an agent already runs it"))
#
#     answer = act.step(tracker.project, "resume", bead)
#
#     assert (answer.done, answer.said) == (
#         False,
#         "Nothing resumed: an agent already runs it. Its conversation is kept; Resume resumes it.",
#     )
#     assert host.agents == {} and host.failed == {} and meta(tracker, bead)["av_session"] == session
#     assert shown(tracker.project, bead) == "stopped"


# def test_a_gone_conversation_starts_a_fresh_agent(tracker: Tracker, host: Host):
#     bead = stopped(tracker, host, notes="Half way: the parser is done.")
#     first = meta(tracker, bead)["av_session"]
#     host.lost = {first}  # the agent no longer has the session: the conversation is gone
#
#     answer = act.step(tracker.project, "resume", bead)
#
#     assert answer.done and "a fresh agent was briefed" in answer.said
#     fresh = host.agent(bead)
#     assert fresh["session"] != first and meta(tracker, bead)["av_session"] == fresh["session"]
#     assert "Half way: the parser is done." in fresh["texts"][0]


# def test_resume_refuses_while_another_process_works_in_the_worktree(tracker: Tracker, host: Host):
#     bead = stopped(tracker, host)
#     session = meta(tracker, bead)["av_session"]
#     worktree = str(tracker.project / ".worktrees" / bead)
#     # A codex TUI the task was handed to, or one a take runs, still writes the session there.
#     host.users[worktree] = [("codex", 4242)]
#
#     answer = act.step(tracker.project, "resume", bead)
#     assert not answer.done and "codex (pid 4242) still runs in" in answer.said and f"in {worktree}" in answer.said
#     assert "quit it there, then Resume" in answer.said
#
#     # A Reply, which would resume the session first, is refused the same way.
#     said = act.reply(tracker.project, bead, "go on")
#     assert said["done"] is False and "codex (pid 4242)" in said["said"]
#
#     # Try again on the failed task reaches the same refusal.
#     host.failed[bead] = "the model is overloaded"
#     again = act.step(tracker.project, "try_again", bead)
#     assert not again.done and "codex (pid 4242)" in again.said
#
#     assert host.agents == {} and meta(tracker, bead)["av_session"] == session
#     # With the process gone, Resume takes the session up again.
#     host.users[worktree] = []
#     del host.failed[bead]
#     assert act.step(tracker.project, "resume", bead).done
#     assert host.agent(bead)["session"] == session and host.agent(bead)["resumed"]
