"""act/sent.py: the kept file behind `keep` and `last` — the text Try again sends again, and a failed
turn's cause, so a restarted server still shows the failure and Try again resends the message — and
`status`, the listener that writes the cause and removes the file when a turn ends. The agents run in
this process over fakes (fake_acp.py), except the preservation check, which keeps the in-memory host.
"""

import json
from pathlib import Path

from act_support import Agents, Host, Tracker, shown
from avlib import acp, act, board, runs
from fake_acp import FakeAgent


def _restarted() -> None:
    """The server restarted: its agents and what act kept of them in memory are gone; the kept file stays."""
    acp.end_all(0.5)
    act.lifecycle._TOUCHED.clear()
    act.lifecycle._CANCELLED.clear()


def _kept(project: Path, bead: str) -> dict:
    return json.loads(board.task_kept(project, bead).read_text())


def test_try_again_after_a_restart_sends_the_message_that_failed(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("FAIL the turn")
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]
    agents.until("the turn failed", lambda: agents.status(bead).get("status") == "failed")
    [brief] = fake.prompts()
    agents.until(
        "the failure is kept",
        lambda: _kept(tracker.project, bead).get("failed") == "the model is overloaded",
    )

    _restarted()

    # The kept file is what the board shows the failure from: Failed with its cause, Try again offered.
    assert agents.status(bead) == {} and _kept(tracker.project, bead) == {
        "text": brief,
        "failed": "the model is overloaded",
    }
    board.refresh(tracker.project)
    assert shown(tracker.project, bead) == "failed"

    assert act.step(tracker.project, "try_again", bead).done

    agents.until("the retried turn ran", lambda: len(fake.prompts()) == 2)
    # The message that failed is sent once more, not the resume text.
    assert fake.prompts() == [brief, brief] and act.RESUME_TEXT not in fake.prompts()


def test_try_again_after_a_restart_starts_with_the_kept_brief(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("one task")
    fake = agents.fakes[bead] = FakeAgent(session=f"sess-{bead}", needs_login=True)
    answer = act.step(tracker.project, "start", bead)
    assert not answer.done and "did not start" in answer.said
    agents.until("the failure is kept", lambda: "Sign in to codex" in _kept(tracker.project, bead).get("failed", ""))

    _restarted()
    fake.needs_login = False
    # What the file kept is what is sent: marked here, so a brief written again from the task would not pass.
    act.sent.keep(tracker.project, bead, "the brief kept on disk")

    assert act.step(tracker.project, "try_again", bead).done

    agents.until("the new agent's turn ends", lambda: agents.status(bead).get("status") == "idle")
    assert fake.prompts() == ["the brief kept on disk"]


def test_a_turn_that_ends_clears_the_kept_message(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("WAIT the turn")
    kept = board.task_kept(tracker.project, bead)
    assert act.step(tracker.project, "start", bead).done
    fake = agents.fakes[bead]

    # While the brief's turn runs the file holds it; when the turn ends idle the file is removed.
    agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
    agents.until("the kept file holds the brief", lambda: _kept(tracker.project, bead).get("text"))
    fake.release()

    agents.until("the brief's turn ended", lambda: agents.status(bead).get("status") == "idle")
    agents.until("the kept file is gone", lambda: not kept.exists())
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    # Nothing left to retry: the task shows what it did before, never Failed, and no file comes back.
    assert act.step(tracker.project, "stop", bead).done
    agents.until("the task has no agent", lambda: agents.status(bead) == {})
    assert shown(tracker.project, bead) == "stopped" and not kept.exists()


def test_an_unrecorded_start_keeps_no_failure(tracker: Tracker, host: Host, monkeypatch):
    def refuses_the_session(cwd: Path, argv: list, timeout: float) -> tuple[int, str]:
        if any(word.startswith("av_session=") for word in argv):
            return 1, "Error: database is locked"
        return tracker.bd.run(argv), ""

    monkeypatch.setattr(runs, "_run", refuses_the_session)
    bead = tracker.bd.create("one task")

    answer = act.step(tracker.project, "start", bead)

    assert not answer.done and "bd would not record its session" in answer.said
    # The server's memory cleared, as by a restart: the kept file holds a text but no cause, so the
    # task shows Stopped as before, not Failed.
    host.end_all()
    board.refresh(tracker.project)
    assert shown(tracker.project, bead) == "stopped"
    kept = board.task_kept(tracker.project, bead)
    assert kept.exists() and not _kept(tracker.project, bead)["failed"]
