"""The fixture the clean-up tests share: the repositories, the tracker and gh of a task whose pull is about to merge
(world). git as it calls it is in tests/av/git_support.py."""

import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import passkey, pulls, runs
from avlib.act import landing
from avlib.board import inputs, live
from fake_bd import FakeBd, answer_reads, answer_writes
from git_support import commit, git, kept_to

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "fixtures" / "webauthn"))

import make_fixtures  # noqa: E402
from avlib.act import press

NOW = datetime(2026, 11, 16, 12, 0, tzinfo=UTC)
URL = "https://github.com/o/r/pull/7"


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
    real_run = press.call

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

    def managed(project: Path, pr: str, base: str | None = None, head: str | None = None,
                repo: str | None = None) -> SimpleNamespace:
        # The shared managed merge checks test-impact evidence, which these sandboxes have none of; its one
        # merge call is what they assert around, so GitHub's side happens here as `run_call` does it.
        code, said = run_call(project, ["gh", "pr", "merge", str(pr), "--merge"], 60)
        assert code == 0, said
        return SimpleNamespace(merged=True, said=f"Merged pull request #{pr}")

    monkeypatch.setattr(pulls, "_gh", gh_list)
    monkeypatch.setattr(pulls, "_view", gh_view)
    monkeypatch.setattr(landing.managed_merge, "merge", managed)
    monkeypatch.setattr(press, "call", run_call)
    answer_reads(monkeypatch, bd.answer)
    answer_writes(monkeypatch, lambda _project, argv: (bd.run(argv), ""))
    monkeypatch.setattr(inputs, "fix", lambda _project, argv: bd.run(argv) == 0)
    refresh = live.refresh
    monkeypatch.setattr(live, "refresh", lambda top, **more: refresh(top, now=bd.now, **more))
    registering = passkey.challenge("register")["publicKey"]["challenge"]
    assert passkey.register(make_fixtures.registration(registering, origin=passkey.origin()), passkey.origin()) == ""
    made.ticket = passkey.challenge("merge", ("o/r", 7, head))["challenge"]
    passkey.deliver(made.ticket, make_fixtures.assertion(made.ticket, origin=passkey.origin()))
    return made
