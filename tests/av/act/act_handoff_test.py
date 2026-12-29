"""act/handoff.py: Copy attach command: the server lets go of the session and answers the command that takes it up
in a terminal."""


import shlex

import pytest
from act_support import _REAL_HARNESSES, Agents, Host, Tracker, meta, shown_view
from avlib import runs
from avlib import tracker as avlib_tracker
from avlib.acp import supervisor
from avlib.act import handoff
from avlib.act.landing import step
from fake_bd import is_record

pytestmark = pytest.mark.pure


def test_copy_attach_command_hands_the_session_over(tracker: Tracker, host: Host, agents: Agents):
    bead = tracker.bd.create("WAIT on the parser tests")
    assert step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
    fake = agents.fakes[bead]

    answer = step(tracker.project, "terminal", bead)

    assert answer.done, answer.said
    worktree = str(tracker.project / ".worktrees" / bead)
    # A subshell: the user's own shell never moves into the worktree, so clean-up does not find it there later.
    assert answer.said == f"(cd '{worktree}' && codex resume {session})"
    # The server's agent ended before the answer: one process writes the session at a time.
    assert "session/cancel" in fake.methods() and fake.process.ended.is_set() and not supervisor.holds(session)
    # The turn it ended was mid-run, so the hand-off is a cut one; the fake row names no {prompt} word,
    # so the command stays plain here.
    assert meta(tracker, bead)["av_terminal"] == "cut"
    assert len(fake.spawned) == 1
    view = shown_view(tracker.project, bead)
    assert view["state"] != "working" and view["label"] == "Handed to a terminal"


