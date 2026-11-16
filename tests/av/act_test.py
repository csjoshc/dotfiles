"""act.py: the one call each board step runs, on a tracker in memory (fake_bd.py).

The runner is replaced, as the board's `_bd` and the pulls' `_gh` are, so no `bd` starts: the `pure`
marker fails a test that starts a process. FakeBd raises on a bead it does not hold, so a call that
reached it with anything but a held id fails the test by itself.
"""

import copy
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from avlib import act, board

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_bd import FakeBd  # noqa: E402

pytestmark = pytest.mark.pure

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class Tracker:
    """A tracker in a project, and every call the runner got: (project, argv)."""

    def __init__(self, project: Path) -> None:
        self.project, self.bd = project, FakeBd(NOW)
        self.calls: list[tuple[Path, list[str]]] = []
        self.says = ""  # what bd prints with a refusal

    def run(self, project: Path, argv: list[str]) -> tuple[int, str]:
        self.calls.append((project, argv))
        status = self.bd.run(argv)
        return status, self.says if status else f"did {argv[1]}"


@pytest.fixture()
def tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tracker:
    made = Tracker(tmp_path)
    monkeypatch.setattr(board, "_bd", lambda project, *args: made.bd.answer(project, *args))
    monkeypatch.setattr(act, "_bd", made.run)
    return made


def test_each_verb_runs_its_one_fixed_call_on_the_bead(tracker: Tracker):
    bead = tracker.bd.create("one task")
    # In an order bd takes each in. The calls are the recording's (fake_bd.SCRIPT), written out here.
    expected = {
        "claim": ["bd", "update", bead, "--claim"],
        "unclaim": ["bd", "unclaim", bead],
        "close": ["bd", "close", bead, "--reason", "Closed from the board"],
        "reopen": ["bd", "reopen", bead],
    }
    statuses = []
    for verb in expected:
        answer = act.step(tracker.project, verb, bead)
        assert (answer.done, answer.said) == (True, f"did {expected[verb][1]}")
        statuses.append(tracker.bd.beads[bead]["status"])
    assert tracker.calls == [(tracker.project, argv) for argv in expected.values()]
    assert statuses == ["in_progress", "open", "closed", "open"]
    # The table holds these four and no other.
    assert sorted(act.CLIENT["verbs"]) == sorted(expected)


@pytest.mark.parametrize("verb", ["merge", "note", "prune", "", "Claim", "claim ", None, 5, ["claim"]])
def test_a_verb_outside_the_four_runs_nothing(tracker: Tracker, verb):
    bead = tracker.bd.create("one task")
    before = copy.deepcopy(tracker.bd.beads)
    with pytest.raises(act.Refused):
        act.step(tracker.project, verb, bead)
    assert tracker.calls == [] and tracker.bd.beads == before


@pytest.mark.parametrize(
    "named",
    [
        "t-1",  # a prefix of the held id, which the real bd would resolve to it
        "t-11",
        "t-10 --force",
        " t-10",
        "t-10\n",
        "--force",
        "-h",
        "",
        None,
        10,
        ["t-10"],
    ],
)
def test_a_bead_the_tracker_does_not_hold_runs_nothing(tracker: Tracker, named):
    tracker.bd.beads["t-10"] = {"_type": "issue", "id": "t-10", "status": "open", "dependencies": []}
    # What is not an issue is no bead to act on, whatever id it has.
    tracker.bd.beads["t-m"] = {"_type": "memory", "id": "t-m", "dependencies": []}
    before = copy.deepcopy(tracker.bd.beads)
    for bead in (named, "t-m"):
        for verb in ("claim", "close", "unclaim", "reopen"):
            with pytest.raises(act.Refused):
                act.step(tracker.project, verb, bead)
    assert tracker.calls == [] and tracker.bd.beads == before
    # The held id itself is taken.
    assert act.step(tracker.project, "claim", "t-10").done


def test_a_tracker_that_cannot_be_read_runs_nothing(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    for answer in (None, "not json\n", '["a list"]\n'):
        monkeypatch.setattr(board, "_bd", lambda project, *args, answer=answer: answer)
        with pytest.raises(act.Refused):
            act.step(tracker.project, "claim", bead)
    assert tracker.calls == []


def test_a_call_bd_refuses_answers_with_what_bd_said(tracker: Tracker):
    names = tracker.bd.scaffold()
    tracker.says = "cannot close t-1: 2 open children <b>"
    before = copy.deepcopy(tracker.bd.beads)
    answer = act.step(tracker.project, "close", names["epic"])
    assert (answer.done, answer.said) == (False, "cannot close t-1: 2 open children <b>")
    assert tracker.calls == [(tracker.project, ["bd", "close", names["epic"], "--reason", "Closed from the board"])]
    assert tracker.bd.beads == before
    # A bd that refuses and prints nothing still gets words, and a long answer is cut.
    tracker.says = ""
    assert act.step(tracker.project, "close", names["epic"]).said == "bd refused and said nothing"
    tracker.says = "x" * 5000
    assert len(act.step(tracker.project, "close", names["epic"]).said) == act.SAID_CAP


def test_a_bd_that_is_missing_or_times_out_is_an_answer(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")

    def missing(project: Path, argv: list[str]) -> tuple[int, str]:
        raise FileNotFoundError(2, "No such file or directory", "bd")

    def slow(project: Path, argv: list[str]) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(argv, act.TIMEOUT)

    monkeypatch.setattr(act, "_bd", missing)
    answer = act.step(tracker.project, "claim", bead)
    assert not answer.done and "bd could not be started" in answer.said
    monkeypatch.setattr(act, "_bd", slow)
    answer = act.step(tracker.project, "claim", bead)
    assert (answer.done, answer.said) == (False, f"bd did not answer within {act.TIMEOUT} seconds")
    assert tracker.bd.beads[bead]["status"] == "open"
