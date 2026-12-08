"""act/landing.py: the pull a task tracks, the checks and the passkey before gh's one merge call, the fast-forward
of the primary checkout after it, and the clean-up of a merged task's agent, worktree and branches."""

import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from act_support import HEAD, Host, Repo
from avlib import act, passkey
from avlib.act import landing as landing_mod

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))
import copy
import json
import subprocess

import make_fixtures
from act_support import FORWARDED, Tracker, kept_pulls, opened, owners_passkey, shown
from avlib import board
from fake_bd import answer_reads

pytestmark = pytest.mark.pure


def test_passkey_confirmed_head_is_passed_to_managed_merge(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    # The shared engine merges the exact head the passkey authorized; AV hands it over, then cleans up.
    seen: dict[str, Any] = {}

    def merge(project: Path, pr: str, base: str, head: str, repo: str) -> Any:
        seen.update(project=project, pr=pr, base=base, head=head, repo=repo)
        return type("Result", (), {"merged": True, "said": "Merged pull request #7"})()

    monkeypatch.setattr(landing_mod.managed_merge, "merge", merge)
    monkeypatch.setattr(landing_mod, "_cleaned", lambda project, issue, head: (["Its agent was stopped."], ""))
    monkeypatch.setattr(landing_mod, "fast_forward", lambda project, base: "The checkout was fast-forwarded.")
    monkeypatch.setattr(landing_mod.hooks, "task_ended", lambda project, issue, kind, kept: [])
    answer = landing_mod._merged(tmp_path, {"number": 7, "repo": "o/r", "base": "main", "head": HEAD}, {})
    assert answer.done
    # The repo comes from the pull, so the engine need not ask gh for it (and cannot in a test sandbox).
    assert seen == {"project": tmp_path, "pr": "7", "base": "main", "head": HEAD, "repo": "o/r"}


# The calls a confirmed merge of pull 7 into main makes, written out: the fetch of its base and its head
# into no local branch, whether the head contains the base, and the one merge call, for that number and
# the head commit that was checked.
FETCH = ["git", "fetch", "--quiet", "--no-tags", "origin", "+refs/heads/main:refs/remotes/origin/main", "refs/pull/7/head"]
CONTAINS = ["git", "merge-base", "--is-ancestor", "refs/remotes/origin/main", HEAD]
MERGE_CALL = ["gh", "pr", "merge", "7", "--merge", "--match-head-commit", HEAD]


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


def test_the_pull_a_task_tracks_is_read_from_gh(repo: Repo):
    plan = act.merge_plan(repo.project, repo.task)
    step = plan.pop("passkey")
    assert plan == {"repo": "o/r", "base": "main", "number": 7, "title": "Add the thing", "state": "open",
                    "mergeable": "MERGEABLE", "head": HEAD, "checks": [], "blocked": ""}
    # The challenge a Confirm's window answers is bound to the pull's repo, number and head.
    assert passkey.bound(step["ticket"]) == ("merge", ("o/r", 7, HEAD))
    assert repo.reads == [7] and repo.calls == []
    # A pull gh cannot read is said, and so is a task that tracks none; neither runs anything.
    repo.pull = None
    with pytest.raises(act.Refused, match="gh could not read pull request #7"):
        act.merge_plan(repo.project, repo.task)
    plain = repo.bd.create("no pull")
    with pytest.raises(act.Refused, match="tracks no pull request"):
        act.merge_plan(repo.project, plain)
    with pytest.raises(act.Refused, match="holds no such bead"):
        act.merge_plan(repo.project, repo.task[:-1])
    assert repo.reads == [7, 7] and repo.calls == []


def test_a_tracker_that_cannot_be_read_is_said_before_any_merge(repo: Repo, monkeypatch: pytest.MonkeyPatch):
    read = repo.tracker.read
    answer_reads(monkeypatch, lambda project, *args: None if args == ("export",) else read(project, *args))
    with pytest.raises(act.Refused, match="the project's tracker could not be read"):
        act.merge_plan(repo.project, repo.task)
    assert repo.reads == [] and repo.calls == []



def test_a_confirmed_merge_runs_the_one_merge_call_for_the_shown_number(repo: Repo):
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert answer.done and answer.said.startswith("merged it. ")
    # In the project, each under a timeout, the merge call once and after both checks.
    assert repo.calls[:2] == [(repo.project, FETCH, 30), (repo.project, CONTAINS, 15)]
    assert repo.merges() == [MERGE_CALL]
    assert repo._merge_at == 2, "the merge ran between the two checks and whatever followed them"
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
    assert (answer.done, answer.said) == (False, f"Not merged. {words}")
    assert repo.merges() == [MERGE_CALL]
    # A long answer is cut, and a gh that refuses and prints nothing still gets words.
    repo.outcomes["merge"] = (1, "x" * 5000)
    assert len(act.merge(repo.project, repo.task, 7, repo.confirmed()).said) == len("Not merged. ") + 500
    repo.outcomes["merge"] = (1, "")
    assert act.merge(repo.project, repo.task, 7, repo.confirmed()).said == "Not merged. gh exited 1"
    repo.outcomes["merge"] = FileNotFoundError(2, "No such file or directory", "gh")
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert not answer.done and answer.said.startswith("Not merged. gh could not be started")
    # Out of time, gh may have merged it or not: the answer does not claim either.
    repo.outcomes["merge"] = subprocess.TimeoutExpired(["gh"], 60)
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert not answer.done and "gh did not answer within 180 seconds" in answer.said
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


def test_merge_ceremony_after_preflight(repo: Repo):
    plan = act.merge_plan(repo.project, repo.task)
    assert plan["blocked"] == "" and plan["mergeable"] == "MERGEABLE" and plan["head"] == HEAD and plan["checks"] == []
    ticket = plan["passkey"]["ticket"]
    assert passkey.bound(ticket) == ("merge", ("o/r", 7, HEAD))
    repo.count += 1
    passkey.deliver(ticket, make_fixtures.assertion(ticket, origin=passkey.origin(), count=repo.count))
    assert act.merge(repo.project, repo.task, 7, ticket).done and repo.merges() == [MERGE_CALL]
    again = act.merge(repo.project, repo.task, 7, ticket)
    assert not again.done and "no passkey was asked for this merge" in again.said and repo.merges() == [MERGE_CALL]


def test_a_merge_with_the_owners_passkey_runs_once(repo: Repo):
    ticket = repo.confirmed()
    answer = act.merge(repo.project, repo.task, 7, ticket)
    assert answer.done
    # After both checks, the one merge call for that number, pinned to the head the challenge was bound to.
    assert [argv for _, argv, _ in repo.calls[:2]] == [FETCH, CONTAINS] and repo.merges() == [MERGE_CALL]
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
    assert repo.merges() == [MERGE_CALL]
    assert repo.calls[2:] == after_merge(repo.project, repo.project)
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
        ("worktree", (128, "fatal: not a git repository <b>\n"), "was left alone: git could not name the project's primary checkout: not a git repository <b>."),
        ("worktree", (0, ""), "was left alone: git could not name the project's primary checkout: it said nothing."),
        ("worktree", subprocess.TimeoutExpired(["git"], 15), "was left alone: git did not answer within 15 seconds."),
        ("worktree", FileNotFoundError(2, "No such file or directory", "git"), "was left alone: git could not be started (No such file or directory)."),
        ("on", subprocess.TimeoutExpired(["git"], 15), "was left alone: git did not answer within 15 seconds."),
        ("default", FileNotFoundError(2, "No such file or directory", "git"), "was left alone: git could not be started"),
        ("status", (128, "fatal: this operation must be run in a work tree\n"), "was left alone: git could not say whether it has changes: this operation must be run in a work tree."),
        ("status", subprocess.TimeoutExpired(["git"], 15), "was left alone: git did not answer within 15 seconds."),
        ("pull", (128, "fatal: Not possible to fast-forward, aborting.\n"), "was left alone: git refused the fast-forward: Not possible to fast-forward, aborting."),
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

    monkeypatch.setattr(act.press, "call", run)
    answer = act.merge(repo.project, repo.task, 7, repo.confirmed())
    assert (answer.done, answer.said) == (True, f"merged it. {FORWARDED % repo.project}")
    # gh was asked again, and the page is of its answer: the task whose pull merged is closed and done.
    assert repo.lists == 1 and json.loads(cache.read_text())[0]["state"] == "merged"
    assert repo.bd.beads[repo.task]["status"] == "closed" and shown(repo.project, repo.task) == "done"
    # The kept pulls were there through every call, the fast-forward's included: they are dropped after it.
    assert len(kept_during) == 8 and all(kept_during)
    # Whatever gh answered: a merge call it refused, or that ran out of time, may have merged.
    for outcome in ((1, "no\n"), subprocess.TimeoutExpired(MERGE_CALL, 60)):
        kept_pulls(repo)
        repo.outcomes["merge"], asked = outcome, repo.lists
        repo.bd.run(["bd", "reopen", repo.task])
        repo.listed = "OPEN"
        assert not act.merge(repo.project, repo.task, 7, repo.confirmed()).done
        assert repo.lists == asked + 1 and shown(repo.project, repo.task) == "in_review"



# Merge with its clean-up: a task the board started, whose agent pushed its branch and opened pull 7 on it.
# The task has no external_ref: the board finds its pull by the branch its run names.


def deleted(branch: str) -> list[str]:
    """The push that deletes `branch` on origin, while it is still at the head that merged."""
    return ["git", "push", f"--force-with-lease=refs/heads/{branch}:{HEAD}", "origin", "--delete", f"refs/heads/{branch}"]


def pushed_deletes(host: Host) -> list[list[str]]:
    return [argv for argv in host.ran if argv[:2] == ["git", "push"]]


def test_a_task_merges_the_pull_its_branch_has(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch):
    bead = opened(tracker, host, monkeypatch)
    assert "external_ref" not in tracker.bd.beads[bead]
    assert act.merge_plan(tracker.project, bead)["number"] == 7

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



@pytest.mark.parametrize("not_done", ["a failed check", "a refused passkey", "gh's error"])
def test_a_merge_that_did_not_answer_done_cleans_up_nothing(tracker: Tracker, host: Host, monkeypatch: pytest.MonkeyPatch, not_done):
    bead = opened(tracker, host, monkeypatch)
    answer: object = "owner"
    if not_done == "a failed check":
        host.pulls[0]["isDraft"] = True
    elif not_done == "a refused passkey":
        answer = {}
    else:
        host.merge_refused = "X not mergeable"
    before = (copy.deepcopy(host.agents), dict(host.worktrees), set(host.branches), set(host.origin))

    said = act.merge(tracker.project, bead, 7, owners_passkey(answer=answer))

    assert not said.done
    assert (host.agents, host.worktrees, host.branches, host.origin) == before
    assert pushed_deletes(host) == [] and not any(argv[:2] == ["git", "worktree"] for argv in host.ran)

