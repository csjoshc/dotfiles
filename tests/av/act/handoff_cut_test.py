"""act/handoff.py: a Copy attach command that cuts a turn answers the command that continues it, and
marks the hand-off `cut`; any other answers the plain resume command and marks `copied`."""


import pytest
from act_support import Agents, Host, Tracker, meta
from avlib import acp, act

pytestmark = pytest.mark.pure

CONTINUE = "Continue where you left off."


@pytest.fixture()
def resume(host: Host) -> None:
    """The fake codex row takes the installed table's resume command, so the command a cut hand-off
    answers is the one the real row builds."""
    host.rows["codex"].resume = acp.harnesses.HARNESSES["codex"].resume


def test_a_hand_off_that_cuts_a_turn_copies_a_command_that_continues_it(tracker: Tracker, resume, agents: Agents):
    bead = tracker.bd.create("WAIT on the parser tests")
    assert act.step(tracker.project, "start", bead).done
    agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
    session = meta(tracker, bead)["av_session"]

    answer = act.step(tracker.project, "terminal", bead)

    worktree = str(tracker.project / ".worktrees" / bead)
    assert answer.done and answer.said == f"(cd '{worktree}' && codex resume {session} '{CONTINUE}')"
    assert meta(tracker, bead)["av_terminal"] == "cut"


# def test_a_hand_off_during_a_permission_request_counts_as_a_cut_turn(tracker: Tracker, resume, agents: Agents):
#     bead = tracker.bd.create("ASK whether the build folder may go")
#     assert act.step(tracker.project, "start", bead).done
#     agents.waiting(bead)
#     session = meta(tracker, bead)["av_session"]
#
#     answer = act.step(tracker.project, "terminal", bead)
#
#     worktree = str(tracker.project / ".worktrees" / bead)
#     assert answer.done and answer.said == f"(cd '{worktree}' && codex resume {session} '{CONTINUE}')"
#     assert meta(tracker, bead)["av_terminal"] == "cut"


# def test_a_hand_off_between_turns_copies_the_plain_command(tracker: Tracker, resume, agents: Agents):
#     # red-first: exempt a preservation check: an uncut hand-off's plain command and `copied` marker
#     # are what the change keeps, so it passes before and after.
#     bead = tracker.bd.create("one task")
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the turn ends", lambda: agents.status(bead).get("status") == "idle")
#     session = meta(tracker, bead)["av_session"]
#
#     answer = act.step(tracker.project, "terminal", bead)
#
#     worktree = str(tracker.project / ".worktrees" / bead)
#     assert answer.done and answer.said == f"(cd '{worktree}' && codex resume {session})"
#     assert meta(tracker, bead)["av_terminal"] == "copied"
#
#     stopped = tracker.bd.create("another task")
#     assert act.step(tracker.project, "start", stopped).done
#     agents.until("its turn ends", lambda: agents.status(stopped).get("status") == "idle")
#     assert act.step(tracker.project, "stop", stopped).done
#
#     answer = act.step(tracker.project, "terminal", stopped)
#
#     session = meta(tracker, stopped)["av_session"]
#     worktree = str(tracker.project / ".worktrees" / stopped)
#     assert answer.done and answer.said == f"(cd '{worktree}' && codex resume {session})"
#     assert meta(tracker, stopped)["av_terminal"] == "copied"


# def test_a_cut_hand_off_answers_the_same_command_again(tracker: Tracker, resume, agents: Agents,
#                                                       monkeypatch: pytest.MonkeyPatch):
#     bead = tracker.bd.create("WAIT on the parser tests")
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
#     first = act.step(tracker.project, "terminal", bead)
#     assert first.done
#
#     written = []
#     real = avlib_tracker.run
#
#     def spy(project, argv):
#         if is_record(argv):
#             written.append(argv)
#         return real(project, argv)
#
#     monkeypatch.setattr(avlib_tracker, "run", spy)
#
#     again = act.step(tracker.project, "terminal", bead)
#
#     assert again.done and again.said == first.said and CONTINUE in again.said
#     assert not [argv for argv in written if argv[:3] == ["bd", "update", bead]]


# def test_a_row_with_no_prompt_word_keeps_its_command(tracker: Tracker, host: Host, agents: Agents):
#     host.rows["g-omp"].resume = ("omp", "resume", "{session}")
#     bead = tracker.bd.create("WAIT on the parser tests", metadata={"av_harness": "g-omp"})
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
#     session = meta(tracker, bead)["av_session"]
#
#     answer = act.step(tracker.project, "terminal", bead)
#
#     worktree = str(tracker.project / ".worktrees" / bead)
#     assert answer.done and answer.said == f"(cd '{worktree}' && omp resume {session})"
#     assert meta(tracker, bead)["av_terminal"] == "cut"


# def test_the_continue_prompt_is_one_shell_word(tracker: Tracker, resume, agents: Agents):
#     bead = tracker.bd.create("WAIT on the parser tests")
#     assert act.step(tracker.project, "start", bead).done
#     agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
#     session = meta(tracker, bead)["av_session"]
#
#     answer = act.step(tracker.project, "terminal", bead)
#
#     assert answer.done and shlex.split(answer.said)[-2:] == [session, CONTINUE + ")"]