def test_the_attach_command_quotes_the_worktree_for_a_shell(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    odd = tracker.project / "it's here; rm -rf ~"
    odd.mkdir()
    monkeypatch.setattr(runs, "make", lambda project, bead: runs.Run(str(odd), f"task/{bead}", "main"))
    assert step(tracker.project, "start", bead).done

    answer = step(tracker.project, "terminal", bead)

    session = meta(tracker, bead)["av_session"]
    assert answer.done and shlex.split(answer.said) == ["(cd", str(odd), "&&", "codex", "resume", f"{session})"]



def test_the_attach_command_leaves_out_the_prompt_word_of_the_real_codex_row(tracker: Tracker, host: Host):
    # The real row's words, not the fake's: Copy attach carries no first prompt, so `{prompt}` is left out.
    host.rows["codex"].resume = _REAL_HARNESSES["codex"].resume
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done

    answer = step(tracker.project, "terminal", bead)

    session = meta(tracker, bead)["av_session"]
    assert answer.done and answer.said == f"(cd '{tracker.project / '.worktrees' / bead}' && codex resume {session})"



def test_a_session_id_a_shell_would_read_is_refused(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    tracker.bd.beads[bead]["metadata"]["av_session"] = "s-1; rm -rf ~"
    host.end_all()

    answer = step(tracker.project, "terminal", bead)

    assert not answer.done and "not one a shell can be given" in answer.said and "rm -rf" not in answer.said
    assert "av_terminal" not in meta(tracker, bead)



def test_clipboard_refusal_leaves_agent_held(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    run = avlib_tracker.run
    # bd will not record the hand-off, the write the panel's copy stands on.
    monkeypatch.setattr(avlib_tracker, "run",
                        lambda project, argv: (1, "database is locked") if is_record(argv) else run(project, argv))

    answer = step(tracker.project, "terminal", bead)

    # Nothing was copied, the agent is still held, and no command comes back: pasting it would open
    # a second writer on a session the server still holds.
    assert not answer.done and "still held" in answer.said
    assert "codex resume" not in answer.said
    assert supervisor.holds(session) and "av_terminal" not in meta(tracker, bead)


def test_reclaim_forgets_an_aged_hand_off(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    assert step(tracker.project, "terminal", bead).done
    tracker.bd.beads[bead]["metadata"]["av_handoff_at"] = "2020-01-02T03:04:05+00:00"

    answer = step(tracker.project, "take_back", bead)

    # The command no terminal took up is let go: the board holds the task again, with no hand-off.
    assert answer.done and "reclaimed" in answer.said
    assert "av_terminal" not in meta(tracker, bead) and "av_handoff_at" not in meta(tracker, bead)


def test_a_reclaim_of_a_fresh_hand_off_is_refused(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    assert step(tracker.project, "terminal", bead).done

    answer = step(tracker.project, "take_back", bead)

    # A terminal may still be about to paste the command it copied: the hand-off stays.
    assert not answer.done and "not old enough" in answer.said
    assert meta(tracker, bead)["av_terminal"] in ("copied", "cut")


def test_copy_attach_command_again_answers_the_same_command(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    first = step(tracker.project, "terminal", bead)

    again = step(tracker.project, "terminal", bead)

    assert first.done and again.done and again.said == first.said and host.agents == {}
    assert meta(tracker, bead)["av_terminal"] == "copied"



def test_open_emits_attach_link_after_handing_off(tracker: Tracker, host: Host, agents: Agents,
                                                  monkeypatch: pytest.MonkeyPatch):
    """Open during a turn: the server's agent is released and the hand-off recorded before the link is
    answered, so the terminal the link opens is the only writer; a second Open answers the same link."""
    from attach_support import IDENTITY
    from avlib import attach

    monkeypatch.setattr(attach, "identity", lambda: IDENTITY)
    bead = tracker.bd.create("WAIT on the parser tests")
    assert step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
    fake = agents.fakes[bead]

    answer = step(tracker.project, "open", bead)

    assert answer.done, answer.said
    worktree = str(tracker.project / ".worktrees" / bead)
    # The turn cut, so the link carries the fixed continue word, as the copied command carries its sentence.
    assert answer.said == (
        f"av-attach://open?v=1&machine={IDENTITY.machine}&host={IDENTITY.host}&user={IDENTITY.user}"
        f"&cwd={worktree.replace(' ', '%20')}&harness=codex&session={session}&prompt=continue")
    asked = attach.parse(answer.said)
    assert isinstance(asked, attach.Attach) and (asked.cwd, asked.harness, asked.session, asked.prompt) == (
        worktree, "codex", session, "continue"), asked
    # One writer: the agent ended before the answer and the hand-off is on record.
    assert fake.process.ended.is_set() and not supervisor.holds(session)
    assert meta(tracker, bead)["av_terminal"] == "cut"
    assert shown_view(tracker.project, bead)["label"] == "Handed to a terminal"

    again = step(tracker.project, "open", bead)
    assert again.done and again.said == answer.said and host.agents == {}


def test_open_refuses_without_a_link_when_the_hand_off_cannot_be_recorded(
        tracker: Tracker, host: Host, agents: Agents, monkeypatch: pytest.MonkeyPatch):
    """Record refused, agent still held: Open answers no link at all, since launching it would open a
    second writer on a session this server still holds."""
    from attach_support import IDENTITY
    from avlib import attach

    monkeypatch.setattr(attach, "identity", lambda: IDENTITY)
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    run = avlib_tracker.run
    monkeypatch.setattr(avlib_tracker, "run",
                        lambda project, argv: (1, "database is locked") if is_record(argv) else run(project, argv))

    answer = step(tracker.project, "open", bead)

    assert not answer.done and "still held" in answer.said
    assert "av-attach://" not in answer.said and "codex resume" not in answer.said
    assert supervisor.holds(session) and "av_terminal" not in meta(tracker, bead)


def test_open_refuses_without_a_link_when_its_agent_cannot_be_released(
        tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    """Release refused, agent still held: the hand-off just recorded is forgotten again and Open
    answers no link, since launching it would open a second writer on a session this server holds.
    Copy attach answers the by-hand command in this branch; Open must not."""
    from attach_support import IDENTITY
    from avlib import attach

    monkeypatch.setattr(attach, "identity", lambda: IDENTITY)
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    monkeypatch.setattr(supervisor, "release", lambda held: supervisor.Refusal("the agent did not end"))

    answer = step(tracker.project, "open", bead)

    assert not answer.done and "was not released" in answer.said and "did not end" in answer.said
    assert "av-attach://" not in answer.said and "codex resume" not in answer.said
    # Written, then forgotten: no marker or hand-off time survives the refused release.
    assert "av_terminal" not in meta(tracker, bead) and "av_handoff_at" not in meta(tracker, bead)
    assert supervisor.holds(session)


def test_copy_reference_only_works_for_the_confirmed_run(tracker, host, agents):
    project = tracker.project
    bead = tracker.bd.create("WAIT on tests")
    assert step(project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    plan = handoff.clipboard(project, bead, "prepare")
    ticket = shlex.split(plan["said"])[-1]
    assert supervisor.holds(session)
    assert handoff.pasted_command(project, bead, ticket) is None
    assert handoff.clipboard(project, bead, plan["confirm"])["done"]
    assert not supervisor.holds(session)
    ready = handoff.pasted_command(project, bead, ticket)
    assert ready and session in ready[1]
    assert handoff.clipboard(project, bead, "prepare")["said"] == plan["said"]
    with pytest.raises(handoff.Refused):
        handoff.clipboard(project, bead, plan["confirm"])
    tracker.bd.beads[bead]["metadata"]["av_session"] = "replacement"
    assert handoff.pasted_command(project, bead, ticket) is None


def test_stale_confirmation_and_failed_release_cannot_enable_paste(tracker, host, agents, monkeypatch):
    project = tracker.project
    bead = tracker.bd.create("WAIT on tests")
    assert step(project, "start", bead).done
    first = handoff.clipboard(project, bead, "prepare")
    next_copy = handoff.clipboard(project, bead, "prepare")
    with pytest.raises(handoff.Refused):
        handoff.clipboard(project, bead, first["confirm"])
    session = meta(tracker, bead)["av_session"]
    owner = supervisor.holding(session)
    monkeypatch.setattr(owner, "end", lambda: 123)
    answer = handoff.clipboard(project, bead, next_copy["confirm"])
    assert not answer["done"] and supervisor.holds(session)
    assert "av_terminal" not in meta(tracker, bead)
    assert handoff.pasted_command(project, bead, shlex.split(next_copy["said"])[-1]) is None


def test_attach_checks_ownership_and_excludes_a_second_paste(tracker, host, agents, monkeypatch):
    import av

    project = tracker.project
    bead = tracker.bd.create("one task")
    assert step(project, "start", bead).done
    plan = handoff.clipboard(project, bead, "prepare")
    assert handoff.clipboard(project, bead, plan["confirm"])["done"]
    monkeypatch.chdir(project)
    monkeypatch.setattr(av.sys, "argv", shlex.split(plan["said"]))
    monkeypatch.setattr(av, "api_get", lambda path: {bead: {"status": "working"}})
    with pytest.raises(SystemExit) as refusal:
        av.main()
    assert refusal.value.code == 1
    def watcher_tick(path):
        tracker.bd.beads[bead]["metadata"]["av_terminal"] = "attached"
        return {}

    monkeypatch.setattr(av, "api_get", watcher_tick)

    def launch(argv):
        tracker.bd.beads[bead]["metadata"]["av_terminal"] = "copied"
        with pytest.raises(SystemExit) as busy:
            av.main()
        assert busy.value.code == 1
        assert meta(tracker, bead)["av_session"] in argv[-1]
        return 0

    monkeypatch.setattr(av.subprocess, "call", launch)
    with pytest.raises(SystemExit) as attached:
        av.main()
    assert attached.value.code == 0


def test_resume_cannot_start_after_paste_claims_the_worktree(tracker, host, agents, monkeypatch):
    import av

    project = tracker.project
    bead = tracker.bd.create("one task")
    assert step(project, "start", bead).done
    plan = handoff.clipboard(project, bead, "prepare")
    assert handoff.clipboard(project, bead, plan["confirm"])["done"]
    monkeypatch.chdir(project)
    monkeypatch.setattr(av.sys, "argv", shlex.split(plan["said"]))
    monkeypatch.setattr(av, "api_get", lambda path: supervisor.held(project))

    def launch(argv):
        # Resume's earlier process listing saw an empty worktree.
        answer = step(project, "resume", bead)
        assert not answer.done and "terminal" in answer.said
        return 0

    monkeypatch.setattr(av.subprocess, "call", launch)
    with pytest.raises(SystemExit) as attached:
        av.main()
    assert attached.value.code == 0
    assert step(project, "resume", bead).done


def test_confirmation_refuses_another_writer(tracker, host, agents):
    project = tracker.project
    bead = tracker.bd.create("one task")
    assert step(project, "start", bead).done
    plan = handoff.clipboard(project, bead, "prepare")
    host.users[str(project / ".worktrees" / bead)] = [("codex", 99999)]
    with pytest.raises(handoff.Refused, match="another"):
        handoff.clipboard(project, bead, plan["confirm"])
    assert supervisor.holds(meta(tracker, bead)["av_session"])
    assert "av_terminal" not in meta(tracker, bead)
