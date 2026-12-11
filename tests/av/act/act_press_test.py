"""act/press.py: what every press shares: bd's own words as the answer, a bd that is missing or out of time as an
answer too, and a press refused, with the state named, when the task's state does not offer it."""

import copy
import subprocess
from pathlib import Path

import pytest
from act_support import Host, Tracker
from avlib.act import press
from avlib.act.landing import step
from fake_bd import answer_writes

pytestmark = pytest.mark.pure


def test_a_call_bd_refuses_answers_with_what_bd_said(tracker: Tracker):
    names = tracker.bd.scaffold()
    tracker.says = "cannot close t-1: 2 open children <b>"
    before = copy.deepcopy(tracker.bd.beads)
    answer = step(tracker.project, "close", names["epic"])
    assert (answer.done, answer.said) == (False, "cannot close t-1: 2 open children <b>")
    assert tracker.calls == [(tracker.project, ["bd", "close", names["epic"], "--reason", "Closed from the board"])]
    assert tracker.bd.beads == before
    # A bd that refuses and prints nothing still gets words, and a long answer is cut.
    tracker.says = ""
    assert step(tracker.project, "close", names["epic"]).said == "bd refused and said nothing"
    tracker.says = "x" * 5000
    assert len(step(tracker.project, "close", names["epic"]).said) == press.SAID_CAP


def test_a_bd_that_is_missing_or_times_out_is_an_answer(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    bead = tracker.bd.create("one task")

    def missing(project: Path, argv: list[str]) -> tuple[int, str]:
        raise FileNotFoundError(2, "No such file or directory", "bd")

    def slow(project: Path, argv: list[str]) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(argv, press.TIMEOUT)

    answer_writes(monkeypatch, missing)
    answer = step(tracker.project, "close", bead)
    assert not answer.done and "bd could not be started" in answer.said
    answer_writes(monkeypatch, slow)
    answer = step(tracker.project, "close", bead)
    assert (answer.done, answer.said) == (False, f"bd did not answer within {press.TIMEOUT} seconds")
    assert tracker.bd.beads[bead]["status"] == "open"



def test_a_press_outside_the_tasks_state_runs_nothing_and_names_the_state(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert step(tracker.project, "start", bead).done
    before, worktrees, agents = copy.deepcopy(tracker.bd.beads), dict(host.worktrees), copy.deepcopy(list(host.agents))
    calls = len(tracker.calls)
    for verb, named in (("start", "Start"), ("resume", "Resume"), ("reopen", "Reopen"), ("try_again", "Try again")):
        with pytest.raises(press.Refused, match=f"^{bead} is Working now; {named} is not one of its actions$"):
            step(tracker.project, verb, bead)
    # A Ready task is not stopped, and a closed one is not cancelled.
    ready = tracker.bd.create("not started")
    with pytest.raises(press.Refused, match="is Ready now; Stop is not one of its actions"):
        step(tracker.project, "stop", ready)
    assert tracker.bd.run(f'bd close {ready} --reason "done"') == 0
    with pytest.raises(press.Refused, match="is Done now; Cancel is not one of its actions"):
        step(tracker.project, "cancel", ready)
    assert tracker.bd.beads[bead] == before[bead] and len(tracker.calls) == calls
    assert host.worktrees == worktrees and list(host.agents) == agents and host.ran == []

