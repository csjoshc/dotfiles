"""runs: a task's run record in its bead's metadata, and the one worktree it works in.

The bd half runs over FakeBd in-process (`pure`). The git half runs real git on repositories made
under the test's own temp directory, as fast_forward_test.py makes them: a bare `origin`, a clone
that pushes to it, and the clone under test, with git kept from the user's config and from any
repository above the temp directory, so no test reaches a real checkout.
"""

import errno
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from avlib import runs

sys.path.insert(0, str(Path(__file__).resolve().parent))

import fake_bd  # noqa: E402

# What git reads of its caller that would point it at another repository (a hook's environment).
POINTERS = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_OBJECT_DIRECTORY", "GIT_NAMESPACE", "GIT_PREFIX")
TODO = "2026-11-18T10:00:00Z"  # the time /todo's touch left on a bead
RUN = runs.Run("/repo/.worktrees/t-1", "task/t-1", "main", "codex", "019a-session")


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", *args], cwd=where, check=True, capture_output=True, text=True).stdout.strip()


def commit(where: Path, name: str, text: str) -> str:
    (where / name).write_text(text)
    git(where, "add", name)
    git(where, "commit", "--quiet", "-m", f"write {name}")
    return git(where, "rev-parse", "HEAD")


def kept_to(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep git to `root`: no config or excludes of the user's, no repository above it, a fixed author."""
    for name in POINTERS:
        monkeypatch.delenv(name, raising=False)
    fixed = {"GIT_CONFIG_GLOBAL": "/dev/null", "GIT_CONFIG_NOSYSTEM": "1", "GIT_CEILING_DIRECTORIES": str(root), "HOME": str(root)}
    fixed |= {"XDG_CONFIG_HOME": str(root / ".config")}
    fixed |= {"GIT_AUTHOR_NAME": "A Writer", "GIT_AUTHOR_EMAIL": "writer@example.com", "GIT_AUTHOR_DATE": "2026-11-16T12:00:00Z"}
    fixed |= {"GIT_COMMITTER_NAME": "A Writer", "GIT_COMMITTER_EMAIL": "writer@example.com", "GIT_COMMITTER_DATE": "2026-11-16T12:00:00Z"}
    for name, value in fixed.items():
        monkeypatch.setenv(name, value)


def checkout(where: Path) -> dict:
    """What a worktree is at: its branch, its commit, and what git says of its files."""
    return {
        "branch": git(where, "symbolic-ref", "--short", "HEAD"),
        "commit": git(where, "rev-parse", "HEAD"),
        "status": git(where, "status", "--porcelain", "--untracked-files=all"),
        "files": {p.name: p.read_text() for p in sorted(where.iterdir()) if p.is_file() and p.name != ".git"},
    }


def has_branch(where: Path, branch: str) -> bool:
    return subprocess.run(["git", "show-ref", "--verify", "--quiet", f"refs/heads/{branch}"], cwd=where).returncode == 0


# The bd half, over FakeBd.


@pytest.fixture()
def tracker(monkeypatch: pytest.MonkeyPatch) -> fake_bd.FakeBd:
    """A tracker with one bead, `t-1`, that /todo has touched; every bd call runs there."""
    bd = fake_bd.FakeBd(datetime(2026, 11, 18, 12, 0, tzinfo=UTC))
    bd.create("a task")
    assert bd.run(["bd", "update", "t-1", "--set-metadata", f"todo_touched={TODO}"]) == 0
    monkeypatch.setattr(runs, "_run", lambda _cwd, argv, _timeout: (bd.run(argv), ""))
    return bd


@pytest.mark.pure
def test_a_run_is_recorded_beside_todos_keys(tracker):
    assert runs.record(Path("/repo"), "t-1", RUN) is None

    assert tracker.beads["t-1"]["metadata"] == {
        "todo_touched": TODO,
        "av_worktree": "/repo/.worktrees/t-1",
        "av_branch": "task/t-1",
        "av_base": "main",
        "av_harness": "codex",
        "av_session": "019a-session",
    }


@pytest.mark.pure
def test_forgetting_a_key_leaves_the_others(tracker):
    runs.record(Path("/repo"), "t-1", RUN)
    before = dict(tracker.beads["t-1"]["metadata"])

    assert runs.forget(Path("/repo"), "t-1", ["av_session"]) is None

    del before["av_session"]
    assert tracker.beads["t-1"]["metadata"] == before


@pytest.mark.pure
def test_a_touch_moves_the_update_time_and_nothing_else(tracker):
    runs.record(Path("/repo"), "t-1", RUN)
    others = dict(tracker.beads["t-1"]["metadata"])
    times = [tracker.beads["t-1"]["updated_at"]]

    for at in ("2026-11-18T12:01:00Z", "2026-11-18T12:02:00Z"):
        tracker.pass_time(minutes=1)
        assert runs.touch(Path("/repo"), "t-1", at) is None
        times.append(tracker.beads["t-1"]["updated_at"])
        assert tracker.beads["t-1"]["metadata"] == {**others, "av_touched": at}

    assert times == ["2026-11-18T12:00:00+00:00", "2026-11-18T12:01:00+00:00", "2026-11-18T12:02:00+00:00"]


@pytest.mark.pure
def test_a_bead_has_a_run_only_when_it_names_a_branch():
    # bd types a value it can read as a number: the session it was given as text comes back as 7.
    started = {"id": "t-1", "metadata": {"av_branch": "task/t-1", "av_worktree": "/r/.worktrees/t-1", "av_base": "main", "av_session": 7}}
    assert runs.read(started) == runs.Run("/r/.worktrees/t-1", "task/t-1", "main", "", "7")

    for row in ({"id": "t-2"}, {"id": "t-2", "metadata": {"av_harness": "claude", "todo_touched": TODO}}, {"id": "t-2", "metadata": {"av_branch": ""}}):
        assert runs.read(row) is None, row


@pytest.mark.pure
def test_a_name_that_is_not_a_bead_id_runs_nothing(monkeypatch, tmp_path):
    def ran(*_args):
        raise AssertionError("a process was started")

    monkeypatch.setattr(runs, "_run", ran)
    for name in ("../escape", "-t-1", "t-1/x", ""):
        assert isinstance(runs.make(tmp_path, name), runs.Refusal), name
        assert isinstance(runs.record(tmp_path, name, RUN), runs.Refusal), name
    # A record whose worktree is not one of the project's task worktrees is torn down nowhere.
    elsewhere = runs.Run(str(tmp_path / "other"), "task/t-1", "main")
    assert not runs.teardown(tmp_path, elsewhere, True).removed
    assert isinstance(runs.restore(tmp_path, elsewhere), runs.Refusal)


# The git half, on real git under tmp_path.


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, str, str]:
    """The repositories, made once: each test works in its own copy. `work` is on main one commit
    behind its origin, which is at `ahead`; they name their origin by a path from the checkout."""
    root = tmp_path_factory.mktemp("built")
    origin, other, work = root / "origin.git", root / "other", root / "work"
    with pytest.MonkeyPatch.context() as monkeypatch:
        kept_to(root, monkeypatch)
        git(root, "init", "--quiet", "--bare", "--initial-branch=main", str(origin))
        git(root, "clone", "--quiet", str(origin), str(other))
        behind = commit(other, "page.txt", "first\n")
        git(other, "push", "--quiet", "origin", "main")
        git(root, "clone", "--quiet", str(origin), str(work))
        ahead = commit(other, "page.txt", "second\n")
        git(other, "push", "--quiet", "origin", "main")
        for clone in (other, work):
            git(clone, "remote", "set-url", "origin", "../origin.git")
    return root, behind, ahead


