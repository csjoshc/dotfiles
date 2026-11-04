"""git/guard/warn-leave-main.sh through the template post-checkout hook.

Throwaway repos and a throwaway HOME, so the real ~/.config/git is never read.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def no_shared_git_config(monkeypatch: pytest.MonkeyPatch) -> None:
    # Either would send `git config --global` past the test HOME, into a file other runs share.
    # Unset for the process, so sandbox.run's bootstrap.sh does not inherit them either.
    for name in ("GIT_CONFIG_GLOBAL", "XDG_CONFIG_HOME"):
        monkeypatch.delenv(name, raising=False)


def git_env(home: Path) -> dict[str, str]:
    env = {**os.environ, "HOME": str(home), "GIT_CONFIG_NOSYSTEM": "1"}
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        env.pop(name, None)
    return env


def git(env: dict[str, str], *args: str, cwd: Path | None = None) -> tuple[int, str]:
    cmd = ["git"]
    if cwd is not None:
        cmd.extend(["-C", str(cwd)])
    cmd.extend(args)
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    return result.returncode, result.stdout + result.stderr


def configure(env: dict[str, str], template: Path) -> None:
    for args in (
        ("config", "--global", "user.name", "t"),
        ("config", "--global", "user.email", "t@example.com"),
        ("config", "--global", "init.templateDir", str(template)),
    ):
        rc, out = git(env, *args)
        assert rc == 0, out


def new_repo(env: dict[str, str], path: Path, branch: str) -> None:
    rc, out = git(env, "init", "-q", "-b", branch, str(path))
    assert rc == 0, out
    rc, out = git(env, "commit", "-q", "--allow-empty", "-m", "init", cwd=path)
    assert rc == 0, out


def warned(text: str) -> bool:
    return "WARNING [main-guard]" in text


def link_points_to(link: Path, expected: Path) -> bool:
    if not link.is_symlink():
        return False
    target = os.readlink(link)
    if os.path.isabs(target):
        got = os.path.abspath(target)
    else:
        got = os.path.abspath(os.path.join(os.path.realpath(link.parent), target))
    return got == os.path.abspath(expected)


@pytest.fixture
def guard(tmp_path: Path):
    home = tmp_path / "home"
    (home / ".config/git").mkdir(parents=True)
    (home / ".config/git/warn-leave-main").symlink_to(REPO / "git/guard/warn-leave-main.sh")
    (home / ".config/git/protect-refs").symlink_to(REPO / "git/guard/protect-refs.sh")
    env = git_env(home)
    configure(env, REPO / "git/template")
    return home, env, tmp_path


def test_the_primary_checkout_warns_only_when_it_leaves_home(guard):
    # red-first: exempt characterization of tests/main_guard_test.sh
    _home, env, tmp = guard
    repo = tmp / "primary"
    new_repo(env, repo, "main")
    rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert rc == 0, out
    assert warned(out)
    assert "now on feat, not main" in out
    _rc, back = git(env, "switch", "main", cwd=repo)
    assert not warned(back), back
    _rc, detached = git(env, "checkout", "-q", "--detach", cwd=repo)
    assert warned(detached), detached
    git(env, "switch", "-q", "main", cwd=repo)
    _rc, added = git(env, "worktree", "add", "-q", "-b", "wt", str(tmp / "wt"), cwd=repo)
    assert not warned(added), added
    _rc, inside = git(env, "switch", "-c", "wt2", cwd=tmp / "wt")
    assert not warned(inside), inside
    (repo / "f").write_text("x\n")
    assert git(env, "add", "f", cwd=repo)[0] == 0
    assert git(env, "commit", "-qm", "f", cwd=repo)[0] == 0
    (repo / "f").write_text("y\n")
    _rc, restored = git(env, "checkout", "--", "f", cwd=repo)
    assert not warned(restored), restored


def test_master_counts_as_home_when_there_is_no_main(guard):
    # red-first: exempt characterization of tests/main_guard_test.sh
    _home, env, tmp = guard
    repo = tmp / "master"
    new_repo(env, repo, "master")
    _rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert warned(out), out


def test_a_repo_with_neither_main_nor_master_is_silent(guard):
    # red-first: exempt characterization of tests/main_guard_test.sh
    _home, env, tmp = guard
    repo = tmp / "trunk"
    new_repo(env, repo, "trunk")
    _rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert not warned(out), out


def test_a_missing_guard_lets_the_checkout_through(guard):
    # red-first: exempt characterization of tests/main_guard_test.sh
    home, env, tmp = guard
    (home / ".config/git/warn-leave-main").unlink()
    repo = tmp / "noguard"
    new_repo(env, repo, "main")
    rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert rc == 0, out
    assert not warned(out)


def test_pack_refs_and_gc_pass_but_deleting_main_is_blocked(guard):
    # red-first: exempt characterization of tests/main_guard_test.sh
    _home, env, tmp = guard
    packed = tmp / "refguard"
    new_repo(env, packed, "main")
    rc, out = git(env, "pack-refs", "--all", "--prune", cwd=packed)
    assert rc == 0, out
    assert git(env, "rev-parse", "-q", "--verify", "refs/heads/main", cwd=packed)[0] == 0
    fresh = tmp / "refguard-gc"
    new_repo(env, fresh, "main")
    _rc, gc_out = git(env, "gc", cwd=fresh)
    assert "BLOCKED [ref-guard]" not in gc_out, gc_out
    rc, deleted = git(env, "update-ref", "-d", "refs/heads/main", cwd=packed)
    assert rc != 0 and "cannot delete main" in deleted, deleted
    loose = tmp / "refguard-loose"
    new_repo(env, loose, "main")
    rc, loose_out = git(env, "update-ref", "-d", "refs/heads/main", cwd=loose)
    assert rc != 0 and "cannot delete main" in loose_out, loose_out


@pytest.mark.skipif(sys.platform != "darwin", reason="bootstrap.sh is macOS only")
def test_bootstrap_links_the_guards_and_a_new_repo_warns(sandbox):
    # red-first: exempt characterization of tests/main_guard_test.sh
    sandbox.stub("gh", "exit 0")
    home = sandbox.home("fresh")
    # The guard links are phase 1; phase 4's skill links are sync.py's own suite.
    sandbox.run(home, "--no-sync")
    pairs = {
        "protect-branches": "guard/protect-branches.sh",
        "protect-refs": "guard/protect-refs.sh",
        "warn-leave-main": "guard/warn-leave-main.sh",
        "reject-agent-trailer": "guard/reject-agent-trailer.sh",
        "template": "template",
    }
    for name, rel in pairs.items():
        assert link_points_to(home / ".config/git" / name, sandbox.repo / "git" / rel), name
    # No rerun here: fix_links_test's rerun fails on any link or backup line, these included.
    env = git_env(home)
    configure(env, home / ".config/git/template")
    repo = sandbox.root / "fresh-repo"
    new_repo(env, repo, "main")
    _rc, out = git(env, "switch", "-c", "x", cwd=repo)
    assert warned(out), out
