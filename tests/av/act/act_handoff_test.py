"""act/handoff.py: Copy attach command: the server lets go of the session and answers the command that takes it up
in a terminal."""


import shlex

import pytest
from act_support import _REAL_HARNESSES, Agents, Host, Tracker, meta, shown_view
from avlib import runs
from avlib import tracker as avlib_tracker
from avlib.acp import supervisor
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

