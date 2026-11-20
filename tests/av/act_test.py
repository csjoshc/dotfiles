"""act.py: the one call each board step runs, on a tracker in memory (fake_bd.py).

The runner is replaced, as the board's `_bd` and the pulls' `_gh` are, so no `bd` starts: the `pure`
marker fails a test that starts a process. FakeBd raises on a bead it does not hold, so a call that
reached it with anything but a held id fails the test by itself.

A press that ran refreshes the board page of the project, so the board's reads and its two fixes run
on the same tracker, at the tracker's own time.
"""

import copy
import itertools
import json
import os
import re
import shlex
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from avlib import acp, act, board, core, deliver, passkey, pulls, registry, runs, terminal, threads

sys.path.insert(0, str(Path(__file__).resolve().parent))

from fake_acp import FakeAgent  # noqa: E402
from fake_bd import FakeBd  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))
import make_fixtures  # noqa: E402

# The module's tests are `pure` (marked at the end of the module), but the two that read a real git repository and
# the one that leaves a real process in a worktree.

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)


class Tracker:
    """A tracker in a project, and every call the runner got: (project, argv)."""

    def __init__(self, project: Path) -> None:
        self.project, self.bd = project, FakeBd(NOW)
        self.calls: list[tuple[Path, list[str]]] = []
        self.says = ""  # what bd prints with a refusal
        self.reads: list[tuple[str, ...]] = []  # what the board asked the tracker, a refresh's reads included

    def read(self, project: Path, *args: str) -> str | None:
        self.reads.append(args)
        return self.bd.answer(project, *args)

    def refreshes(self) -> int:
        """How often the board was refreshed: each refresh asks what is ready, and nothing else does."""
        return self.reads.count(("ready", "--json"))

    def run(self, project: Path, argv: list[str]) -> tuple[int, str]:
        self.calls.append((project, argv))
        status = self.bd.run(argv)
        # A create prints the new bead's id, as bd does; any other call is said by its verb.
        return status, self.says if status else self.bd.printed or f"did {argv[1]}"


