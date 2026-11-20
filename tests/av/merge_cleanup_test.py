"""act.merge's clean-up against real git: what a done merge leaves of a task's worktree and branches.

The repositories are made as fast_forward_test.py makes them, under the test's own temp directory: a bare
one as `origin`, a clone that stands in for GitHub's side of the merge, and the board's project, whose
task worktrees runs.make cuts. Only gh is replaced: its list and read of the pull (pulls._gh, pulls._view)
and its merge call, which merges the pull's branch into origin's main from the other clone, as GitHub
would. Every git call, the push that deletes the branch on origin included, is real and reaches only the
bare repository here. The tracker is FakeBd, as in act_support.py.
"""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import act, board, passkey, pulls, runs

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent / "fixtures" / "webauthn"))

import make_fixtures  # noqa: E402
from fake_bd import FakeBd  # noqa: E402
from fast_forward_test import commit, git, kept_to  # noqa: E402

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
URL = "https://github.com/o/r/pull/7"
# Each test makes three repositories and a merge through real git: over a second.
pytestmark = pytest.mark.slow


def checkout(where: Path) -> dict:
    """What a checkout holds that a clean-up could change: its branch, its commit, what git says of its
    files (the untracked ones included) and the files themselves."""
    files = {str(p.relative_to(where)): p.read_text() for p in sorted(where.rglob("*")) if p.is_file() and ".git" not in p.parts}
    return {
        "branch": git(where, "symbolic-ref", "--short", "HEAD"),
        "commit": git(where, "rev-parse", "HEAD"),
        "status": git(where, "status", "--porcelain", "--untracked-files=all"),
        "files": {name: text for name, text in files.items() if not name.startswith((".worktrees/", ".agent-local/"))},
    }


