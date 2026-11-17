"""act.py: the one call each board step runs, on a tracker in memory (fake_bd.py).

The runner is replaced, as the board's `_bd` and the pulls' `_gh` are, so no `bd` starts: the `pure`
marker fails a test that starts a process. FakeBd raises on a bead it does not hold, so a call that
reached it with anything but a held id fails the test by itself.
"""

import copy
import json
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest
from avlib import act, board, pulls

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


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# The calls a confirmed merge of pull 7 into main makes, written out: the fetch of its base and its head
# into no local branch, whether the head contains the base, and the one merge call, for that number and
# the head commit that was checked.
FETCH = ["git", "fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main", "refs/pull/7/head"]
CONTAINS = ["git", "merge-base", "--is-ancestor", "refs/remotes/origin/main", HEAD]
MERGE_CALL = ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", HEAD]


class Repo:
    """A project whose tracker holds one task tracking pull 7, with gh and git as act reaches them: the
    read of a pull (pulls._view) and the runner (act._run). `calls` is every call the runner got, as
    (project, argv, timeout); `reads` the numbers gh was asked to show. A test changes `pull`, or what
    a call of `outcomes` answers: an (exit status, printed) pair, or an exception to raise. The dialog
    the owner is asked in is replaced too (act._ask): `asked` is every (argv, timeout) it got, `dialog`
    what it answers, Merge unless a test says otherwise, and `order` the program of each call and "ask"
    for the dialog, in the order they were made."""

    def __init__(self, tracker: Tracker) -> None:
        self.project, self.bd = tracker.project, tracker.bd
        self.task = self.bd.create("one task", external_ref="gh-7")
        self.pull: dict | None = {
            "number": 7,
            "title": "Add the thing",
            "state": "OPEN",
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "baseRefName": "main",
            "headRefOid": HEAD,
            "url": "https://github.com/o/r/pull/7",
        }
        self.outcomes: dict[str, object] = {"fetch": (0, ""), "merge-base": (0, ""), "merge": (0, "merged it\n")}
        self.calls: list[tuple[Path, list[str], float]] = []
        self.reads: list[int] = []
        self.dialog: object = (0, "Merge\n")
        self.asked: list[tuple[list[str], float]] = []
        self.order: list[str] = []

    def view(self, project: Path, number: int) -> str | None:
        self.reads.append(number)
        return json.dumps(self.pull) if self.pull else None

    def run(self, project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append((project, argv, timeout))
        self.order.append(argv[0])
        return self._answered(self.outcomes[argv[2] if argv[0] == "gh" else argv[1]])

    def ask(self, argv: list[str], timeout: float) -> tuple[int, str]:
        self.asked.append((argv, timeout))
        self.order.append("ask")
        return self._answered(self.dialog)

    @staticmethod
    def _answered(outcome: object) -> tuple[int, str]:
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, tuple)
        return outcome

    def merges(self) -> list[list[str]]:
        return [argv for _, argv, _ in self.calls if argv[0] == "gh"]


