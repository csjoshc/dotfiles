"""What a refused Resume leaves: a refusal that is not `gone` keeps the conversation and starts
nothing new, a `gone` one briefs a fresh agent, and while another process works in the task's
worktree nothing starts at all — the same for Try again and a Reply, which resume through the same
step. In memory (Host, FakeBd). Pure: no process starts."""

import pytest
from act_support import Host, Tracker, meta, shown, shown_view
from avlib import procs, runs
from avlib.acp import supervisor
from avlib.act import messages
from avlib.act.landing import step
from avlib.act.press import Refused

pytestmark = pytest.mark.pure


def stopped(tracker: Tracker, host: Host, **task) -> str:
    """A started task whose agent was stopped: it has a run and a session, and no agent."""
    bead = tracker.bd.create("one task", **task)
    assert step(tracker.project, "start", bead).done
    assert step(tracker.project, "stop", bead).done
    return bead


def test_a_transient_resume_refusal_keeps_the_conversation(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = stopped(tracker, host)
    session = meta(tracker, bead)["av_session"]

    # What supervisor.resume answers when the process started but the resume failed, as a session/resume
    # that timed out leaves it: the task failed with the cause, and the conversation is kept.
    def transient(spec, held, text=""):
        host.failed[spec.bead] = "session/resume had no answer in 120 s"
        return supervisor.Refusal(host.failed[spec.bead])

    monkeypatch.setattr(supervisor, "resume", transient)

    answer = step(tracker.project, "resume", bead)

    assert (answer.done, answer.said) == (
        False,
        "Nothing resumed: session/resume had no answer in 120 s. Its conversation is kept; Try again resumes it.",
    )
    assert host.agents == {} and meta(tracker, bead)["av_session"] == session
    assert shown(tracker.project, bead) == "failed"
    assert shown_view(tracker.project, bead)["label"] == f"Failed: {host.failed[bead]}"
    # Try again is what resumes it now: the same session, in a new agent.
    monkeypatch.setattr(supervisor, "resume", host.resume)
    assert step(tracker.project, "try_again", bead).done
    assert host.agent(bead)["session"] == session and host.agent(bead)["resumed"]


@pytest.mark.slow
def test_a_resume_refused_before_any_process_names_resume(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = stopped(tracker, host)
    session = meta(tracker, bead)["av_session"]

    # What supervisor.resume answers when no process ever started, as a spawn that failed or an agent the
    # task already has leaves it: no failed agent, so the task shows Stopped as it did.
    monkeypatch.setattr(supervisor, "resume", lambda *args, **kwargs: supervisor.Refusal("an agent already runs it"))

    answer = step(tracker.project, "resume", bead)

    assert (answer.done, answer.said) == (
        False,
        "Nothing resumed: an agent already runs it. Its conversation is kept; Resume resumes it.",
    )
    assert host.agents == {} and host.failed == {} and meta(tracker, bead)["av_session"] == session
    assert shown(tracker.project, bead) == "stopped"


@pytest.mark.slow
def test_a_gone_conversation_starts_a_fresh_agent(tracker: Tracker, host: Host):
    bead = stopped(tracker, host, notes="Half way: the parser is done.")
    first = meta(tracker, bead)["av_session"]
    host.lost = {first}  # the agent no longer has the session: the conversation is gone

    answer = step(tracker.project, "resume", bead)

    assert answer.done and "a fresh agent was briefed" in answer.said
    fresh = host.agent(bead)
    assert fresh["session"] != first and meta(tracker, bead)["av_session"] == fresh["session"]
    assert "Half way: the parser is done." in fresh["texts"][0]


@pytest.mark.slow
def test_resume_refuses_while_another_process_works_in_the_worktree(tracker: Tracker, host: Host):
    bead = stopped(tracker, host)
    session = meta(tracker, bead)["av_session"]
    worktree = str(tracker.project / ".worktrees" / bead)
    # A codex TUI the task was handed to, or one a take runs, still writes the session there.
    host.users[worktree] = [("codex", 4242)]

    answer = step(tracker.project, "resume", bead)
    assert not answer.done and "codex (pid 4242) still runs in" in answer.said and f"in {worktree}" in answer.said
    assert "quit it there, then Resume" in answer.said

    # A Reply, which would resume the session first, is refused the same way.
    said = messages.reply(tracker.project, bead, "go on")
    assert said["done"] is False and "codex (pid 4242)" in said["said"]

    # Try again on the failed task reaches the same refusal.
    host.failed[bead] = "the model is overloaded"
    again = step(tracker.project, "try_again", bead)
    assert not again.done and "codex (pid 4242)" in again.said

    assert host.agents == {} and meta(tracker, bead)["av_session"] == session
    # With the process gone, Resume takes the session up again.
    host.users[worktree] = []
    del host.failed[bead]
    assert step(tracker.project, "resume", bead).done
    assert host.agent(bead)["session"] == session and host.agent(bead)["resumed"]


def _worktree(tracker: Tracker, bead: str) -> str:
    return str(tracker.project / ".worktrees" / bead)


def test_a_shell_or_an_editor_in_the_worktree_does_not_stop_a_resume(tracker: Tracker, host: Host):
    """A shell or an editor whose working directory is in the worktree writes no session: Resume is
    not refused for one, even a shell whose own command line would run a TUI next."""
    bead = stopped(tracker, host)
    session = meta(tracker, bead)["av_session"]
    host.users[_worktree(tracker, bead)] = [
        procs.Process("zsh", 5101, None, ("zsh", "-c", "codex resume s-1")),
        procs.Process("vim", 5102, None, ("vim", "src/main.py")),
    ]

    answer = step(tracker.project, "resume", bead)

    assert answer.done
    assert host.agent(bead)["session"] == session and host.agent(bead)["resumed"]


@pytest.mark.slow
def test_an_override_needs_the_blockers_pid_and_a_confirm_and_is_recorded(tracker: Tracker, host: Host):
    """The override verb: it records the pid it was given, beside the run, only for a confirmed press
    naming a pid that today blocks the worktree. An agent TUI named is spent by the Resume it lets
    through; naming a shell records nothing, and naming no pid or confirming nothing records nothing."""
    bead = stopped(tracker, host)
    session = meta(tracker, bead)["av_session"]
    worktree = _worktree(tracker, bead)
    host.users[worktree] = [("zsh", 4241), ("codex", 4242)]
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == ()

    # Neither confirm alone, nor a pid alone, nor naming a pid that is no blocker records anything.
    with pytest.raises(Refused):
        step(tracker.project, "override_blocker", bead, pid=4242)
    with pytest.raises(Refused):
        step(tracker.project, "override_blocker", bead, confirm=True)
    with pytest.raises(Refused):
        step(tracker.project, "override_blocker", bead, pid=4242, confirm=False)
    with pytest.raises(Refused):
        step(tracker.project, "override_blocker", bead, pid="codex", confirm=True)
    assert not step(tracker.project, "override_blocker", bead, pid=9999, confirm=True).done
    assert not step(tracker.project, "override_blocker", bead, pid=4241, confirm=True).done  # the shell
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == ()
    assert step(tracker.project, "resume", bead).done is False

    # The blocker's own pid, confirmed: recorded where the board reads it, and the refusal names it.
    said = step(tracker.project, "resume", bead).said
    assert "To start anyway, confirm overriding codex (pid 4242)" in said
    assert step(tracker.project, "override_blocker", bead, pid=4242, confirm=True).done
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == (4242,)

    # The Resume it was recorded for goes through with the TUI still there, and the record is spent.
    answer = step(tracker.project, "resume", bead)
    assert answer.done
    assert host.agent(bead)["session"] == session and host.agent(bead)["resumed"]
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == ()


@pytest.mark.slow
def test_an_override_covers_each_blocker_it_names_and_no_other(tracker: Tracker, host: Host):
    """Two agent TUIs in the worktree, one override: Resume still refuses, and the record stands until
    the second pid is named too; then the Resume goes through and spends it."""
    bead = stopped(tracker, host)
    worktree = _worktree(tracker, bead)
    host.users[worktree] = [("codex", 4242), ("claude", 4343)]

    assert step(tracker.project, "override_blocker", bead, pid=4242, confirm=True).done
    assert not step(tracker.project, "resume", bead).done
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == (4242,)

    assert step(tracker.project, "override_blocker", bead, pid=4343, confirm=True).done
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == (4242, 4343)
    assert step(tracker.project, "resume", bead).done
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == ()


def test_av_override_blocker_is_the_same_verb_the_board_runs(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, capsys):
    """`av override-blocker <bead> --pid N --confirm` records through the one service the board's
    override_blocker step runs, and a press without --confirm records nothing."""
    import av

    bead = stopped(tracker, host)
    host.users[_worktree(tracker, bead)] = [("codex", 4242)]
    argv = ["av", "override-blocker", bead, "--pid", "4242", "--repo", str(tracker.project)]

    monkeypatch.setattr("sys.argv", argv)
    with pytest.raises(SystemExit) as unconfirmed:
        av.main()
    assert unconfirmed.value.code != 0
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == ()

    monkeypatch.setattr("sys.argv", [*argv, "--confirm", "--json"])
    with pytest.raises(SystemExit) as confirmed:
        av.main()
    assert confirmed.value.code == 0
    import json

    said = json.loads(capsys.readouterr().out)["said"]
    assert "(pid 4242)" in said
    assert runs.blocker_overrides(tracker.bd.beads[bead]) == (4242,)
    assert step(tracker.project, "resume", bead).done