@pytest.fixture()
def repos(built: tuple[Path, str, str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    root, behind, ahead = built
    kept_to(tmp_path, monkeypatch)
    shutil.copytree(root, tmp_path / "repos", symlinks=True)
    return SimpleNamespace(work=tmp_path / "repos" / "work", other=tmp_path / "repos" / "other", behind=behind, ahead=ahead)


def made(project: Path, bead: str) -> runs.Run:
    run = runs.make(project, bead)
    assert isinstance(run, runs.Run), run
    return run


def test_make_leaves_one_worktree_on_the_tasks_branch(repos):
    before = checkout(repos.work)

    run = made(repos.work, "t-1")

    worktree = repos.work / ".worktrees" / "t-1"
    assert run == runs.Run(str(worktree), "task/t-1", "main", "", "")
    assert checkout(worktree) == {"branch": "task/t-1", "commit": repos.ahead, "status": "", "files": {"page.txt": "second\n"}}
    listed = [line for line in git(repos.work, "worktree", "list", "--porcelain").splitlines() if line.startswith("worktree ")]
    assert listed == [f"worktree {repos.work.resolve()}", f"worktree {worktree.resolve()}"]
    assert checkout(repos.work) == before and before["commit"] == repos.behind


def test_an_unignored_worktrees_directory_is_excluded_locally(repos):
    assert subprocess.run(["git", "check-ignore", "-q", ".worktrees/"], cwd=repos.work).returncode == 1

    made(repos.work, "t-1")
    made(repos.work, "t-2")

    assert git(repos.work, "status", "--porcelain", "--untracked-files=all", "--ignored=no") == ""
    assert git(repos.work, "ls-files") == "page.txt" and not (repos.work / ".gitignore").exists()
    excluded = (repos.work / ".git" / "info" / "exclude").read_text().splitlines()
    assert excluded.count(".worktrees/") == 1


def test_a_clean_teardown_removes_only_that_worktree_and_branch(repos):
    run = made(repos.work, "t-1")
    # Its work committed and pushed, as a task's is by the time it merges.
    commit(Path(run.worktree), "work.txt", "done\n")
    git(repos.work, "push", "--quiet", "--set-upstream", "origin", "task/t-1")
    other = made(repos.work, "t-2")
    commit(Path(other.worktree), "theirs.txt", "kept\n")
    (Path(other.worktree) / "draft.txt").write_text("not committed\n")
    before = checkout(Path(other.worktree))

    answer = runs.teardown(repos.work, run, delete_branch=True)

    assert (answer.removed, answer.branch_deleted, answer.kept) == (True, True, ())
    assert not Path(run.worktree).exists() and not has_branch(repos.work, "task/t-1")
    assert checkout(Path(other.worktree)) == before and has_branch(repos.work, "task/t-2")
    assert len(git(repos.work, "worktree", "list", "--porcelain").split("\n\n")) == 2


def test_a_branch_git_does_not_find_merged_is_kept(repos):
    run = made(repos.work, "t-1")
    tip = commit(Path(run.worktree), "work.txt", "pushed nowhere\n")

    answer = runs.teardown(repos.work, run, delete_branch=True)

    assert (answer.removed, answer.branch_deleted) == (True, False)
    assert "not deleted" in answer.said and "task/t-1" in answer.said
    assert git(repos.work, "rev-parse", "task/t-1") == tip


def test_a_teardown_that_keeps_the_branch_leaves_it(repos):
    run = made(repos.work, "t-1")

    answer = runs.teardown(repos.work, run, delete_branch=False)

    assert (answer.removed, answer.branch_deleted) == (True, False)
    assert not Path(run.worktree).exists() and has_branch(repos.work, "task/t-1")


def test_a_dirty_worktree_is_kept_and_its_files_named(repos):
    run = made(repos.work, "t-1")
    worktree = Path(run.worktree)
    # .agent-local is ignored by the user's global gitignore, so git status never shows it.
    (repos.work / ".git" / "info" / "exclude").write_text(".worktrees/\n.agent-local/\n")
    (worktree / "page.txt").write_text("second, edited\n")
    (worktree / "new.txt").write_text("never committed\n")
    (worktree / ".agent-local" / "plan").mkdir(parents=True)
    (worktree / ".agent-local" / "plan" / "notes.md").write_text("handoff\n")
    assert git(worktree, "status", "--porcelain", "--untracked-files=all") == "M page.txt\n?? new.txt"

    answer = runs.teardown(repos.work, run, delete_branch=True)

    assert (answer.removed, answer.branch_deleted) == (False, False)
    assert set(answer.kept) == {"page.txt", "new.txt", ".agent-local/plan/notes.md"}
    for name in answer.kept:
        assert name in answer.said
    assert "kept" in answer.said
    assert (worktree / "page.txt").read_text() == "second, edited\n"
    assert (worktree / "new.txt").read_text() == "never committed\n"
    assert (worktree / ".agent-local" / "plan" / "notes.md").read_text() == "handoff\n"
    assert has_branch(repos.work, "task/t-1")


@pytest.mark.parametrize("where", ["local", "origin"])
def test_restore_brings_back_a_removed_worktree_from_its_branch(repos, where):
    run = made(repos.work, "t-1")
    worktree = Path(run.worktree)
    tip = commit(worktree, "work.txt", "done so far\n")
    if where == "local":
        shutil.rmtree(worktree)  # deleted by hand: git still lists it
    else:
        git(repos.work, "push", "--quiet", "origin", "task/t-1")
        git(repos.work, "worktree", "remove", str(worktree))
        git(repos.work, "branch", "--quiet", "-D", "task/t-1")
        git(repos.work, "update-ref", "-d", "refs/remotes/origin/task/t-1")

    assert runs.restore(repos.work, run) == run

    assert checkout(worktree) == {"branch": "task/t-1", "commit": tip, "status": "", "files": {"page.txt": "second\n", "work.txt": "done so far\n"}}


def test_restore_answers_when_the_branch_is_nowhere(repos):
    run = made(repos.work, "t-1")
    git(repos.work, "worktree", "remove", run.worktree)
    git(repos.work, "branch", "--quiet", "-D", "task/t-1")

    answer = runs.restore(repos.work, run)

    assert isinstance(answer, runs.Refusal) and "task/t-1" in answer.said
    assert not Path(run.worktree).exists()


def failing(mode: str, at: int, calls: list[list[str]]):
    """A runner that runs the real git until its `at`th call, which refuses, runs out of time or
    cannot start, by `mode`; every argv it is handed is kept in `calls`."""
    real = runs._run

    def run(cwd: Path, argv: list[str], timeout: float) -> tuple[int, str]:
        calls.append(argv)
        if len(calls) - 1 != at:
            return real(cwd, argv, timeout)
        if mode == "refuses":
            return 128, "fatal: no"
        if mode == "times out":
            raise subprocess.TimeoutExpired(argv, timeout)
        raise FileNotFoundError(errno.ENOENT, "No such file or directory", argv[0])

    return run


def fail_each_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project: Path, mode: str, set_up, act):
    """Fail each call `act` makes in turn, by `mode`, each time in a fresh copy of the repositories
    that `set_up` prepared with the real runner: (the failed argv, what `act` answered, the copy)."""
    real, n = runs._run, 0
    seen: list[tuple[list[str], object, Path]] = []
    while True:
        copy = tmp_path / f"try-{len(list(tmp_path.glob('try-*')))}"
        shutil.copytree(project.parent, copy, symlinks=True)
        monkeypatch.setattr(runs, "_run", real)
        prepared = set_up(copy / project.name)
        calls: list[list[str]] = []
        monkeypatch.setattr(runs, "_run", failing(mode, n, calls))
        answer = act(copy / project.name, prepared)
        monkeypatch.setattr(runs, "_run", real)
        if len(calls) <= n:
            assert n > 0, "it made no call at all"
            return seen
        seen.append((calls[n], answer, copy / project.name))
        n += 1


@pytest.mark.parametrize("mode", ["refuses", "times out", "is missing"])
def test_a_tool_that_refuses_or_cannot_run_is_an_answer(repos, tmp_path, monkeypatch, mode):
    # The bd half: its one call each.
    for write in (lambda: runs.record(repos.work, "t-1", RUN), lambda: runs.forget(repos.work, "t-1", ["av_session"]), lambda: runs.touch(repos.work, "t-1", TODO)):
        monkeypatch.setattr(runs, "_run", failing(mode, 0, []))
        answer = write()
        assert isinstance(answer, runs.Refusal) and answer.said.startswith("bd "), answer

    # The git half: each call of a make, a teardown and a restore fails in turn.
    for argv, answer, project in fail_each_call(tmp_path, monkeypatch, repos.work, mode, lambda p: None, lambda p, _: runs.make(p, "t-1")):
        if mode == "refuses" and argv[1] == "symbolic-ref":  # origin names no default branch: main
            assert answer == runs.Run(str(project / ".worktrees" / "t-1"), "task/t-1", "main"), argv
        else:
            assert isinstance(answer, runs.Refusal) and answer.said.startswith("git "), (argv, answer)

    torn = fail_each_call(tmp_path, monkeypatch, repos.work, mode, lambda p: made(p, "t-1"), lambda p, run: runs.teardown(p, run, True))
    for argv, answer, project in torn:
        assert isinstance(answer, runs.Teardown) and "git" in answer.said and not answer.branch_deleted, (argv, answer)
        # Whatever failed, the worktree is either still there or was removed by the one call that removes it.
        assert answer.removed == (not (project / ".worktrees" / "t-1").exists()), (argv, answer)

    def removed(p: Path) -> runs.Run:
        run = made(p, "t-1")
        git(p, "worktree", "remove", run.worktree)
        return run

    for argv, answer, _ in fail_each_call(tmp_path, monkeypatch, repos.work, mode, removed, runs.restore):
        assert isinstance(answer, runs.Refusal) and answer.said.startswith("git "), (argv, answer)