@pytest.fixture()
def repo(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> Repo:
    made = Repo(tracker)
    # contract: av/avlib/pulls.py, _view(project, number) -> str | None: what `gh pr view` printed.
    monkeypatch.setattr(pulls, "_view", made.view)
    # contract: av/avlib/act.py, _run(project, argv, timeout) -> (exit status, what the call printed).
    monkeypatch.setattr(act, "_run", made.run)
    # contract: av/avlib/act.py, _ask(argv, timeout) -> (exit status, what the dialog's script printed).
    monkeypatch.setattr(act, "_ask", made.ask)
    return made


def test_the_pull_a_task_tracks_is_read_from_gh(repo: Repo):
    assert act.pull_of(repo.project, repo.task) == {
        "repo": "o/r",
        "base": "main",
        "number": 7,
        "title": "Add the thing",
        "state": "open",
        "mergeable": "MERGEABLE",
        "head": HEAD,
    }
    assert repo.reads == [7] and repo.calls == []
    # A pull gh cannot read is said, and so is a task that tracks none; neither runs anything.
    repo.pull = None
    with pytest.raises(act.Refused, match="gh could not read pull request #7"):
        act.pull_of(repo.project, repo.task)
    plain = repo.bd.create("no pull")
    with pytest.raises(act.Refused, match="tracks no pull request"):
        act.pull_of(repo.project, plain)
    with pytest.raises(act.Refused, match="holds no such bead"):
        act.pull_of(repo.project, repo.task[:-1])
    assert repo.reads == [7, 7] and repo.calls == []


def test_a_confirmed_merge_runs_the_one_merge_call_for_the_shown_number(repo: Repo):
    answer = act.merge(repo.project, repo.task, 7)
    assert (answer.done, answer.said) == (True, "merged it")
    # In the project, each under a timeout, the merge call last and once.
    assert repo.calls == [(repo.project, FETCH, 30), (repo.project, CONTAINS, 15), (repo.project, MERGE_CALL, 60)]
    assert repo.reads == [7]
    # The tracker is left as it is: the board's next refresh closes the task.
    assert repo.bd.beads[repo.task]["status"] == "open"
    # A gh that merges and prints nothing still gets words.
    repo.outcomes["merge"] = (0, "")
    assert act.merge(repo.project, repo.task, 7).said == "Merged pull request #7"


def test_a_task_that_now_tracks_another_pull_merges_nothing(repo: Repo):
    # The panel showed 7; the ref was moved to 8 before Confirm.
    repo.bd.beads[repo.task]["external_ref"] = "gh-8"
    answer = act.merge(repo.project, repo.task, 7)
    assert not answer.done and "the task now tracks another pull request, #8" in answer.said
    assert repo.calls == [] and repo.reads == []


@pytest.mark.parametrize(
    ("changed", "contains", "named"),
    [
        ({"state": "CLOSED"}, 0, "pull request #7 is closed"),
        ({"state": "MERGED"}, 0, "pull request #7 is merged"),
        ({"isDraft": True}, 0, "pull request #7 is a draft"),
        ({"mergeable": "CONFLICTING"}, 0, "GitHub says pull request #7 is not mergeable (conflicting)"),
        ({"mergeable": "UNKNOWN"}, 0, "GitHub has not yet said whether pull request #7 can merge; try again"),
        ({}, 1, "pull request #7 does not contain its base, main"),
    ],
)
def test_a_check_that_fails_at_confirm_merges_nothing_and_is_named(repo: Repo, changed, contains, named):
    assert repo.pull is not None
    repo.pull.update(changed)
    repo.outcomes["merge-base"] = (contains, "")
    answer = act.merge(repo.project, repo.task, 7)
    assert not answer.done and answer.said.startswith("Nothing merged: ") and named in answer.said
    assert repo.merges() == []
    # What gh already answered stops it before git is asked anything.
    assert repo.calls == ([(repo.project, FETCH, 30), (repo.project, CONTAINS, 15)] if contains else [])


@pytest.mark.parametrize(
    ("call", "outcome", "named"),
    [
        ("fetch", (128, "fatal: could not read from remote <b>\n"), "the fetch of main and pull request #7 failed: fatal: could not read from remote <b>"),
        ("fetch", subprocess.TimeoutExpired(["git"], 30), "git did not answer within 30 seconds"),
        ("fetch", FileNotFoundError(2, "No such file or directory", "git"), "git could not be started"),
        ("merge-base", (128, "fatal: Not a valid commit name\n"), "git could not compare pull request #7 with main: fatal: Not a valid commit name"),
        ("merge-base", subprocess.TimeoutExpired(["git"], 15), "git did not answer within 15 seconds"),
        ("pull", None, "gh could not read pull request #7"),
    ],
)
def test_a_check_that_cannot_be_made_merges_nothing(repo: Repo, call, outcome, named):
    if call == "pull":
        repo.pull = None
    else:
        repo.outcomes[call] = outcome
    answer = act.merge(repo.project, repo.task, 7)
    assert not answer.done and answer.said.startswith("Nothing merged: ") and named in answer.said
    assert "could not be checked" in answer.said
    assert repo.merges() == []


def test_a_merge_gh_refuses_or_that_times_out_answers_with_ghs_error(repo: Repo):
    words = "X Pull request #7 is not mergeable: the base branch policy prohibits the merge. <b>"
    repo.outcomes["merge"] = (1, words + "\n")
    answer = act.merge(repo.project, repo.task, 7)
    assert (answer.done, answer.said) == (False, f"Not merged. gh said: {words}")
    assert repo.merges() == [MERGE_CALL]
    # A long answer is cut, and a gh that refuses and prints nothing still gets words.
    repo.outcomes["merge"] = (1, "x" * 5000)
    assert len(act.merge(repo.project, repo.task, 7).said) == len("Not merged. gh said: ") + act.SAID_CAP
    repo.outcomes["merge"] = (1, "")
    assert act.merge(repo.project, repo.task, 7).said == "Not merged. gh said: nothing"
    repo.outcomes["merge"] = FileNotFoundError(2, "No such file or directory", "gh")
    answer = act.merge(repo.project, repo.task, 7)
    assert not answer.done and answer.said.startswith("Not merged. gh could not be started")
    # Out of time, gh may have merged it or not: the answer does not claim either.
    repo.outcomes["merge"] = subprocess.TimeoutExpired(["gh"], 60)
    answer = act.merge(repo.project, repo.task, 7)
    assert not answer.done and "gh did not answer within 60 seconds" in answer.said
    assert "not known whether pull request #7 merged" in answer.said
    # Each try made the one call, and never a second.
    assert repo.merges() == [MERGE_CALL] * 5


@pytest.mark.parametrize(
    ("bead", "number"),
    [
        ("t-", 7),  # part of the held id
        ("--admin", 7),
        ("", 7),
        (None, 7),
        (["t-1"], 7),
        ("plain", 7),  # held, and tracks no pull
        ("memory", 7),  # not an issue
        ("task", 0),
        ("task", -7),
        ("task", "7"),
        ("task", 7.0),
        ("task", True),
        ("task", None),
        ("task", [7]),
        ("task", "7 --admin"),
    ],
)
def test_a_merge_for_a_bead_or_number_that_is_not_valid_runs_nothing(repo: Repo, bead, number):
    plain = repo.bd.create("no pull")
    repo.bd.beads["t-m"] = {"_type": "memory", "id": "t-m", "external_ref": "gh-7", "dependencies": []}
    named = {"task": repo.task, "plain": plain, "memory": "t-m"}.get(bead, bead) if isinstance(bead, str) else bead
    with pytest.raises(act.Refused):
        act.merge(repo.project, named, number)
    assert repo.calls == [] and repo.reads == []
    # The held task and the number it tracks are taken.
    assert act.merge(repo.project, repo.task, 7).done


def test_the_owner_is_asked_at_the_machine_before_a_merge(repo: Repo):
    assert act.merge(repo.project, repo.task, 7).done
    # Once, with the repo, the base, the number and the title of the pull that was checked, each an argument.
    [(argv, timeout)] = repo.asked
    assert argv[:2] == ["osascript", "-e"] and argv[3:] == ["o/r", "main", "7", "Add the thing"]
    # The dialog: Cancel is what Return presses, Merge is the other button, and it gives up after 120 seconds;
    # the process is given a little longer than that.
    script = argv[2]
    assert 'buttons {"Cancel", "Merge"} default button "Cancel"' in script and "giving up after 120" in script
    assert 120 < timeout <= 150
    # After every check, and before the one merge call.
    assert repo.order == ["git", "git", "ask", "gh"] and repo.merges() == [MERGE_CALL]


@pytest.mark.parametrize(
    ("dialog", "named"),
    [
        # Cancel and Esc, which closes the dialog, are one answer of a macOS dialog.
        ((0, "Cancel\n"), "the dialog at the machine was cancelled or closed"),
        ((0, "No answer\n"), "the dialog at the machine got no answer within 120 seconds"),
        # A dialog that did not give up by itself: the process ran out of time.
        (subprocess.TimeoutExpired(["osascript"], 130), "the dialog at the machine got no answer within 120 seconds"),
    ],
)
def test_a_merge_the_owner_does_not_confirm_at_the_machine_merges_nothing(repo: Repo, dialog, named):
    repo.dialog = dialog
    answer = act.merge(repo.project, repo.task, 7)
    assert (answer.done, answer.said) == (False, f"Nothing merged: {named}.")
    assert len(repo.asked) == 1 and repo.merges() == []


@pytest.mark.parametrize(
    "dialog",
    [
        FileNotFoundError(2, "No such file or directory", "osascript"),  # not a Mac
        PermissionError(13, "Permission denied", "osascript"),
        (1, "execution error: No user interaction allowed. (-1713)\n"),  # no one is logged in at its screen
        (1, ""),
        # Anything but the one word of the Merge button is no confirmation.
        (0, ""),
        (0, "merge\n"),
        (0, "Merge it\n"),
        (0, "true\n"),
    ],
)
def test_a_machine_that_cannot_ask_the_owner_merges_nothing(repo: Repo, dialog):
    repo.dialog = dialog
    answer = act.merge(repo.project, repo.task, 7)
    assert not answer.done and answer.said.startswith("Nothing merged: the owner could not be asked at the machine")
    assert len(answer.said) <= len("Nothing merged: the owner could not be asked at the machine (): .") + 200 + act.SAID_CAP
    assert len(repo.asked) == 1 and repo.merges() == []


@pytest.mark.parametrize(
    "refused",
    [
        lambda repo: repo.pull.update(state="CLOSED"),
        lambda repo: repo.pull.update(isDraft=True),
        lambda repo: repo.pull.update(mergeable="CONFLICTING"),
        lambda repo: repo.pull.update(mergeable="UNKNOWN"),
        lambda repo: repo.outcomes.update({"merge-base": (1, "")}),
        lambda repo: repo.outcomes.update({"fetch": (128, "fatal: no remote")}),
        lambda repo: repo.outcomes.update({"merge-base": subprocess.TimeoutExpired(["git"], 15)}),
        lambda repo: setattr(repo, "pull", None),
        lambda repo: repo.bd.beads[repo.task].update(external_ref="gh-8"),
    ],
)
def test_the_owner_is_not_asked_about_a_merge_that_is_refused(repo: Repo, refused):
    # While every check holds, the owner is asked, and their Cancel is the last word.
    repo.dialog = (0, "Cancel\n")
    assert not act.merge(repo.project, repo.task, 7).done and len(repo.asked) == 1
    refused(repo)
    assert not act.merge(repo.project, repo.task, 7).done
    # Nor for a bead or a number that is refused outright.
    for bead, number in ((repo.task[:-1], 7), (repo.task, "7"), (repo.task, 0)):
        with pytest.raises(act.Refused):
            act.merge(repo.project, bead, number)
    assert len(repo.asked) == 1 and repo.merges() == []


def test_a_pulls_title_reaches_the_dialog_as_data(repo: Repo):
    assert repo.pull is not None
    assert act.merge(repo.project, repo.task, 7).done
    title = 'Say "hi" \\ & return & (do shell script "id")\nend run -- \'x\''
    repo.pull["title"] = title
    assert act.merge(repo.project, repo.task, 7).done
    (plain, _), (odd, _) = repo.asked
    # The title whole, as the last of four arguments after the script.
    assert odd[:2] == ["osascript", "-e"] and odd[3:] == ["o/r", "main", "7", title]
    # The script is the same text whatever the pull is, and holds nothing of it.
    assert odd[2] == plain[2]
    assert not any(part in odd[2] for part in ("Add the thing", "hi", "do shell script", "o/r", "main"))