@pytest.fixture()
def tracker(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Tracker:
    made = Tracker(tmp_path)
    monkeypatch.setattr(board, "_bd", made.read)
    monkeypatch.setattr(act, "_bd", made.run)
    # The refresh a press makes: its fixes run on the tracker, and it measures from the tracker's time,
    # so no claim of a test goes stale as the days pass.
    monkeypatch.setattr(board, "_fix", lambda project, argv: made.bd.run(argv) == 0)
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh", lambda project: refresh(project, now=made.bd.now))
    return made


def shown(project: Path, bead: str) -> str:
    """The state the project's board page gives a task, in its details."""
    html = board.page_path(project).read_text()
    detail = re.search(rf'<article class="orch-detail" id="b-{re.escape(bead)}".*?</article>', html, re.S)
    assert detail is not None
    return re.findall(r'data-state="([a-z_]+)"', detail[0])[0]


def test_each_fix_runs_its_one_fixed_call_on_the_bead(tracker: Tracker):
    bead = tracker.bd.create("one task")
    assert tracker.bd.run(f"bd update {bead} --claim") == 0
    # In an order bd takes each in. The calls are the recording's (fake_bd.SCRIPT), written out here.
    expected = {
        # A reclaim on a live lease is a no-op that still answers done.
        "reclaim": ["bd", "reclaim", "--id", bead],
        "close": ["bd", "close", bead, "--reason", "Closed from the board"],
    }
    statuses = []
    for verb in expected:
        answer = act.step(tracker.project, verb, bead)
        assert (answer.done, answer.said) == (True, f"did {expected[verb][1]}")
        statuses.append(tracker.bd.beads[bead]["status"])
    assert tracker.calls == [(tracker.project, argv) for argv in expected.values()]
    assert statuses == ["in_progress", "closed"]
    # red-first: exempt preservation; the release still runs its one fixed call, now on the only kind
    # of task it is for: one in progress by hand, which carries no lease.
    by_hand = tracker.bd.create("by hand")
    assert tracker.bd.run(f"bd update {by_hand} --status in_progress") == 0
    release = ["bd", "update", by_hand, "--status", "open", "--assignee", "", "--force"]
    assert act.step(tracker.project, "release", by_hand).done
    assert tracker.calls[-1] == (tracker.project, release) and tracker.bd.beads[by_hand]["status"] == "open"
    # The table holds the three fixes and the task's actions, and no other.
    assert sorted(act.CLIENT["verbs"]) == sorted([*expected, "release", *act.ACTIONS])


def test_a_release_is_refused_on_a_claim_that_carries_a_lease(tracker: Tracker):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    # The release sets a task back whoever is named on it: it is for one bd's reclaim never takes.
    # A claim with a lease has that reaper, and a press may not take it from a worker that still holds it.
    bead = tracker.bd.create("one task")
    assert tracker.bd.run(f"bd update {bead} --claim") == 0
    before, calls = copy.deepcopy(tracker.bd.beads), list(tracker.calls)
    with pytest.raises(act.Refused, match="lease"):
        act.step(tracker.project, "release", bead)
    assert tracker.calls == calls and tracker.bd.beads == before
    # Nor one that is not in progress: on a closed task the same call would open it again.
    done = tracker.bd.create("done")
    assert tracker.bd.run(f'bd close {done} --reason "done"') == 0
    for other in (done, tracker.bd.create("open")):
        with pytest.raises(act.Refused, match="in progress"):
            act.step(tracker.project, "release", other)
    assert tracker.calls == calls and tracker.bd.beads[done]["status"] == "closed"


@pytest.mark.parametrize("verb", ["merge", "note", "prune", "", "Claim", "claim ", None, 5, ["claim"]])
def test_a_verb_outside_the_table_runs_nothing(tracker: Tracker, verb):
    bead = tracker.bd.create("one task")
    before = copy.deepcopy(tracker.bd.beads)
    with pytest.raises(act.Refused):
        act.step(tracker.project, verb, bead)
    assert tracker.calls == [] and tracker.bd.beads == before
    assert len(act.CLIENT["verbs"]) == 13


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
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    tracker.bd.beads["t-10"] = {"_type": "issue", "id": "t-10", "status": "open", "dependencies": []}
    # What is not an issue is no bead to act on, whatever id it has.
    tracker.bd.beads["t-m"] = {"_type": "memory", "id": "t-m", "dependencies": []}
    before = copy.deepcopy(tracker.bd.beads)
    for bead in (named, "t-m"):
        for verb in ("close", "reclaim", "release", "start", "cancel"):
            with pytest.raises(act.Refused):
                act.step(tracker.project, verb, bead)
    assert tracker.calls == [] and tracker.bd.beads == before
    # The held id itself is taken: no one holds it, so the reclaim answers done having changed nothing.
    assert act.step(tracker.project, "reclaim", "t-10").done
    assert tracker.bd.beads["t-10"]["status"] == "open"


def test_a_tracker_that_cannot_be_read_runs_nothing(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    bead = tracker.bd.create("one task")
    for answer in (None, "not json\n", '["a list"]\n'):
        monkeypatch.setattr(board, "_bd", lambda project, *args, answer=answer: answer)
        with pytest.raises(act.Refused):
            act.step(tracker.project, "reclaim", bead)
    assert tracker.calls == []


def test_a_step_leaves_the_board_page_showing_what_it_did(tracker: Tracker, monkeypatch: pytest.MonkeyPatch):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    bead = tracker.bd.create("one task")
    assert tracker.bd.run(f"bd update {bead} --status in_progress") == 0
    # No watcher and no page yet: the step itself writes it, before it answers.
    assert not board.page_path(tracker.project).exists()
    assert act.step(tracker.project, "release", bead).done
    assert shown(tracker.project, bead) == "ready"
    assert act.step(tracker.project, "close", bead).done
    assert shown(tracker.project, bead) == "done"
    # Whatever bd answered: a refusal is followed by a refresh too, here of a tracker that moved meanwhile.
    parent = tracker.bd.create("a plan", "epic")
    tracker.bd.create("its task", parent=parent)
    later = tracker.bd.create("made meanwhile")
    assert not act.step(tracker.project, "close", parent).done
    assert (shown(tracker.project, parent), shown(tracker.project, later)) == ("ready", "ready")

    # And a bd that ran out of time may have done it: the page shows what the tracker now holds.
    def slow(project: Path, argv: list[str]) -> tuple[int, str]:
        tracker.bd.run(argv)
        raise subprocess.TimeoutExpired(argv, act.TIMEOUT)

    monkeypatch.setattr(act, "_bd", slow)
    assert not act.step(tracker.project, "close", later).done
    assert shown(tracker.project, later) == "done"
    assert tracker.refreshes() == 4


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
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    bead = tracker.bd.create("one task")

    def missing(project: Path, argv: list[str]) -> tuple[int, str]:
        raise FileNotFoundError(2, "No such file or directory", "bd")

    def slow(project: Path, argv: list[str]) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(argv, act.TIMEOUT)

    monkeypatch.setattr(act, "_bd", missing)
    answer = act.step(tracker.project, "close", bead)
    assert not answer.done and "bd could not be started" in answer.said
    monkeypatch.setattr(act, "_bd", slow)
    answer = act.step(tracker.project, "close", bead)
    assert (answer.done, answer.said) == (False, f"bd did not answer within {act.TIMEOUT} seconds")
    assert tracker.bd.beads[bead]["status"] == "open"


HEAD = "5f2c1e0d9b8a7c6d5e4f3a2b1c0d9e8f7a6b5c4d"
# The calls a confirmed merge of pull 7 into main makes, written out: the fetch of its base and its head
# into no local branch, whether the head contains the base, and the one merge call, for that number and
# the head commit that was checked.
FETCH = ["git", "fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main", "refs/pull/7/head"]
CONTAINS = ["git", "merge-base", "--is-ancestor", "refs/remotes/origin/main", HEAD]
MERGE_CALL = ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", HEAD]
URL = "https://github.com/o/r/pull/7"
COMMIT = "abc1234"  # where the checkout is after the pull, as git names it in short
FORWARDED = f"The checkout at %s was fast-forwarded to {COMMIT}."


def after_merge(project: Path, primary: Path, branch: str = "main") -> list[tuple[Path, list[str], float]]:
    """The calls that follow a done merge when the checkout is fast-forwarded, written out: where the
    primary checkout is, asked in the project, then in that checkout the branch it is on, origin's
    default branch, whether a tracked file has changes, the one pull, and the commit it is at."""
    return [
        (project, ["git", "worktree", "list", "--porcelain"], 15),
        (primary, ["git", "symbolic-ref", "--short", "HEAD"], 15),
        (primary, ["git", "symbolic-ref", "--short", "refs/remotes/origin/HEAD"], 15),
        (primary, ["git", "status", "--porcelain", "--untracked-files=no"], 15),
        (primary, ["git", "pull", "--ff-only", "--no-rebase", "origin", branch], 30),
        (primary, ["git", "rev-parse", "--short", "HEAD"], 15),
    ]


class Repo:
    """A project whose tracker holds one task tracking pull 7, with gh and git as act reaches them: the
    read of a pull (pulls._view) and the runner (act._run). `calls` is every call the runner got, as
    (project, argv, timeout); `reads` the numbers gh was asked to show. A test changes `pull`, or what
    a call of `outcomes` answers: an (exit status, printed) pair, or an exception to raise. The owner's
    passkey is the fixtures' test key, registered for the passkey window's origin; `confirmed` stands for
    the panel's read of the pull and the window: it issues the merge's challenge and delivers `answer` to
    it, the owner's assertion unless a test says otherwise (None delivers nothing)."""

    def __init__(self, tracker: Tracker) -> None:
        self.tracker, self.project, self.bd = tracker, tracker.project, tracker.bd
        self.task = self.bd.create("one task", external_ref="gh-7")
        self.pull: dict | None = {
            "number": 7,
            "title": "Add the thing",
            "state": "OPEN",
            "isDraft": False,
            "mergeable": "MERGEABLE",
            "baseRefName": "main",
            "headRefOid": HEAD,
            "url": URL,
        }
        self.outcomes: dict[str, object] = {"fetch": (0, ""), "merge-base": (0, ""), "merge": (0, "merged it\n")}
        # What git answers after a merge: the project is its own primary checkout, on main, which is
        # origin's default branch, with no tracked file changed, and the pull leaves it at COMMIT.
        # "on" and "default" are the two symbolic-ref reads, of HEAD and of origin's HEAD.
        self.outcomes |= {
            "worktree": (0, f"worktree {self.project}\nHEAD {HEAD}\nbranch refs/heads/main\n"),
            "on": (0, "main\n"),
            "default": (0, "origin/main\n"),
            "status": (0, ""),
            "pull": (0, "Updating 1111111..abc1234\nFast-forward\n"),
            "rev-parse": (0, f"{COMMIT}\n"),
        }
        self.calls: list[tuple[Path, list[str], float]] = []
        self.reads: list[int] = []
        # What gh lists of the repo's pulls, for the board: `lists` counts how often it was asked.
        self.listed = "OPEN"
        self.lists = 0
        self.answer: object = "owner"
        self.count = 0  # the signature count of the owner's last assertion
        ticket = passkey.challenge("register")["publicKey"]["challenge"]
        assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""

    def view(self, project: Path, number: int) -> str | None:
        self.reads.append(number)
        return json.dumps(self.pull) if self.pull else None

    def gh_list(self, project: Path) -> str:
        self.lists += 1
        return json.dumps([{"number": 7, "state": self.listed, "isDraft": False, "url": URL, "title": "Add the thing"}])

    def run(self, project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.calls.append((project, argv, timeout))
        named = argv[2] if argv[0] == "gh" else argv[1]
        if named == "symbolic-ref":
            named = "on" if argv[-1] == "HEAD" else "default"
        return self._answered(self.outcomes[named])

    def confirmed(self, head: str = HEAD) -> str:
        """The challenge the panel's read of pull 7 at `head` answered, with `answer` delivered to it by
        the passkey window."""
        ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
        if self.answer == "owner":
            self.count += 1
            passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=self.count))
        elif self.answer is not None:
            passkey.deliver(ticket, self.answer)
        return ticket

    @staticmethod
    def _answered(outcome: object) -> tuple[int, str]:
        if isinstance(outcome, Exception):
            raise outcome
        assert isinstance(outcome, tuple)
        return outcome

    def merges(self) -> list[list[str]]:
        return [argv for _, argv, _ in self.calls if argv[0] == "gh"]

    def after(self) -> list[tuple[Path, list[str], float]]:
        """The calls that followed the merge call."""
        last = max(i for i, (_, argv, _) in enumerate(self.calls) if argv[0] == "gh")
        return self.calls[last + 1 :]


@pytest.fixture()
def repo(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> Repo:
    made = Repo(tracker)
    # contract: av/avlib/pulls.py, _view(project, number) -> str | None: what `gh pr view` printed.
    monkeypatch.setattr(pulls, "_view", made.view)
    # contract: av/avlib/pulls.py, _gh(project) -> str | None: what `gh pr list` printed.
    monkeypatch.setattr(pulls, "_gh", made.gh_list)
    # contract: av/avlib/act.py, _run(project, argv, timeout) -> (exit status, what the call printed).
    monkeypatch.setattr(act, "_run", made.run)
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
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and answer.said.startswith("merged it. ")
    # In the project, each under a timeout, the merge call once and after both checks.
    assert repo.calls[:3] == [(repo.project, FETCH, 30), (repo.project, CONTAINS, 15), (repo.project, MERGE_CALL, 60)]
    assert repo.merges() == [MERGE_CALL]
    assert repo.reads == [7]
    # The merge call leaves the tracker as it is: the refresh closes the task once gh lists the pull as merged.
    assert repo.bd.beads[repo.task]["status"] == "open"
    # A gh that merges and prints nothing still gets words.
    repo.outcomes["merge"] = (0, "")
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said.startswith("Merged pull request #7. ")


def test_a_task_that_now_tracks_another_pull_merges_nothing(repo: Repo):
    # The panel showed 7; the ref was moved to 8 before Confirm.
    repo.bd.beads[repo.task]["external_ref"] = "gh-8"
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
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
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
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
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert not answer.done and answer.said.startswith("Nothing merged: ") and named in answer.said
    assert "could not be checked" in answer.said
    assert repo.merges() == []


def test_a_merge_gh_refuses_or_that_times_out_answers_with_ghs_error(repo: Repo):
    words = "X Pull request #7 is not mergeable: the base branch policy prohibits the merge. <b>"
    repo.outcomes["merge"] = (1, words + "\n")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert (answer.done, answer.said) == (False, f"Not merged. gh said: {words}")
    assert repo.merges() == [MERGE_CALL]
    # A long answer is cut, and a gh that refuses and prints nothing still gets words.
    repo.outcomes["merge"] = (1, "x" * 5000)
    assert len(act.merge(repo.project, repo.task, 7, repo.confirmed()).said) == len("Not merged. gh said: ") + act.SAID_CAP
    repo.outcomes["merge"] = (1, "")
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said == "Not merged. gh said: nothing"
    repo.outcomes["merge"] = FileNotFoundError(2, "No such file or directory", "gh")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert not answer.done and answer.said.startswith("Not merged. gh could not be started")
    # Out of time, gh may have merged it or not: the answer does not claim either.
    repo.outcomes["merge"] = subprocess.TimeoutExpired(["gh"], 60)
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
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
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).done


def answering(answer: object) -> Callable[[Repo], str]:
    """A Confirm whose passkey window hands `answer` to the challenge."""
    def confirm(repo: Repo) -> str:
        repo.answer = answer
        return repo.confirmed()

    return confirm


@pytest.mark.parametrize(
    ("confirm", "named"),
    [
        # The window never answered: the challenge expired.
        (answering(None), "no passkey answered within 0.2 seconds"),
        # No challenge was asked for, or one that is no merge's.
        (lambda repo: None, "no passkey was asked for this merge"),
        (lambda repo: passkey.challenge("register")["publicKey"]["challenge"], "no passkey was asked for this merge"),
        # Answers the server refuses: not an assertion, one without user verification, one from another page.
        (answering({}), "the passkey was refused: "),
        (lambda repo: signed_by_owner(repo, flags=make_fixtures.UP), "the passkey was refused: the passkey did not verify the user"),
        (lambda repo: signed_by_owner(repo, origin="http://localhost:9"), "the passkey was refused: the passkey's answer came from another origin"),
        # A browser that cannot use a passkey here says so through the window.
        (answering({"error": "SecurityError: no"}),
         "this browser cannot use a passkey here (SecurityError: no)"),
        # Shown at one head, pushed to before Confirm.
        (lambda repo: repo.confirmed(head="b" * 40), "pull request #7's head moved since the passkey was asked for (bbbbbbb to " + HEAD[:7]),
    ],
)
def test_a_merge_without_a_valid_passkey_merges_nothing(repo: Repo, monkeypatch: pytest.MonkeyPatch, confirm, named):
    monkeypatch.setattr(passkey, "TTL", 0.2)
    answer = act.merge(repo.project, repo.task, 7, confirm(repo))
    assert not answer.done and answer.said.startswith("Nothing merged: ") and named in answer.said
    assert repo.merges() == []


def signed_by_owner(repo: Repo, **signed: Any) -> str:
    """A challenge for the shown pull, answered by the owner's key with `signed` changed."""
    ticket = passkey.challenge("merge", ("o/r", 7, HEAD))["challenge"]
    repo.count += 1
    passkey.deliver(ticket, make_fixtures.assertion(ticket, **{"origin": passkey.origin(), "count": repo.count, **signed}))
    return ticket


def test_a_merge_with_the_owners_passkey_runs_once(repo: Repo):
    ticket = repo.confirmed()
    answer = act.merge(repo.project, repo.task, 7, ticket)
    assert answer.done
    # After both checks, the one merge call for that number, pinned to the head the challenge was bound to.
    assert [argv for _, argv, _ in repo.calls[:3]] == [FETCH, CONTAINS, MERGE_CALL] and repo.merges() == [MERGE_CALL]
    assert MERGE_CALL[-2:] == ["--match-head-commit", HEAD]
    # The challenge is spent: the same Confirm posted again merges nothing.
    again = act.merge(repo.project, repo.task, 7, ticket)
    assert not again.done and "no passkey was asked for this merge" in again.said and repo.merges() == [MERGE_CALL]


def test_a_server_without_cryptography_merges_nothing(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    ticket = repo.confirmed()

    def missing() -> None:
        raise ImportError("No module named 'cryptography'")

    # contract: av/avlib/passkey.py, _crypto() -> the cryptography parts a check uses; raises ImportError without it.
    monkeypatch.setattr(passkey, "_crypto", missing)
    answer = act.merge(repo.project, repo.task, 7, ticket)
    assert (answer.done, answer.said) == (False, "Nothing merged: Merge needs av's runtime: run dt up av-runtime.")
    assert repo.merges() == [] and repo.reads == []


def test_a_merge_fast_forwards_a_clean_primary_checkout_on_its_default_branch(repo: Repo):
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    # gh's line for the merge, then what became of the checkout, in one text.
    assert (answer.done, answer.said) == (True, f"merged it. {FORWARDED % repo.project}")
    # After the merge call: the reads, then the one pull of main in the checkout, each under a timeout.
    assert repo.calls[2] == (repo.project, MERGE_CALL, 60)
    assert repo.calls[3:] == after_merge(repo.project, repo.project)
    # An origin that names no default branch has main for one.
    repo.outcomes["default"] = (128, "fatal: ref refs/remotes/origin/HEAD is not a symbolic ref\n")
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said == f"merged it. {FORWARDED % repo.project}"
    # A line of gh's that ends its own sentence is not given a second full stop.
    repo.outcomes["merge"] = (0, "Merged it.\n")
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said == f"Merged it. {FORWARDED % repo.project}"


def pulls_run(repo: Repo) -> list[list[str]]:
    return [argv for _, argv, _ in repo.calls if argv[:2] == ["git", "pull"]]


def test_a_checkout_with_changes_is_left_alone_and_the_answer_says_so(repo: Repo):
    # A tracked file changed in the work tree, and one staged.
    repo.outcomes["status"] = (0, " M av/avlib/act.py\nA  new.py\n")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and pulls_run(repo) == []
    assert answer.said == f"merged it. The checkout at {repo.project} was left alone: it has uncommitted changes."
    # Only tracked files are asked about: a file git does not track is not a change (fast_forward_test.py
    # shows a pull keeps it), so the status read leaves those out.
    assert repo.after()[-1] == (repo.project, ["git", "status", "--porcelain", "--untracked-files=no"], 15)


@pytest.mark.parametrize(
    ("on", "named"),
    [
        ((0, "csjoshc/a-feature\n"), "it is on csjoshc/a-feature, not main."),
        # A checkout at a commit and on no branch: git refuses to name one.
        ((128, "fatal: ref HEAD is not a symbolic ref\n"), "it is on no branch."),
    ],
)
def test_a_checkout_off_its_default_branch_is_left_alone_and_the_answer_says_so(repo: Repo, on, named):
    repo.outcomes["on"] = on
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and pulls_run(repo) == []
    assert answer.said == f"merged it. The checkout at {repo.project} was left alone: {named}"


def test_a_pull_merged_into_another_branch_fast_forwards_nothing(repo: Repo):
    assert repo.pull is not None
    repo.pull["baseRefName"] = "release"
    repo.outcomes["fetch"] = repo.outcomes["merge-base"] = (0, "")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and pulls_run(repo) == []
    left = f"The checkout at {repo.project} was left alone: the pull request merged into release, not main."
    assert answer.said == f"merged it. {left}"
    # Nor when the checkout is on that branch: only the default branch is fast-forwarded.
    repo.outcomes["on"] = (0, "release\n")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and pulls_run(repo) == [] and "it is on release, not main." in answer.said


@pytest.mark.parametrize(
    "stopped",
    [
        lambda repo: repo.pull.update(isDraft=True),
        lambda repo: repo.outcomes.update({"merge-base": (1, "")}),
        lambda repo: setattr(repo, "answer", {}),
        lambda repo: repo.outcomes.update({"merge": (1, "X not mergeable\n")}),
        lambda repo: repo.outcomes.update({"merge": subprocess.TimeoutExpired(["gh"], 60)}),
        lambda repo: repo.outcomes.update({"merge": FileNotFoundError(2, "No such file or directory", "gh")}),
    ],
)
def test_a_merge_that_did_not_answer_done_touches_no_checkout(repo: Repo, stopped):
    # red-first: exempt a guard on what must not happen; before the fast-forward existed nothing could follow.
    stopped(repo)
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert not answer.done and "checkout" not in answer.said
    # Nothing but the two checks before the merge call was asked of git, and nothing after it.
    assert [argv[1] for _, argv, _ in repo.calls if argv[0] == "git"] in ([], ["fetch", "merge-base"])
    assert not repo.merges() or repo.after() == []


@pytest.mark.parametrize(
    ("call", "outcome", "named"),
    [
        ("worktree", (128, "fatal: not a git repository <b>\n"), "was left alone: git could not name the project's primary checkout: fatal: not a git repository <b>."),
        ("worktree", (0, ""), "was left alone: git could not name the project's primary checkout: it said nothing."),
        ("worktree", subprocess.TimeoutExpired(["git"], 15), "was left alone: git did not answer within 15 seconds."),
        ("worktree", FileNotFoundError(2, "No such file or directory", "git"), "was left alone: git could not be started (No such file or directory)."),
        ("on", subprocess.TimeoutExpired(["git"], 15), "was left alone: git did not answer within 15 seconds."),
        ("default", FileNotFoundError(2, "No such file or directory", "git"), "was left alone: git could not be started"),
        ("status", (128, "fatal: this operation must be run in a work tree\n"), "was left alone: git could not say whether it has changes: fatal: this operation must be run in a work tree."),
        ("status", subprocess.TimeoutExpired(["git"], 15), "was left alone: git did not answer within 15 seconds."),
        ("pull", (128, "fatal: Not possible to fast-forward, aborting.\n"), "was left alone: git refused the fast-forward: fatal: Not possible to fast-forward, aborting."),
        ("pull", (1, "x" * 5000), "was left alone: git refused the fast-forward: xxx"),
        ("pull", (1, ""), "was left alone: git refused the fast-forward: it said nothing."),
        # Out of time, the pull may have moved the checkout or not: the answer does not claim either.
        ("pull", subprocess.TimeoutExpired(["git"], 30), "git did not finish the fast-forward within 30 seconds: look at it."),
        ("pull", PermissionError(13, "Permission denied", "git"), "was left alone: git could not be started (Permission denied)."),
        # The pull ran; only the name of the commit is missing.
        ("rev-parse", (128, "fatal: bad revision\n"), "was fast-forwarded."),
        ("rev-parse", subprocess.TimeoutExpired(["git"], 15), "was fast-forwarded."),
    ],
)
def test_a_fast_forward_git_refuses_or_cannot_run_is_said_and_the_merge_stays_done(repo: Repo, call, outcome, named):
    repo.outcomes[call] = outcome
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and answer.said.startswith("merged it. The checkout") and answer.said.endswith(".")
    assert not answer.said.endswith("..")
    assert named in answer.said
    assert len(answer.said) <= 200 + len(str(repo.project)) + act.SAID_CAP
    assert repo.merges() == [MERGE_CALL]
    # The call that failed was the last one made.
    asked = [argv[1] for _, argv, _ in repo.after()]
    assert asked[-1] == {"on": "symbolic-ref", "default": "symbolic-ref"}.get(call, call)


WRITES = {"checkout", "switch", "merge", "rebase", "stash", "reset", "commit", "fetch", "push", "branch", "clean", "restore"}


@pytest.mark.parametrize(
    "state",
    [
        {},
        {"status": (0, " M a.py\n")},
        {"on": (0, "other\n")},
        {"on": (128, "fatal: ref HEAD is not a symbolic ref\n")},
        {"worktree": (128, "fatal: not a git repository\n")},
        {"pull": (128, "fatal: Not possible to fast-forward, aborting.\n")},
    ],
)
def test_the_calls_after_a_merge_are_reads_and_one_fast_forward_only_pull(repo: Repo, state):
    repo.outcomes.update(state)
    # A title and a base that read as options are no part of any call: the base is compared, never passed.
    assert repo.pull is not None
    repo.pull["title"] = "--rebase origin evil; reset --hard"
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).done
    calls = [argv for _, argv, _ in repo.after()]
    full = [argv for _, argv, _ in after_merge(repo.project, repo.project)]
    # A leading run of the fixed calls, and nothing else.
    assert calls == full[: len(calls)]
    assert all(argv[0] == "git" and argv[1] not in WRITES for argv in calls)
    assert len(pulls_run(repo)) <= 1
    assert all(argv == ["git", "pull", "--ff-only", "--no-rebase", "origin", "main"] for argv in pulls_run(repo))
    assert bool(pulls_run(repo)) == (not state or "pull" in state)


def test_a_board_in_a_linked_worktree_fast_forwards_the_primary_checkout(repo: Repo):
    primary = Path("/Users/someone/the repo")
    # git names the primary checkout first, whichever checkout it is asked in.
    listed = f"worktree {primary}\nHEAD {HEAD}\nbranch refs/heads/main\n\n"
    listed += f"worktree {repo.project}\nHEAD {HEAD}\nbranch refs/heads/a-feature\n"
    repo.outcomes["worktree"] = (0, listed)
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert (answer.done, answer.said) == (True, f"merged it. {FORWARDED % primary}")
    assert repo.after() == after_merge(repo.project, primary)
    # Only the question of where the primary checkout is ran in the worktree.
    assert [argv[1] for where, argv, _ in repo.after() if where == repo.project] == ["worktree"]


def kept_pulls(repo: Repo, state: str = "open") -> Path:
    """The answer from gh the board keeps beside its page, written now, so it is under a minute old."""
    cache = board.page_path(repo.project).with_name(pulls.CACHE)
    cache.parent.mkdir(parents=True, exist_ok=True)
    cache.write_text(json.dumps([{"number": 7, "state": state, "url": URL}]))
    return cache


def test_a_merge_drops_the_kept_pulls_and_the_board_shows_what_gh_says_now(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    cache = kept_pulls(repo)
    repo.listed = "MERGED"  # what gh says from the merge on; the kept answer still says open
    # While the kept answer is young the board reads it and does not ask gh.
    board.refresh(repo.project)
    assert repo.lists == 0 and shown(repo.project, repo.task) == "in_review"
    kept_during: list[bool] = []

    def run(project: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        kept_during.append(cache.exists())
        return repo.run(project, argv, timeout)

    monkeypatch.setattr(act, "_run", run)
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert (answer.done, answer.said) == (True, f"merged it. {FORWARDED % repo.project}")
    # gh was asked again, and the page is of its answer: the task whose pull merged is closed and done.
    assert repo.lists == 1 and json.loads(cache.read_text())[0]["state"] == "merged"
    assert repo.bd.beads[repo.task]["status"] == "closed" and shown(repo.project, repo.task) == "done"
    # The kept pulls were there through every call, the fast-forward's included: they are dropped after it.
    assert len(kept_during) == 9 and all(kept_during)
    # Whatever gh answered: a merge call it refused, or that ran out of time, may have merged.
    for outcome in ((1, "no\n"), subprocess.TimeoutExpired(MERGE_CALL, 60)):
        kept_pulls(repo)
        repo.outcomes["merge"], asked = outcome, repo.lists
        repo.bd.run(["bd", "reopen", repo.task])
        repo.listed = "OPEN"
        assert not act.merge(repo.project, repo.task, 7, repo.confirmed()).done
        assert repo.lists == asked + 1 and shown(repo.project, repo.task) == "in_review"


def ready_reads(repo: Repo, monkeypatch: pytest.MonkeyPatch, answer: str | None) -> None:
    """Have the tracker answer the board's question of what is ready with `answer`: the read only a
    refresh makes. A press reads the export, which is left as it is."""
    read = repo.tracker.read

    def bd(project: Path, *args: str) -> str | None:
        held = read(project, *args)
        return answer if args[0] == "ready" else held

    monkeypatch.setattr(board, "_bd", bd)


def unreadable(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    ready_reads(repo, monkeypatch, None)


def garbled(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    ready_reads(repo, monkeypatch, "<html>")


def unwritable(repo: Repo, monkeypatch: pytest.MonkeyPatch) -> None:
    # A file where the board's directory would be: neither the page nor the kept pulls can be there.
    board.page_path(repo.project).parent.parent.mkdir(parents=True)
    board.page_path(repo.project).parent.write_text("")


@pytest.mark.parametrize("broken", [unreadable, garbled, unwritable])
def test_a_board_that_cannot_be_refreshed_does_not_change_the_answer(repo: Repo, monkeypatch: pytest.MonkeyPatch, broken):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    broken(repo, monkeypatch)
    plain = repo.bd.create("no pull")
    answer = act.step(repo.project, "reclaim", plain)
    assert (answer.done, answer.said) == (True, "did reclaim")
    # bd refuses to close a plan with an open task.
    tracker_task = repo.bd.create("its task", parent=plain)
    repo.tracker.says = "cannot do that"
    assert act.step(repo.project, "close", tracker_task).done
    repo.bd.create("another task", parent=plain)
    answer = act.step(repo.project, "close", plain)
    assert (answer.done, answer.said) == (False, "cannot do that")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert (answer.done, answer.said) == (True, f"merged it. {FORWARDED % repo.project}")
    repo.outcomes["merge"] = (1, "no such pull\n")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert (answer.done, answer.said) == (False, "Not merged. gh said: no such pull")
    # Each of the five was followed by a try at the board, and none left a page. Where nothing can be
    # written the try after a merge ends at the kept pulls it cannot drop, before the tracker is read.
    assert repo.tracker.refreshes() == (3 if broken is unwritable else 5) and not board.page_path(repo.project).is_file()


def test_a_press_that_ran_nothing_refreshes_nothing_and_keeps_the_pulls(repo: Repo):
    # red-first: exempt preservation; the behaviour is unchanged, its press now names a verb that is still in the table (claim and unclaim are gone).
    cache = kept_pulls(repo)
    kept = cache.read_bytes()
    for verb, bead in (("merge", repo.task), ("reclaim", repo.task[:-1]), ("reclaim", None)):
        with pytest.raises(act.Refused):
            act.step(repo.project, verb, bead)
    for bead, number in ((repo.task, 0), (repo.task[:-1], 7), (repo.bd.create("no pull"), 7)):
        with pytest.raises(act.Refused):
            act.merge(repo.project, bead, number)
    # A merge stopped by a check, and one the owner's passkey did not confirm.
    assert "another pull request" in act.merge(repo.project, repo.task, 8, repo.confirmed()).said
    assert repo.pull is not None
    repo.pull["state"] = "CLOSED"
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said == "Nothing merged: pull request #7 is closed."
    repo.pull["state"], repo.outcomes["merge-base"] = "OPEN", (1, "")
    assert "does not contain its base" in act.merge(repo.project, repo.task, 7, repo.confirmed()).said
    repo.outcomes["merge-base"], repo.answer = (0, ""), {}
    assert "the passkey was refused" in act.merge(repo.project, repo.task, 7, repo.confirmed()).said
    assert repo.merges() == [] and repo.tracker.refreshes() == 0
    assert cache.read_bytes() == kept and not board.page_path(repo.project).exists()
    # The same merge, confirmed: the pulls are dropped and the board is written.
    repo.answer = "owner"
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).done
    assert repo.tracker.refreshes() == 1 and repo.lists == 1 and board.page_path(repo.project).exists()


# A task's actions: Start, Trust and start, Stop, Resume, Try again, Cancel and Reopen. The agents and the
# worktrees are kept in memory (Host), the tracker is FakeBd, and gh and git answer through act._run.


class Row:
    """A row of acp's harness table as act reads it: why it cannot start here ("" when it can), and the
    folder it asks to trust first."""

    mode = ""  # what acp's own start reads of a row: no mode to set and no model to pick
    models = None

    def __init__(self, name: str, why: str = "", resume: tuple[str, ...] | None = None) -> None:
        self.name, self.binary, self.why, self.resume = name, name.removeprefix("g-"), why, resume
        self.offer: dict | None = None

    def available(self) -> str:
        return self.why

    def trust_offer(self, worktree: Path) -> dict | None:
        return self.offer


class Host:
    """runs and acp in memory, with gh and git as act reaches them. `worktrees` holds each worktree that is
    there (path -> branch), `branches` the local branches and `origin` those origin holds; `agents` each live
    agent by session ({bead, harness, worktree, texts, trust}), `failed` the cause of each task whose agent
    failed. A test sets `broken` (no worktree can be made, with why), `fails` (the next start fails, with
    why), `resumable` (whether a harness continues a session) and `lost` (sessions the agent no longer
    has); `dirty` lists, by worktree, the files not committed there; `pulls` what gh lists; `ran` every
    call act._run got. A merge's calls are answered as GitHub and origin would: gh's merge call merges the
    pull it names, and a push delete removes the branch from `origin`. `stuck` lists the tabs that will not
    close, `outliving` the pids of agents whose process outlives their stop."""

    def __init__(self, bd: FakeBd, project: Path) -> None:
        self.bd, self.project = bd, project
        self.rows = {name: Row(name) for name in ("codex", "devin", "g-omp")}
        self.rows["codex"].resume = ("codex", "resume", "{session}")
        self.worktrees: dict[str, str] = {}
        self.branches: set[str] = set()
        self.origin: set[str] = set()
        self.agents: dict[str, dict] = {}
        self.failed: dict[str, str] = {}
        self.broken = self.fails = ""
        self.resumable = True
        self.lost: set[str] = set()
        self.dirty: dict[str, list[str]] = {}
        self.pulls: list[dict] = []
        self.ran: list[list[str]] = []
        self.stuck: set[str] = set()
        self.outliving: set[int] = set()
        self._sessions = itertools.count(1)
        # The processes whose working directory is in a worktree (worktree -> [(name, pid)]), and every rex call
        # made: Copy attach command opens no terminal tab.
        self.users: dict[str, list[tuple[str, int]]] = {}
        self.rex: list[tuple[str, ...]] = []

    def install(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # contract: av/avlib/runs.py, _run(cwd, argv, timeout) -> (exit status, printed): its bd calls.
        monkeypatch.setattr(runs, "_run", lambda cwd, argv, timeout: (self.bd.run(argv), ""))
        for name in ("make", "restore", "teardown"):
            monkeypatch.setattr(runs, name, getattr(self, name))
        for name in ("start", "stop", "resume", "send", "release", "holds", "statuses", "offers"):
            monkeypatch.setattr(acp, name, getattr(self, name))
        monkeypatch.setattr(terminal, "_rex", self.rex_call)
        monkeypatch.setattr(acp, "HARNESSES", self.rows)
        monkeypatch.setattr(act, "_run", self.run)
        monkeypatch.setattr(act, "_uncommitted", lambda worktree: list(self.dirty.get(str(worktree), [])))
        # contract: av/avlib/act.py, _on_origin(project, branch) -> bool: whether origin holds the branch.
        monkeypatch.setattr(act, "_on_origin", lambda project, branch: branch in self.origin)
        # contract: av/avlib/act.py, _outlives(pid) -> bool: whether a process of the group the stopped agent led is there.
        monkeypatch.setattr(act, "_outlives", lambda pid: pid in self.outliving)
        # contract: av/avlib/act.py, _using(worktree) -> [(name, pid)] | str: the processes whose cwd is in the worktree.
        monkeypatch.setattr(act, "_using", lambda worktree: list(self.users.get(str(worktree), [])))
        monkeypatch.setattr(pulls, "_gh", lambda project: json.dumps(self.pulls))
        monkeypatch.setattr(pulls, "KEEP", 0.0)

    # runs

    def make(self, project: Path, bead: str) -> runs.Run | runs.Refusal:
        if self.broken:
            return runs.Refusal(self.broken)
        worktree = project / ".worktrees" / bead
        if str(worktree) in self.worktrees:
            return runs.Refusal(f"{worktree} is there already")
        worktree.mkdir(parents=True)
        self.worktrees[str(worktree)] = f"task/{bead}"
        self.branches.add(f"task/{bead}")
        return runs.Run(str(worktree), f"task/{bead}", "main")

    def restore(self, project: Path, run: runs.Run) -> runs.Run | runs.Refusal:
        if run.branch not in self.branches | self.origin:
            return runs.Refusal(f"{run.branch} is neither a branch here nor one origin gave")
        Path(run.worktree).mkdir(parents=True)
        self.worktrees[run.worktree] = run.branch
        self.branches.add(run.branch)
        return run

    def teardown(self, project: Path, run: runs.Run, delete_branch: bool) -> runs.Teardown:
        kept = tuple(self.dirty.get(run.worktree, []))
        if kept:
            return runs.Teardown(False, False, kept, f"The worktree at {run.worktree} was kept: it holds files that are not committed: {', '.join(kept)}.")
        Path(run.worktree).rmdir()
        del self.worktrees[run.worktree]
        if delete_branch:
            self.branches.discard(run.branch)
            return runs.Teardown(True, True, (), f"The worktree at {run.worktree} was removed and its branch {run.branch} deleted.")
        return runs.Teardown(True, False, (), f"The worktree at {run.worktree} was removed; its branch {run.branch} was kept.")

    # acp

    def start(self, project, bead, worktree, brief, harness, trust=False, on_change=None, on_alive=None):
        if self.rows[harness].offer and not trust:
            return acp.Refusal(f"{harness} does not trust it yet")
        if self.fails:
            self.failed[bead], self.fails = self.fails, ""
            return acp.Refusal(self.failed[bead])
        self.failed.pop(bead, None)
        session = f"s-{next(self._sessions)}"
        self.agents[session] = {"bead": bead, "harness": harness, "worktree": str(worktree), "texts": [brief], "trust": trust,
                                "alive": on_alive}
        return session

    def resume(self, project, bead, worktree, session, harness, text="", on_change=None, on_alive=None):
        if not self.resumable:
            return acp.Refusal(f"{harness} cannot continue a conversation: Resume starts a fresh agent")
        if session in self.lost:
            self.failed[bead] = "Session not found"
            return acp.Refusal("Session not found")
        self.agents[session] = {"bead": bead, "harness": harness, "worktree": str(worktree), "texts": [text], "resumed": True,
                                "alive": on_alive}
        return session, "load"

    def stop(self, session: str) -> acp.Refusal | None:
        if session not in self.agents:
            return acp.Refusal(f"no agent of this server holds {session}")
        del self.agents[session]
        return None

    def send(self, session: str, text: str) -> acp.Refusal | None:
        self.agents[session]["texts"].append(text)
        return None

    def release(self, session: str) -> int | acp.Refusal:
        if session not in self.agents:
            return acp.Refusal(f"no agent of this server holds {session}")
        del self.agents[session]
        return 4242

    def holds(self, session: str) -> bool:
        return session in self.agents

    def statuses(self, project) -> dict:
        live = {a["bead"]: {"status": "working"} for a in self.agents.values()}
        return live | {bead: {"status": "failed", "cause": cause} for bead, cause in self.failed.items()}

    def offers(self, project) -> dict:
        return {name: row.offer for name, row in self.rows.items() if row.offer}

    def end_all(self) -> None:
        """The server's processes end, as at a restart."""
        self.agents.clear()

    def agent(self, bead: str) -> dict:
        [found] = [dict(a, session=s) for s, a in self.agents.items() if a["bead"] == bead]
        return found

    def rex_call(self, *args: str) -> terminal.Refusal:
        self.rex.append(args)
        return terminal.Refusal("no rex in tests")

    # gh and git, as act._run reaches them

    def run(self, cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        self.ran.append(argv)
        if argv[:3] == ["gh", "pr", "close"]:
            for pull in self.pulls:
                if pull["number"] == int(argv[3]):
                    pull["state"] = "CLOSED"
            return 0, f"Closed pull request #{argv[3]}\n"
        if argv[:3] == ["git", "diff", "--stat"]:
            return 0, " lib/thing.py | 4 ++--\n 1 file changed\n"
        return self._merging(argv)

    def _merging(self, argv: list[str]) -> tuple[int, str]:
        """A merge's calls: its two checks, gh's merge call, the push that deletes a branch on origin, and the
        fast-forward's first question, which finds no checkout to move here."""
        if argv[:2] == ["git", "fetch"] or argv[:3] == ["git", "merge-base", "--is-ancestor"]:
            return 0, ""
        if argv[:3] == ["gh", "pr", "merge"]:
            for pull in self.pulls:
                if pull["number"] == int(argv[3]):
                    pull["state"] = "MERGED"
            return 0, f"Merged pull request #{argv[3]}\n"
        if argv[:2] == ["git", "push"] and argv[3:5] == ["origin", "--delete"]:
            if argv[5] not in self.origin:
                return 1, f"error: unable to delete '{argv[5]}': remote ref does not exist\n"
            self.origin.discard(argv[5])
            return 0, ""
        if argv[:3] == ["git", "worktree", "list"]:
            return 128, "fatal: not a git repository\n"
        raise AssertionError(f"no call expected: {argv}")


@pytest.fixture()
def host(tracker: Tracker, monkeypatch: pytest.MonkeyPatch) -> Host:
    made = Host(tracker.bd, tracker.project)
    made.install(monkeypatch)
    return made


def meta(tracker: Tracker, bead: str) -> dict:
    return tracker.bd.beads[bead].get("metadata", {})


def test_a_press_outside_the_tasks_state_runs_nothing_and_names_the_state(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    before, worktrees, agents = copy.deepcopy(tracker.bd.beads), dict(host.worktrees), copy.deepcopy(list(host.agents))
    calls = len(tracker.calls)
    for verb, named in (("start", "Start"), ("resume", "Resume"), ("reopen", "Reopen"), ("try_again", "Try again")):
        with pytest.raises(act.Refused, match=f"^{bead} is Working now; {named} is not one of its actions$"):
            act.step(tracker.project, verb, bead)
    # A Ready task is not stopped, and a closed one is not cancelled.
    ready = tracker.bd.create("not started")
    with pytest.raises(act.Refused, match="is Ready now; Stop is not one of its actions"):
        act.step(tracker.project, "stop", ready)
    assert tracker.bd.run(f'bd close {ready} --reason "done"') == 0
    with pytest.raises(act.Refused, match="is Done now; Cancel is not one of its actions"):
        act.step(tracker.project, "cancel", ready)
    assert tracker.bd.beads[bead] == before[bead] and len(tracker.calls) == calls
    assert host.worktrees == worktrees and list(host.agents) == agents and host.ran == []


@pytest.mark.parametrize("verb", ["claim", "unclaim"])
def test_claim_and_unclaim_are_no_longer_verbs(tracker: Tracker, verb):
    bead = tracker.bd.create("one task")
    before = copy.deepcopy(tracker.bd.beads)
    with pytest.raises(act.Refused, match="a step is one of"):
        act.step(tracker.project, verb, bead)
    assert verb not in act.CLIENT["verbs"] and tracker.calls == [] and tracker.bd.beads == before


def test_start_runs_the_chosen_harness_and_refuses_an_unknown_or_missing_one(tracker: Tracker, host: Host):
    # New task chose omp: a Start that names no harness runs it, and the record says so.
    chose = tracker.bd.create("one task", metadata={"av_harness": "g-omp"})
    assert act.step(tracker.project, "start", chose).done
    assert host.agent(chose)["harness"] == "g-omp" and meta(tracker, chose)["av_harness"] == "g-omp"
    # A Start that names one runs that one instead, and a task that chose none runs the default.
    named, plain = tracker.bd.create("named"), tracker.bd.create("plain")
    assert act.step(tracker.project, "start", named, harness="devin").done
    assert act.step(tracker.project, "start", plain).done
    assert (host.agent(named)["harness"], host.agent(plain)["harness"]) == ("devin", "codex")
    # A name that is not a row, and a row that cannot start here, are refused with why, and nothing is made.
    host.rows["devin"].why = "devin is not installed"
    other = tracker.bd.create("other")
    before, worktrees = copy.deepcopy(tracker.bd.beads), dict(host.worktrees)
    for harness, why in (("nope", "'nope' is no harness av starts; one of codex, devin, g-omp"), ("devin", "devin cannot start here: devin is not installed")):
        answer = act.step(tracker.project, "start", other, harness=harness)
        assert (answer.done, answer.said) == (False, f"Nothing started: {why}.")
    assert tracker.bd.beads == before and host.worktrees == worktrees and len(host.agents) == 3
    with pytest.raises(act.Refused):
        act.step(tracker.project, "start", other, harness=["codex"])


def test_two_starts_make_one_worktree_and_one_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    answers: list[act.Answer] = []
    run = act._bd

    # Both presses read the task as Ready; the second gets to bd first, while the first is on its way.
    def racing(project: Path, argv: list[str]) -> tuple[int, str]:
        if "--if-status" in argv and not answers:
            monkeypatch.setattr(act, "_bd", run)
            answers.append(act.step(tracker.project, "start", bead))
        return run(project, argv)

    monkeypatch.setattr(act, "_bd", racing)
    first = act.step(tracker.project, "start", bead)
    assert answers[0].done
    assert (first.done, first.said) == (False, f"{bead} already started: another press started it first.")
    assert list(host.worktrees) == [str(tracker.project / ".worktrees" / bead)] and len(host.agents) == 1
    assert tracker.bd.beads[bead]["status"] == "in_progress"


def test_a_start_whose_worktree_fails_puts_the_task_back(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    host.broken = "git worktree refused: fatal: invalid reference: origin/main"
    answer = act.step(tracker.project, "start", bead)
    assert (answer.done, answer.said) == (False, f"No worktree could be made, so {bead} is open again: {host.broken}")
    assert tracker.bd.beads[bead]["status"] == "open" and "av_branch" not in meta(tracker, bead)
    assert host.agents == {} and shown(tracker.project, bead) == "ready"


def test_a_failed_start_shows_its_cause_and_try_again_starts_it_again(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    host.fails = "Sign in to codex in a terminal, then try again."
    answer = act.step(tracker.project, "start", bead)
    assert not answer.done and host.fails == "" and "Sign in to codex in a terminal, then try again." in answer.said
    worktree = str(tracker.project / ".worktrees" / bead)
    # The worktree and the run stay, and the board says why the agent failed.
    assert list(host.worktrees) == [worktree] and meta(tracker, bead)["av_worktree"] == worktree
    assert "av_session" not in meta(tracker, bead) and shown(tracker.project, bead) == "failed"
    html = board.page_path(tracker.project).read_text()
    assert "Failed: Sign in to codex in a terminal, then try again." in html
    assert act.step(tracker.project, "try_again", bead).done
    agent = host.agent(bead)
    assert agent["worktree"] == worktree and agent["texts"][0].startswith(f"Task {bead}: one task")
    assert meta(tracker, bead)["av_session"] == agent["session"] and shown(tracker.project, bead) == "working"
    # A turn that failed later sends its message again to the agent that still runs.
    host.failed[bead] = "the model is overloaded"
    assert act.step(tracker.project, "try_again", bead).done
    assert host.agent(bead)["texts"] == [agent["texts"][0]] * 2


def test_only_trust_and_start_starts_an_untrusted_repository(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    host.rows["codex"].offer = {"folder": str(tracker.project)}
    answer = act.step(tracker.project, "start", bead)
    assert (answer.done, answer.said) == (False, f"Nothing started: codex does not trust {tracker.project} yet: Trust and start asks first.")
    # The folder changed since the page showed it: refused, naming the new one.
    host.rows["codex"].offer = {"folder": "/elsewhere"}
    answer = act.step(tracker.project, "trust_start", bead, folder=str(tracker.project))
    assert not answer.done and "now asks to trust /elsewhere, not the folder shown" in answer.said
    assert host.agents == {} and host.worktrees == {} and tracker.bd.beads[bead]["status"] == "open"
    assert act.step(tracker.project, "trust_start", bead, folder="/elsewhere").done
    assert host.agent(bead)["trust"] is True
    # Another harness asks nothing: the task's Trust and start runs it with no trust passed.
    other = tracker.bd.create("other")
    assert act.step(tracker.project, "trust_start", other, harness="devin").done
    assert host.agent(other)["trust"] is False


def test_resume_without_the_session_starts_fresh_from_notes_and_diff_and_says_so(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task", notes="Half way: the parser is done.")
    assert act.step(tracker.project, "start", bead).done
    first = host.agent(bead)["session"]
    assert act.step(tracker.project, "stop", bead).done
    for gone in ("cannot", "lost"):
        if gone == "cannot":
            host.resumable = False
        else:
            host.resumable, host.lost = True, {meta(tracker, bead)["av_session"]}
            assert act.step(tracker.project, "stop", bead).done
        answer = act.step(tracker.project, "resume", bead)
        assert answer.done and "The conversation could not be continued" in answer.said and "a fresh agent was briefed" in answer.said
        fresh = host.agent(bead)
        assert fresh["session"] != first and meta(tracker, bead)["av_session"] == fresh["session"]
        brief = fresh["texts"][0]
        assert "Half way: the parser is done." in brief and "lib/thing.py | 4 ++--" in brief and "could not be continued" in brief
        first = fresh["session"]


def test_cancel_closes_the_pull_and_the_worktree_and_keeps_the_branch(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    host.origin.add(f"task/{bead}")  # the agent pushed its branch and opened a pull request
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": "https://example.test/pull/7", "headRefName": f"task/{bead}"})
    assert shown(tracker.project, bead) == "working"
    plan = act.cancel_plan(tracker.project, bead)
    worktree = str(tracker.project / ".worktrees" / bead)
    assert plan == {"agent": True, "pull": {"number": 7, "url": "https://example.test/pull/7"}, "worktree": worktree, "kept": [],
                    "branch": f"task/{bead}"}
    assert host.ran == [] and len(host.agents) == 1  # the plan reads, and runs nothing
    answer = act.step(tracker.project, "cancel", bead)
    assert answer.done and "Pull request #7 was closed." in answer.said
    assert host.agents == {} and host.ran == [["gh", "pr", "close", "7"]] and host.worktrees == {}
    assert f"task/{bead}" in host.branches and f"task/{bead}" in host.origin
    assert tracker.bd.beads[bead]["close_reason"] == board.CANCEL_REASON and shown(tracker.project, bead) == "cancelled"


def test_cancel_keeps_a_dirty_worktree_and_names_its_files(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    worktree = str(tracker.project / ".worktrees" / bead)
    host.dirty[worktree] = ["lib/half.py", ".agent-local/notes.md"]
    assert act.cancel_plan(tracker.project, bead)["kept"] == ["lib/half.py", ".agent-local/notes.md"]
    answer = act.step(tracker.project, "cancel", bead)
    assert answer.done and "lib/half.py, .agent-local/notes.md" in answer.said
    assert list(host.worktrees) == [worktree] and shown(tracker.project, bead) == "cancelled"


def test_cancel_names_origin_only_when_it_has_the_branch(tracker: Tracker, host: Host):
    pushed, local = tracker.bd.create("pushed task"), tracker.bd.create("local task")
    for bead in (pushed, local):
        assert act.step(tracker.project, "start", bead).done
    host.origin.add(f"task/{pushed}")  # its agent pushed the branch; the other never did

    said = {bead: act.step(tracker.project, "cancel", bead).said for bead in (pushed, local)}

    assert f"Nothing was deleted on origin: task/{pushed} stays there too." in said[pushed]
    # The project's path is the test's directory, whose name holds the word: only the rest is read.
    assert "origin" not in said[local].replace(str(tracker.project), "") and f"its branch task/{local} was kept." in said[local]


# Merge with its clean-up: a task the board started, whose agent pushed its branch and opened pull 7 on it.
# The task has no external_ref: the board finds its pull by the branch its run names.


def opened(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch) -> str:
    """Start a task and have its agent push its branch and open pull 7 on it, open and mergeable at HEAD; the
    owner's passkey is registered. Answers the bead."""
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    host.origin.add(f"task/{bead}")
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})

    def view(project: Path, number: int) -> str | None:
        [pull] = [p for p in host.pulls if p["number"] == number]
        return json.dumps(pull | {"mergeable": "MERGEABLE", "baseRefName": "main", "headRefOid": HEAD})

    monkeypatch.setattr(pulls, "_view", view)
    ticket = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(ticket, origin=passkey.origin()), passkey.origin()) == ""
    return bead


def owners_passkey(head: str = HEAD, answer: object = "owner") -> str:
    """The challenge the panel's read of pull 7 at `head` answered, with the owner's assertion delivered to it,
    or `answer` when it is another (None delivers nothing)."""
    ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
    if answer == "owner":
        passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=1))
    elif answer is not None:
        passkey.deliver(ticket, answer)
    return ticket


def deleted(branch: str) -> list[str]:
    """The push that deletes `branch` on origin, while it is still at the head that merged."""
    return ["git", "push", f"--force-with-lease=refs/heads/{branch}:{HEAD}", "origin", "--delete", branch]


def pushed_deletes(host: Host) -> list[list[str]]:
    return [argv for argv in host.ran if argv[:2] == ["git", "push"]]


def test_a_task_merges_the_pull_its_branch_has(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    assert "external_ref" not in tracker.bd.beads[bead]
    assert act.pull_of(tracker.project, bead)["number"] == 7

    answer = act.merge(tracker.project, bead, 7, owners_passkey())

    assert answer.done and answer.said.startswith("Merged pull request #7. ")
    assert [argv for argv in host.ran if argv[0] == "gh"] == [MERGE_CALL]


def test_a_done_merge_ends_the_agent_and_removes_the_worktree_and_both_branches(tracker: Tracker, host: Host,
                                                                               monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    worktree, branch = str(tracker.project / ".worktrees" / bead), f"task/{bead}"
    assert len(host.agents) == 1 and list(host.worktrees) == [worktree]

    answer = act.merge(tracker.project, bead, 7, owners_passkey())

    assert answer.done
    assert host.agents == {} and host.worktrees == {} and branch not in host.branches and branch not in host.origin
    assert pushed_deletes(host) == [deleted(branch)]
    said = answer.said
    assert said.startswith("Merged pull request #7. Its agent was stopped. ")
    assert f"The worktree at {worktree} was removed and its branch {branch} deleted. " in said
    assert f"The branch {branch} was deleted on origin. " in said and said.endswith("not a git repository.")
    # The refresh the merge makes closes the task through the sweep's merged rule.
    assert shown(tracker.project, bead) == "done"


def test_a_merge_keeps_a_dirty_worktree_and_names_its_files(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    worktree, branch = str(tracker.project / ".worktrees" / bead), f"task/{bead}"
    host.dirty[worktree] = ["lib/half.py", ".agent-local/notes.md"]

    answer = act.merge(tracker.project, bead, 7, owners_passkey())

    assert answer.done and host.agents == {}
    assert list(host.worktrees) == [worktree] and branch in host.branches
    assert "lib/half.py, .agent-local/notes.md" in answer.said
    # Origin's branch holds nothing its base lacks once the pull merged: it goes all the same.
    assert branch not in host.origin and pushed_deletes(host) == [deleted(branch)]


@pytest.mark.parametrize("will_not_end", ["handed over", "process"])
def test_a_merge_whose_agent_will_not_end_keeps_the_worktree(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
                                                             will_not_end: str):
    bead = opened(tracker, host, monkeypatch)
    worktree, branch = str(tracker.project / ".worktrees" / bead), f"task/{bead}"
    if will_not_end == "handed over":
        assert act.step(tracker.project, "terminal", bead).done
        host.users[worktree] = [("codex", 5150)]  # the agent's own TUI, resumed in the user's terminal
    else:
        host.outliving.add(4242)  # the pid Host's release answers

    answer = act.merge(tracker.project, bead, 7, owners_passkey())

    assert answer.done and answer.said.startswith("Merged pull request #7. ")
    assert list(host.worktrees) == [worktree] and branch in host.branches
    assert f"still runs in {worktree}" in answer.said and "kept" in answer.said
    assert "was removed" not in answer.said


@pytest.fixture()
def real_using() -> Callable[[Path], Any]:
    """act._using as it is, before the host fixture replaces it: ask for it ahead of `host`."""
    return act._using


@pytest.mark.parametrize("clean_up", ["merge", "cancel"])
def test_clean_up_keeps_a_worktree_a_process_still_uses(real_using, tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch,
                                                        clean_up: str):
    monkeypatch.setattr(act, "_using", real_using)
    bead = opened(tracker, host, monkeypatch)
    worktree = tracker.project / ".worktrees" / bead
    (worktree / "src").mkdir()
    # A shell the user left in the worktree, as one is left after quitting the agent it ran.
    user = subprocess.Popen(["sleep", "60"], cwd=worktree / "src")
    try:
        answer = act.merge(tracker.project, bead, 7, owners_passkey()) if clean_up == "merge" else act.step(tracker.project, "cancel", bead)
    finally:
        user.kill()
        user.wait()

    assert answer.done, answer.said
    assert list(host.worktrees) == [str(worktree)] and worktree.is_dir() and "was removed" not in answer.said
    assert f"sleep (pid {user.pid}) still runs in {worktree}" in answer.said
    # With that process gone, nothing keeps it.
    assert act._using(worktree) == []


def test_a_mac_is_asked_libproc_for_the_processes_in_a_worktree(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """The Mac reads what lsof's `-d cwd` reads, through libproc: only this machine's suites can run it."""
    worktree = (tmp_path / "one").resolve()
    (worktree / "src").mkdir(parents=True)
    monkeypatch.setattr(act.sys, "platform", "darwin")
    monkeypatch.setattr(act, "_mac_processes", lambda: [
        (os.getpid(), "python", str(worktree)),  # this server itself, which never keeps its own worktree
        (5150, "codex", str(worktree / "src")),  # a TUI an attach command left running in it
        (5151, "vim", str(tmp_path.resolve())),  # beside it, not in it
        (5152, "sleep", str(worktree) + "sibling"),  # a name that shares its prefix
    ])
    assert act._using(worktree) == [("codex", 5150)]


def test_a_mac_that_cannot_load_libproc_says_so(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    def missing() -> list[tuple[int, str, str]]:
        raise OSError("dlopen(libproc.dylib): no such file")

    monkeypatch.setattr(act.sys, "platform", "darwin")
    monkeypatch.setattr(act, "_mac_processes", missing)
    assert act._using(tmp_path) == "av could not list the processes that work in it: dlopen(libproc.dylib): no such file"


def test_a_platform_with_no_process_scan_names_itself(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    monkeypatch.setattr(act.sys, "platform", "win32")
    assert act._using(tmp_path) == "av cannot see which processes work in it on win32"


@pytest.mark.parametrize("not_done", ["a failed check", "a refused passkey", "gh's error"])
def test_a_merge_that_did_not_answer_done_cleans_up_nothing(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, not_done):
    bead = opened(tracker, host, monkeypatch)
    answer: object = "owner"
    if not_done == "a failed check":
        host.pulls[0]["isDraft"] = True
    elif not_done == "a refused passkey":
        answer = {}
    else:
        run = host.run
        monkeypatch.setattr(act, "_run", lambda cwd, argv, timeout: (1, "X not mergeable\n") if argv[0] == "gh" else run(cwd, argv, timeout))
    before = (copy.deepcopy(host.agents), dict(host.worktrees), set(host.branches), set(host.origin))

    said = act.merge(tracker.project, bead, 7, owners_passkey(answer=answer))

    assert not said.done
    assert (host.agents, host.worktrees, host.branches, host.origin) == before
    assert pushed_deletes(host) == [] and not any(argv[:2] == ["git", "worktree"] for argv in host.ran)


# Allow and Deny: acp itself runs each task's agent, a fake one per bead (fake_acp.py), over Host's runs and gh.
_ACP = {name: getattr(acp, name) for name in ("start", "stop", "resume", "send", "holds", "statuses", "release")}


class Agents:
    """The fake agent of each bead, made at its start, each numbering its permission requests apart."""

    def __init__(self, project: Path) -> None:
        self.project = project
        self.fakes: dict[str, FakeAgent] = {}

    def spawn(self, row, cwd):
        bead = Path(cwd).name
        if bead not in self.fakes:
            self.fakes[bead] = FakeAgent(session=f"sess-{bead}", first_request=1001 + 100 * len(self.fakes))
        return self.fakes[bead].spawn(row, cwd)

    def status(self, bead: str) -> dict:
        return acp.statuses(self.project).get(bead) or {}

    def until(self, what: str, held) -> None:
        end = time.monotonic() + 5
        while not held():
            assert time.monotonic() < end, f"not within 5 s: {what}"
            time.sleep(0.005)

    def waiting(self, bead: str) -> dict:
        """The permission request `bead`'s agent waits on, once it does."""
        self.until(f"{bead} waits on a permission", lambda: self.status(bead).get("status") == "waiting")
        return self.status(bead)["request"]

    def answers(self, bead: str) -> list:
        return [said for method, said in self.fakes[bead].seen if method == "answer"]


@pytest.fixture()
def agents(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    made = Agents(tracker.project)
    for name, real in _ACP.items():
        monkeypatch.setattr(acp, name, real)
    monkeypatch.setattr(acp, "_HOST", True)
    monkeypatch.setattr(acp, "_spawn", made.spawn)
    yield made
    acp.end_all(0.5)


def test_allow_and_deny_answer_the_open_request(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("ASK before deleting the build")
    assert act.step(tracker.project, "start", bead).done
    request = agents.waiting(bead)
    agents.until("the board shows Needs you", lambda: shown(tracker.project, bead) == "needs_you")

    answer = act.step(tracker.project, "allow", bead, request=str(request["id"]))

    assert answer.done and agents.answers(bead) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}]
    agents.until("the turn goes on to its end", lambda: agents.status(bead) == {"status": "idle"})
    acp.send(meta(tracker, bead)["av_session"], "ASK again")
    request = agents.waiting(bead)
    assert act.step(tracker.project, "deny", bead, request=str(request["id"])).done
    assert agents.answers(bead)[1:] == [{"outcome": {"outcome": "selected", "optionId": "no"}}]


def test_a_permission_asked_once_the_pull_is_open_is_still_answered(tracker: Tracker, host: Host, agents: Agents):
    bead = tracker.bd.create("ASK before deleting the build")
    assert act.step(tracker.project, "start", bead).done
    request = agents.waiting(bead)
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})

    answer = act.step(tracker.project, "allow", bead, request=str(request["id"]))

    assert answer.done and agents.answers(bead) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}]
    assert shown(tracker.project, bead) == "in_review"


def test_a_failed_agent_of_a_task_in_review_is_tried_again(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    sent = list(host.agent(bead)["texts"])
    host.pulls.append({"number": 7, "state": "OPEN", "isDraft": False, "url": URL, "title": "t", "headRefName": f"task/{bead}"})
    host.failed[bead] = "the model is overloaded"

    answer = act.step(tracker.project, "try_again", bead)

    assert answer.done and host.agent(bead)["texts"] == sent * 2 and shown(tracker.project, bead) == "in_review"
    # A Reply is not offered while it is failed: Try again is what reaches the agent.
    with pytest.raises(act.Refused, match=f"^{bead} is In review now; Reply is not one of its actions$"):
        act.reply(tracker.project, bead, "Go on.")


def test_a_stale_or_foreign_request_id_answers_nothing(tracker: Tracker, agents: Agents):
    one, other = tracker.bd.create("ASK one"), tracker.bd.create("ASK other")
    assert act.step(tracker.project, "start", one).done and act.step(tracker.project, "start", other).done
    first, theirs = agents.waiting(one), agents.waiting(other)
    assert str(first["id"]) != str(theirs["id"])

    # Another task's request, and a press that names none.
    with pytest.raises(act.Refused, match=f"^{act.NOT_OPEN}"):
        act.step(tracker.project, "allow", one, request=str(theirs["id"]))
    for named in (None, "", 1001, ["1001"]):
        with pytest.raises(act.Refused, match="names the permission request the card showed"):
            act.step(tracker.project, "allow", one, request=named)
    # Answered: the same press again finds it gone.
    assert act.step(tracker.project, "allow", one, request=str(first["id"])).done
    agents.until("the turn ends", lambda: agents.status(one) == {"status": "idle"})
    with pytest.raises(act.Refused, match=f"^{act.NOT_OPEN}; {one} is Needs you now$"):
        act.step(tracker.project, "allow", one, request=str(first["id"]))
    # A newer request: the card that was read named the old one.
    acp.send(meta(tracker, one)["av_session"], "ASK again")
    newer = agents.waiting(one)
    with pytest.raises(act.Refused, match=f"^{act.NOT_OPEN}"):
        act.step(tracker.project, "deny", one, request=str(first["id"]))
    # Withdrawn by a Stop: the card's id answers nothing more.
    assert act.step(tracker.project, "stop", one).done
    with pytest.raises(act.Refused, match=f"^{act.NOT_OPEN}; {one} is Stopped now$"):
        act.step(tracker.project, "allow", one, request=str(newer["id"]))

    assert agents.answers(one) == [{"outcome": {"outcome": "selected", "optionId": "yes"}}, {"outcome": {"outcome": "cancelled"}}]
    assert agents.answers(other) == [] and agents.status(other)["request"] == theirs


# Reply and View changes. A Reply is page text: it reaches the task's agent only as a chat request filed on the
# task's subject, the path a comment takes, and a Stopped task's agent is resumed for it.


def filed(project: Path, bead: str) -> list:
    """The requests filed on a task's thread, oldest first."""
    return list(threads.Thread(board.task_subject(project, bead)).requests.values())


def test_a_reply_reaches_its_tasks_session_and_no_other(tracker: Tracker, host: Host):
    one, other = tracker.bd.create("one task"), tracker.bd.create("other task")
    assert act.step(tracker.project, "start", one).done and act.step(tracker.project, "start", other).done
    briefs = {bead: list(host.agent(bead)["texts"]) for bead in (one, other)}

    answer = act.reply(tracker.project, one, "Use the second parser, not the first.")

    assert answer["done"] and answer["agentConnected"]
    [request] = filed(tracker.project, one)
    assert (request.kind, request.text, request.delivered) == ("chat", "Use the second parser, not the first.", True)
    assert filed(tracker.project, other) == []
    assert threads.Thread(deliver.canonical(str(board.page_path(tracker.project)))).requests == {}
    # The task's agent took it as its next prompt; the other agent was told nothing.
    sent = host.agent(one)["texts"]
    assert sent[:-1] == briefs[one] and "comment: Use the second parser, not the first." in sent[-1]
    assert host.agent(other)["texts"] == briefs[other]


def test_a_reply_outside_the_states_that_offer_it_files_nothing(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    ready, held, done, asks = (tracker.bd.create(title) for title in ("ready", "held", "done", "asks"))
    assert tracker.bd.run(f"bd update {held} --claim") == 0
    assert tracker.bd.run(f'bd close {done} --reason "done"') == 0
    assert act.step(tracker.project, "start", asks).done
    # Its agent asks a permission: Allow and Deny answer it, and a Reply would talk past the open request.
    options = [{"optionId": "y", "kind": "allow_once"}, {"optionId": "n", "kind": "reject_once"}]
    card = acp.card(7, {"title": "Run it", "kind": "execute", "rawInput": {"command": "rm -rf build"}}, options)
    live = acp.statuses
    monkeypatch.setattr(acp, "statuses", lambda project: live(project) | {asks: {"status": "waiting", "request": card}})
    sent = list(host.agent(asks)["texts"])

    for bead, state in ((ready, "Ready"), (held, "Held"), (done, "Done"), (asks, "Needs you")):
        with pytest.raises(act.Refused, match=f"^{bead} is {state} now; Reply is not one of its actions$"):
            act.reply(tracker.project, bead, "Go on.")
        assert filed(tracker.project, bead) == [], bead
    assert host.agent(asks)["texts"] == sent


def test_a_reply_to_a_stopped_task_resumes_its_session_with_the_reply(tracker: Tracker, agents: Agents):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    agents.until("the brief's turn ends", lambda: agents.status(bead).get("status") == "idle")
    assert act.step(tracker.project, "stop", bead).done and shown(tracker.project, bead) == "stopped"
    fake = agents.fakes[bead]

    answer = act.reply(tracker.project, bead, "Please WAIT for the parser tests before you push.")

    assert answer["done"] and answer["agentConnected"], answer
    agents.until("the reply is prompted", lambda: len(fake.prompts()) == 2)
    resumed = [params["sessionId"] for method, params in fake.seen if method in ("session/resume", "session/load")]
    assert resumed == [session] and meta(tracker, bead)["av_session"] == session
    # The reply is the resumed agent's next message: no other prompt came between.
    assert "comment: Please WAIT for the parser tests before you push." in fake.prompts()[-1]
    [request] = filed(tracker.project, bead)
    assert request.delivered
    agents.until("the board shows Working", lambda: shown(tracker.project, bead) == "working")
    fake.release()


# Copy attach command: the server lets go of the session and answers the command that takes it up in a terminal.


def test_copy_attach_command_hands_the_session_over(tracker: Tracker, host: Host, agents: Agents):
    bead = tracker.bd.create("WAIT on the parser tests")
    assert act.step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    agents.until("the brief's turn runs", lambda: agents.status(bead).get("status") == "working")
    fake = agents.fakes[bead]

    answer = act.step(tracker.project, "terminal", bead)

    assert answer.done, answer.said
    worktree = str(tracker.project / ".worktrees" / bead)
    # A subshell: the user's own shell never moves into the worktree, so clean-up does not find it there later.
    assert answer.said == f"(cd '{worktree}' && codex resume {session})"
    # The server's agent ended before the answer: one process writes the session at a time.
    assert "session/cancel" in fake.methods() and fake.process.ended.is_set() and not acp.holds(session)
    assert meta(tracker, bead)["av_terminal"] == "copied"
    assert host.rex == [] and len(fake.spawned) == 1
    assert shown(tracker.project, bead) != "working" and "Handed to a terminal" in board.page_path(tracker.project).read_text()


def test_the_attach_command_quotes_the_worktree_for_a_shell(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    odd = tracker.project / "it's here; rm -rf ~"
    odd.mkdir()
    monkeypatch.setattr(runs, "make", lambda project, bead: runs.Run(str(odd), f"task/{bead}", "main"))
    assert act.step(tracker.project, "start", bead).done

    answer = act.step(tracker.project, "terminal", bead)

    session = meta(tracker, bead)["av_session"]
    assert answer.done and shlex.split(answer.said) == ["(cd", str(odd), "&&", "codex", "resume", f"{session})"]


def test_a_session_id_a_shell_would_read_is_refused(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    tracker.bd.beads[bead]["metadata"]["av_session"] = "s-1; rm -rf ~"
    host.end_all()

    answer = act.step(tracker.project, "terminal", bead)

    assert not answer.done and "not one a shell can be given" in answer.said and "rm -rf" not in answer.said
    assert "av_terminal" not in meta(tracker, bead)


def test_copy_attach_command_again_answers_the_same_command(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    first = act.step(tracker.project, "terminal", bead)

    again = act.step(tracker.project, "terminal", bead)

    assert first.done and again.done and again.said == first.said and host.agents == {}
    assert meta(tracker, bead)["av_terminal"] == "copied"


def test_resume_takes_a_handed_off_task_back(tracker: Tracker, host: Host):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    session = meta(tracker, bead)["av_session"]
    assert act.step(tracker.project, "terminal", bead).done

    answer = act.step(tracker.project, "resume", bead)

    assert answer.done and host.agent(bead)["session"] == session and host.agent(bead).get("resumed")
    assert "av_terminal" not in meta(tracker, bead) and shown(tracker.project, bead) == "working"


# act._run as it is, before a fixture replaces it: View changes reads a real repository's diff.
_REAL_RUN = act._run


def git(where: Path, *args: str) -> str:
    who = ["-c", "user.name=t", "-c", "user.email=t@example.test"]
    return subprocess.run(["git", *who, *args], cwd=where, check=True, capture_output=True, text=True).stdout


def files_of(tree: Path) -> dict[str, bytes]:
    """The files of a worktree and what each holds, git's own directory left out: git status refreshes its index."""
    return {str(f.relative_to(tree)): f.read_bytes() for f in sorted(tree.rglob("*")) if f.is_file() and ".git" not in f.relative_to(tree).parts}


def test_view_changes_shows_the_live_diff_bound_to_the_tasks_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    worktree = Path(meta(tracker, bead)["av_worktree"])
    # The task's worktree as runs makes one, on its branch cut from origin's main: one change committed, one not.
    git(worktree, "init", "--quiet", "-b", f"task/{bead}")
    (worktree / "parser.py").write_text("def parse():\n    return 'old parser'\n")
    (worktree / "cli.py").write_text("def main():\n    return 'old cli'\n")
    git(worktree, "add", ".")
    git(worktree, "commit", "--quiet", "-m", "base")
    git(worktree, "update-ref", "refs/remotes/origin/main", "HEAD")
    (worktree / "parser.py").write_text("def parse():\n    return 'committed parser'\n")
    git(worktree, "commit", "--quiet", "-am", "the agent's commit")
    (worktree / "cli.py").write_text("def main():\n    return 'uncommitted cli'\n")
    before, status = files_of(worktree), git(worktree, "status", "--porcelain", "--ignored")
    monkeypatch.setattr(act, "_run", _REAL_RUN)

    answer = act.view_changes(tracker.project, bead)

    assert answer["done"], answer
    page = Path(board.task_subject(tracker.project, bead)).with_name(f"{bead}-diff.html")
    html = page.read_text()
    assert "committed parser" in html and "uncommitted cli" in html and "old parser" in html
    # The page answered is that file's, and its thread is bound to the session the task's subject is.
    [page_id] = [pid for pid, row in registry.load_pages().items() if row == deliver.canonical(str(page))]
    assert f"/p/{core.sign(page_id)}/" in answer["url"]
    assert registry.bound(deliver.canonical(str(page))) == meta(tracker, bead)["av_session"]
    assert registry.bound(deliver.canonical(str(page))) == registry.bound(board.task_subject(tracker.project, bead))
    # Nothing was written in the worktree: a file there under .agent-local/ would keep it at a teardown.
    assert files_of(worktree) == before and git(worktree, "status", "--porcelain", "--ignored") == status



def test_the_origin_check_asks_the_projects_real_origin(tmp_path: Path):
    project, bare = tmp_path / "project", tmp_path / "origin.git"
    project.mkdir()
    git(project, "init", "--quiet", "-b", "main")
    git(project, "commit", "--quiet", "--allow-empty", "-m", "start")
    git(project, "branch", "task/p-1")
    git(tmp_path, "clone", "--quiet", "--bare", str(project), str(bare))  # origin holds main and task/p-1
    git(project, "branch", "task/p-2")  # made after the clone: origin never had it
    git(project, "remote", "add", "origin", str(bare))

    found = {branch: act._on_origin(project, branch) for branch in ("task/p-1", "task/p-2", "task/p")}

    assert found == {"task/p-1": True, "task/p-2": False, "task/p": False}
    git(project, "remote", "remove", "origin")
    assert act._on_origin(project, "task/p-1") is False  # no origin to ask holds nothing


# New task: the one press whose page text reaches a call, as the values of bd create's options.


def made(tracker: Tracker, before: set[str]) -> dict:
    """The one bead the tracker holds now that it did not hold in `before`."""
    [bead] = set(tracker.bd.beads) - before
    return tracker.bd.beads[bead]


def test_new_task_lands_in_ready_with_its_title_and_details(tracker: Tracker, host: Host):
    tracker.bd.create("already there")
    before = set(tracker.bd.beads)

    answer = act.create(tracker.project, "Parse the config", "Read it from\n~/.config/x.toml, then check it.")

    bead = made(tracker, before)
    assert (bead["title"], bead["description"], bead["status"], bead["issue_type"]) == (
        "Parse the config", "Read it from\n~/.config/x.toml, then check it.", "open", "task")
    assert answer["done"] and answer["bead"] == bead["id"] and bead["id"] in answer["said"]
    # The press refreshed the board, where the new task shows Ready.
    assert shown(tracker.project, bead["id"]) == "ready"


def test_new_task_keeps_a_chosen_harness_for_its_start(tracker: Tracker, host: Host):
    chosen = act.create(tracker.project, "with omp", "", "g-omp")["bead"]
    plain = act.create(tracker.project, "with the default", "", "")["bead"]
    codex = act.create(tracker.project, "codex by name", "", "codex")["bead"]

    assert meta(tracker, chosen) == {"av_harness": "g-omp"}
    # The default, picked as Default or by its name, is no choice to keep.
    assert meta(tracker, plain) == {} and meta(tracker, codex) == {}
    # Start's picker preselects what New task kept.
    assert act.start_plan(tracker.project, chosen)["chosen"] == "g-omp"
    assert act.start_plan(tracker.project, plain)["chosen"] == "codex"


@pytest.mark.parametrize("title", ["-rf", "--help", "--status=closed"])
def test_a_title_that_looks_like_a_flag_is_only_a_title(tracker: Tracker, host: Host, title: str):
    other = tracker.bd.create("already there")
    before, kept = set(tracker.bd.beads), copy.deepcopy(tracker.bd.beads[other])

    answer = act.create(tracker.project, title, "plain details")

    bead = made(tracker, before)
    assert answer["done"] and (bead["title"], bead["description"], bead["status"]) == (title, "plain details", "open")
    assert "metadata" not in bead and tracker.bd.beads[other] == kept


def test_a_title_or_details_outside_the_rules_create_nothing(tracker: Tracker, host: Host):
    before = copy.deepcopy(tracker.bd.beads)
    refused = [
        ("", "d", None, "a new task needs a title"),
        ("   ", "d", None, "a new task needs a title"),
        (None, "d", None, "a new task needs a title"),
        ("x" * 201, "d", None, "a task's title holds at most 200 characters"),
        ("one\ntwo", "d", None, "a task's title is one line: no line break or other control character"),
        ("tab\there", "d", None, "a task's title is one line: no line break or other control character"),
        ("ok", "x" * 10_001, None, "a task's details hold at most 10000 characters"),
        ("ok", ["d"], None, "a task's details are text"),
        ("ok", "d", "nope", "'nope' is no harness av starts; one of codex, devin, g-omp"),
        ("ok", "d", ["codex"], "is no harness av starts"),
    ]
    for title, details, harness, rule in refused:
        with pytest.raises(act.Refused, match=re.escape(rule)):
            act.create(tracker.project, title, details, harness)
    assert tracker.calls == [] and tracker.bd.beads == before
    # A title and details at their caps exactly are taken.
    answer = act.create(tracker.project, "x" * 200, "y" * 10_000)
    assert answer["done"] and tracker.bd.beads[answer["bead"]]["title"] == "x" * 200


REAL_BD, REAL_RUN = act._bd, act._run  # bd's own runner and the process it starts, before a fixture replaces them


def test_new_task_reaches_bd_as_argv_never_through_a_shell(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    started: list[tuple[Any, dict]] = []

    def run(argv: Any, **options: Any) -> subprocess.CompletedProcess:
        started.append((argv, options))
        return subprocess.CompletedProcess(argv, 0, "t-9\n", "")

    monkeypatch.setattr(act, "_bd", REAL_BD)
    monkeypatch.setattr(act, "_run", REAL_RUN)
    monkeypatch.setattr(subprocess, "run", run)
    title, details = "a; rm -rf ~ && $(echo hi) `id`", "two words\n'quoted' \"and\" $HOME | cat"

    answer = act.create(tracker.project, title, details, "g-omp")

    [(argv, options)] = started
    assert isinstance(argv, list) and not options.get("shell") and argv[:2] == ["bd", "create"]
    assert argv[argv.index("--title") + 1] == title and argv[argv.index("--description") + 1] == details
    assert json.loads(argv[argv.index("--metadata") + 1]) == {"av_harness": "g-omp"}
    assert options["cwd"] == tracker.project and answer["done"] and answer["bead"] == "t-9"


def test_a_create_bd_cannot_answer_is_an_answer(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    before = copy.deepcopy(tracker.bd.beads)

    def refuses(project: Path, argv: list[str]) -> tuple[int, str]:
        return 1, "Error: database is locked\n"

    def missing(project: Path, argv: list[str]) -> tuple[int, str]:
        raise FileNotFoundError(2, "No such file or directory", "bd")

    def slow(project: Path, argv: list[str]) -> tuple[int, str]:
        raise subprocess.TimeoutExpired(argv, act.TIMEOUT)

    def silent(project: Path, argv: list[str]) -> tuple[int, str]:
        return 0, "Created issue\n"

    said: dict[str, str] = {}
    for runner in (refuses, missing, slow, silent):
        monkeypatch.setattr(act, "_bd", runner)
        answer = act.create(tracker.project, "a task", "details")
        assert not answer["done"] and answer["bead"] == "", runner.__name__
        said[runner.__name__] = answer["said"]
    assert said["refuses"] == "Nothing created: Error: database is locked"
    assert said["missing"].startswith("Nothing created: bd could not be started")
    assert said["slow"] == f"Nothing created: bd did not answer within {act.TIMEOUT} seconds"
    assert said["silent"].startswith("bd printed no bead id ('Created issue')")
    assert tracker.bd.beads == before


# What bd refuses is said, and leaves no agent the board cannot reach.


def test_a_session_bd_will_not_record_ends_its_agent_and_says_so(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, capsys):
    bead = tracker.bd.create("one task")

    def refuses_the_session(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if any(word.startswith("av_session=") for word in argv):
            return 1, "Error: database is locked"
        return tracker.bd.run(argv), ""

    monkeypatch.setattr(runs, "_run", refuses_the_session)

    answer = act.step(tracker.project, "start", bead)

    # Stop, Reply and Cancel find a task's agent by the session in its record: one with none there is not left running.
    assert host.agents == {} and "av_session" not in meta(tracker, bead)
    assert not answer.done and "bd would not record its session (bd update refused: Error: database is locked)" in answer.said
    assert answer.said.endswith("Resume starts it again.") and shown(tracker.project, bead) == "stopped"
    assert f"av: {bead}: its agent was stopped" in capsys.readouterr().out
    # Once bd answers again, Resume starts a fresh agent, and its session is recorded.
    monkeypatch.setattr(runs, "_run", lambda cwd, argv, timeout: (tracker.bd.run(argv), ""))
    assert act.step(tracker.project, "resume", bead).done
    assert meta(tracker, bead)["av_session"] == host.agent(bead)["session"] and shown(tracker.project, bead) == "working"


def test_a_run_bd_will_not_record_says_what_became_of_the_task(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(runs, "_run", lambda cwd, argv, timeout: (1, "Error: database is locked"))
    bead = tracker.bd.create("one task")

    answer = act.step(tracker.project, "start", bead)

    assert not answer.done and host.agents == {} and host.worktrees == {}
    assert f"so nothing was started, and {bead} is open again." in answer.said and tracker.bd.beads[bead]["status"] == "open"
    assert "was removed and its branch" in answer.said
    # A bd that will not set the task back either: the answer says it is still in progress, as the tracker has it.
    other, run = tracker.bd.create("other"), tracker.run
    stuck = lambda project, argv: (1, "Error: database is locked") if argv[-2:] == ["--if-status", "in_progress"] else run(project, argv)  # noqa: E731
    monkeypatch.setattr(act, "_bd", stuck)
    answer = act.step(tracker.project, "start", other)
    assert not answer.done and f"{other} is still in progress: bd could not set it back." in answer.said
    assert tracker.bd.beads[other]["status"] == "in_progress"


def test_a_hand_off_bd_will_not_forget_is_said(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    assert act.step(tracker.project, "terminal", bead).done and meta(tracker, bead)["av_terminal"] == "copied"

    def keeps_the_hand_off(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        return (1, "Error: database is locked") if "--unset-metadata" in argv else (tracker.bd.run(argv), "")

    monkeypatch.setattr(runs, "_run", keeps_the_hand_off)

    answer = act.step(tracker.project, "resume", bead)

    # The agent is back, and the answer says the record still reads handed off, and what forgets it.
    assert answer.done and host.agent(bead)["resumed"] and meta(tracker, bead)["av_terminal"] == "copied"
    assert "could not be forgotten (bd update refused: Error: database is locked)" in answer.said


def test_a_cancel_of_a_start_that_then_fails_stops_no_later_agent(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = tracker.bd.create("one task")
    begun, over = threading.Event(), threading.Event()
    start, statuses = host.start, host.statuses

    def slow_then_refused(project, task, worktree, brief, harness, trust=False, on_change=None, on_alive=None):
        begun.set()
        over.wait(5)
        return acp.Refusal("Sign in to codex in a terminal, then try again.")

    monkeypatch.setattr(acp, "start", slow_then_refused)
    monkeypatch.setattr(acp, "statuses", lambda project: statuses(project) | ({} if over.is_set() else {bead: {"status": "starting"}}))
    answers: list[act.Answer] = []
    # The Start press answers once its start is over, so when its thread ends the start has come to nothing.
    press = threading.Thread(target=lambda: answers.append(act.step(tracker.project, "start", bead)))
    press.start()
    assert begun.wait(5)

    cancelled = act.step(tracker.project, "cancel", bead)

    assert cancelled.done and "Its agent was still starting: it is stopped once it has started." in cancelled.said
    over.set()
    press.join(5)
    assert [a.done for a in answers] == [False] and "Sign in to codex" in answers[0].said and host.agents == {}
    # The cancellation ended with the start it was for: the agent a later Resume starts keeps running.
    monkeypatch.setattr(acp, "start", start)
    assert act.step(tracker.project, "reopen", bead).done
    resumed = act.step(tracker.project, "resume", bead)
    assert resumed.done and "a fresh agent was briefed" in resumed.said
    assert meta(tracker, bead)["av_session"] == host.agent(bead)["session"] and shown(tracker.project, bead) == "working"


# Every test of this module starts no process but the two that read a real repository (its diff, and its origin) and
# the one that leaves a real process in a worktree.
for _name, _test in list(globals().items()):
    if _name.startswith("test_") and _name not in ("test_view_changes_shows_the_live_diff_bound_to_the_tasks_agent",
                                                   "test_the_origin_check_asks_the_projects_real_origin",
                                                   "test_clean_up_keeps_a_worktree_a_process_still_uses"):
        pytest.mark.pure(_test)


def test_a_reattached_agent_keeps_its_heartbeat(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(act, "_now", lambda: tracker.bd.now)
    bead = tracker.bd.create("one task")
    assert act.step(tracker.project, "start", bead).done
    held = host.agent(bead)
    host.end_all()  # the server hands over: every agent it held ends
    changed: list[Path] = []

    got = act.reattach(tracker.project, bead, held["harness"], held["session"], Path(held["worktree"]), changed.append)

    assert got == "load"
    back = host.agent(bead)
    assert back["session"] == held["session"] and back["texts"] == [""]  # continued with no prompt
    tracker.bd.pass_time(minutes=61)
    before = tracker.bd.beads[bead]["updated_at"]
    back["alive"](bead)
    assert tracker.bd.beads[bead]["updated_at"] != before
    assert meta(tracker, bead)["av_touched"] == tracker.bd.now.isoformat()