@pytest.fixture()
def world(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """The repositories, the tracker and gh, with a task whose agent pushed its branch and opened pull 7 on
    it, beside another task's worktree, and the owner's passkey answering the merge's challenge (`ticket`).
    A test sets `after_merge`, run on GitHub's side once the merge call merged."""
    kept_to(tmp_path, monkeypatch)
    origin, github, project = tmp_path / "origin.git", tmp_path / "github", tmp_path / "project"
    git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
    git(tmp_path, "clone", "--quiet", str(origin), str(github))
    commit(github, "page.txt", "first\n")
    git(github, "push", "--quiet", "origin", "main")
    git(tmp_path, "clone", "--quiet", str(origin), str(project))
    # The owner works in the primary checkout on a branch of their own, with a file not committed; the
    # board's own files are ignored there, as the owner's global gitignore does.
    git(project, "switch", "--quiet", "-c", "notes")
    (project / "draft.txt").write_text("mine\n")
    (project / ".git" / "info" / "exclude").write_text(".agent-local/\n")

    bd = FakeBd(NOW)
    task, other = bd.create("one task"), bd.create("another task")
    run, beside = runs.make(project, task), runs.make(project, other)
    assert isinstance(run, runs.Run) and isinstance(beside, runs.Run)
    worktree, branch = Path(run.worktree), run.branch
    # The other task's agent has work in its worktree, committed and not.
    commit(Path(beside.worktree), "other.txt", "theirs\n")
    (Path(beside.worktree) / "wip.txt").write_text("half\n")
    # The task's agent committed, pushed its branch and opened pull 7 on it.
    head = commit(worktree, "thing.txt", "done\n")
    git(worktree, "push", "--quiet", "-u", "origin", branch)
    git(origin, "update-ref", "refs/pull/7/head", head)
    bd.run(["bd", "update", task, "--status", "in_progress"])
    bd.run(["bd", "update", task, *[w for k, v in vars(run).items() if v for w in ("--set-metadata", f"av_{k}={v}")]])

    made = SimpleNamespace(origin=origin, github=github, project=project, bd=bd, task=task, worktree=worktree, branch=branch,
                           beside=Path(beside.worktree), beside_branch=beside.branch, head=head, after_merge=lambda: None)
    listed = {"state": "OPEN"}
    real_run = act.press._run

    def gh_list(_project: Path) -> str:
        return json.dumps([{"number": 7, "state": listed["state"], "isDraft": False, "url": URL, "title": "t", "headRefName": branch}])

    def gh_view(_project: Path, number: int) -> str:
        pull = {"number": number, "title": "t", "state": listed["state"], "isDraft": False, "mergeable": "MERGEABLE"}
        return json.dumps(pull | {"baseRefName": "main", "headRefOid": head, "url": URL})

    def run_call(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        if argv[0] != "gh":
            return real_run(cwd, argv, timeout)
        # GitHub's side of the merge call: the pull's head merged into main, as a merge commit.
        git(github, "fetch", "--quiet", "origin", f"refs/pull/{argv[3]}/head")
        git(github, "merge", "--quiet", "--no-ff", "-m", f"Merge pull request #{argv[3]}", "FETCH_HEAD")
        git(github, "push", "--quiet", "origin", "main")
        listed["state"] = "MERGED"
        made.after_merge()
        return 0, f"Merged pull request #{argv[3]}\n"

    monkeypatch.setattr(pulls, "_gh", gh_list)
    monkeypatch.setattr(pulls, "_view", gh_view)
    monkeypatch.setattr(act.press, "_run", run_call)
    monkeypatch.setattr(board.inputs, "_bd", bd.answer)
    monkeypatch.setattr(act.press, "_bd", lambda _project, argv: (bd.run(argv), ""))
    monkeypatch.setattr(board.inputs, "_fix", lambda _project, argv: bd.run(argv) == 0)
    refresh = board.refresh
    monkeypatch.setattr(board, "refresh", lambda top: refresh(top, now=bd.now))
    registering = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(registering, origin=passkey.origin()), passkey.origin()) == ""
    made.ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
    passkey.deliver(made.ticket, make_fixtures.assertion(made.ticket, origin=passkey.origin()))
    return made


def on_origin(world: SimpleNamespace, branch: str) -> str:
    return git(world.project, "ls-remote", "origin", f"refs/heads/{branch}")


def test_the_clean_up_leaves_nothing_of_the_task_behind(world: SimpleNamespace):
    project, worktree, branch = world.project, world.worktree, world.branch
    before = {"primary": checkout(project), "beside": checkout(world.beside)}

    answer = act.merge(project, world.task, 7, world.ticket)

    assert answer.done, answer.said
    assert f"The worktree at {worktree} was removed and its branch {branch} deleted." in answer.said
    assert f"The branch {branch} was deleted on origin." in answer.said
    # The worktree, the local branch and origin's branch are gone.
    assert not worktree.exists() and str(worktree) not in git(project, "worktree", "list", "--porcelain")
    assert git(project, "branch", "--list", branch) == "" and on_origin(world, branch) == ""
    # What merged is on origin's main.
    assert git(world.origin, "merge-base", "--is-ancestor", world.head, "main") == ""
    # The primary checkout is on another branch and was left alone, and the other worktree is as it was.
    assert f"The checkout at {project} was left alone: it is on notes, not main." in answer.said
    assert {"primary": checkout(project), "beside": checkout(world.beside)} == before
    assert git(project, "branch", "--list", world.beside_branch) != ""
    # The refresh the merge made closes the task.
    assert world.bd.beads[world.task]["status"] == "closed"


def test_a_branch_pushed_again_after_the_merge_stays_on_origin(world: SimpleNamespace):
    # Another commit reached origin's branch after the merge call: the pull's head is no longer its tip.
    def pushed_again() -> None:
        git(world.github, "fetch", "--quiet", "origin", world.branch)
        git(world.github, "switch", "--quiet", "-c", "late", "FETCH_HEAD")
        commit(world.github, "late.txt", "after the merge\n")
        git(world.github, "push", "--quiet", "origin", f"late:{world.branch}")

    world.after_merge = pushed_again

    answer = act.merge(world.project, world.task, 7, world.ticket)

    assert answer.done
    assert f"The branch {world.branch} was not deleted on origin: it holds commits pushed after the merge." in answer.said
    tip = on_origin(world, world.branch).split()[0]
    assert tip != world.head and git(world.github, "rev-parse", "late") == tip
