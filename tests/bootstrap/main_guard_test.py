"""bin/guard/warn-leave-main.sh through the template post-checkout hook.

Throwaway repos and a throwaway HOME, so the real ~/.config/git is never read.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

# Real git hooks and worktrees: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

REPO = Path(__file__).resolve().parents[2]
# For setup calls no assertion reads: the template's reference-transaction hook runs once per phase
# of each ref transaction (3 times an init, 12-15 a switch), and those calls test nothing.
NO_HOOKS = ("-c", "core.hooksPath=/dev/null")


def git_env(home: Path) -> dict[str, str]:
    # The root conftest.py strips the caller's git config and repo pointers and sets GIT_CONFIG_NOSYSTEM.
    return {**os.environ, "HOME": str(home)}


def git(env: dict[str, str], *args: str, cwd: Path | None = None) -> tuple[int, str]:
    cmd = ["git"]
    if cwd is not None:
        cmd.extend(["-C", str(cwd)])
    cmd.extend(args)
    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=60)
    return result.returncode, result.stdout + result.stderr


def configure(home: Path, template: Path) -> None:
    # Appended, so these win over what bootstrap.sh wrote, as `git config --global` would, without
    # three git processes a test.
    quoted = '"' + str(template).replace("\\", "\\\\").replace('"', '\\"') + '"'
    with (home / ".gitconfig").open("a") as f:
        f.write(f"[user]\n\tname = t\n\temail = t@example.com\n[init]\n\ttemplateDir = {quoted}\n")


def new_repo(env: dict[str, str], path: Path, branch: str, template: Path | None = None) -> None:
    rc, out = git(env, *NO_HOOKS, "init", "-q", "-b", branch, *([f"--template={template}"] if template else []),
                  str(path))
    assert rc == 0, out
    rc, out = git(env, *NO_HOOKS, "commit", "-q", "--allow-empty", "-m", "init", cwd=path)
    assert rc == 0, out


def warned(text: str) -> bool:
    return "WARNING [main-guard]" in text


@pytest.fixture
def guard(tmp_path: Path):
    home = tmp_path / "home"
    (home / ".config/git").mkdir(parents=True)
    (home / ".config/git/warn-leave-main").symlink_to(REPO / "bin/guard/warn-leave-main.sh")
    (home / ".config/git/protect-refs").symlink_to(REPO / "bin/guard/protect-refs.sh")
    env = git_env(home)
    configure(home, REPO / "git/template")
    return home, env, tmp_path


@pytest.fixture(scope="module")
def checkout_template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """git/template's post-checkout stub alone: the reference-transaction stub would run 12-15 times a
    switch, so the warning tests leave it out; the e2e test proves the full installed template."""
    template = tmp_path_factory.mktemp("checkout-template")
    (template / "hooks").mkdir()
    shutil.copy2(REPO / "git/template/hooks/post-checkout", template / "hooks/post-checkout")
    return template


def test_the_primary_checkout_warns_only_when_it_leaves_home(guard, checkout_template):
    # red-first: exempt characterization of the shell suite this file replaced
    _home, env, tmp = guard
    repo = tmp / "primary"
    new_repo(env, repo, "main", checkout_template)
    rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert rc == 0, out
    assert warned(out)
    assert "now on feat, not main" in out
    _rc, back = git(env, "switch", "main", cwd=repo)
    assert not warned(back), back
    _rc, detached = git(env, "checkout", "-q", "--detach", cwd=repo)
    assert warned(detached), detached
    git(env, *NO_HOOKS, "switch", "-q", "main", cwd=repo)
    _rc, added = git(env, "worktree", "add", "-q", "-b", "wt", str(tmp / "wt"), cwd=repo)
    assert not warned(added), added
    _rc, inside = git(env, "switch", "-c", "wt2", cwd=tmp / "wt")
    assert not warned(inside), inside
    (repo / "f").write_text("x\n")
    assert git(env, "add", "f", cwd=repo)[0] == 0
    assert git(env, *NO_HOOKS, "commit", "-qm", "f", cwd=repo)[0] == 0
    (repo / "f").write_text("y\n")
    _rc, restored = git(env, "checkout", "--", "f", cwd=repo)
    assert not warned(restored), restored


@pytest.mark.slow
def test_master_counts_as_home_when_there_is_no_main(guard, checkout_template):
    # red-first: exempt characterization of the shell suite this file replaced
    _home, env, tmp = guard
    repo = tmp / "master"
    new_repo(env, repo, "master", checkout_template)
    _rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert warned(out), out


@pytest.mark.slow
def test_a_repo_with_neither_main_nor_master_is_silent(guard, checkout_template):
    # red-first: exempt characterization of the shell suite this file replaced
    _home, env, tmp = guard
    repo = tmp / "trunk"
    new_repo(env, repo, "trunk", checkout_template)
    _rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert not warned(out), out


@pytest.mark.slow
def test_a_missing_guard_lets_the_checkout_through(guard, checkout_template):
    # red-first: exempt characterization of the shell suite this file replaced
    home, env, tmp = guard
    (home / ".config/git/warn-leave-main").unlink()
    repo = tmp / "noguard"
    new_repo(env, repo, "main", checkout_template)
    rc, out = git(env, "switch", "-c", "feat", cwd=repo)
    assert rc == 0, out
    assert not warned(out)


@pytest.mark.slow
def test_pack_refs_and_gc_pass_but_deleting_main_is_blocked(guard):
    # red-first: exempt characterization of the shell suite this file replaced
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


@pytest.mark.slow
def test_protected_refs_allow_remote_history_and_remoteless_commits(guard):
    branch = "main"
    _home, env, tmp = guard
    repo = tmp / "protected"
    new_repo(env, repo, branch)
    first = rev(env, repo, "HEAD")
    rc, out = git(env, "commit", "-q", "--allow-empty", "-m", "remoteless", cwd=repo)
    assert rc == 0, out
    second = rev(env, repo, "HEAD")
    rc, out = git(env, "update-ref", f"refs/remotes/origin/{branch}", second, cwd=repo)
    assert rc == 0, out
    rc, out = git(env, "commit", "-q", "--allow-empty", "-m", "unreviewed", cwd=repo)
    assert rc != 0 and "remote already has" in out, out
    for revision in (first, second):
        rc, out = git(env, "update-ref", f"refs/heads/{branch}", revision, cwd=repo)
        assert rc == 0, out


def rev(env: dict[str, str], repo: Path, ref: str) -> str:
    rc, out = git(env, "rev-parse", ref, cwd=repo)
    assert rc == 0, out
    return out.strip()


@pytest.fixture
def leases(guard):
    """A primary on main and two linked worktrees, each on its own branch, one commit apart."""
    _home, env, tmp = guard
    primary = tmp / "primary"
    new_repo(env, primary, "main")
    for name in ("one", "two"):
        rc, out = git(env, *NO_HOOKS, "worktree", "add", "-q", "-b", name, str(tmp / name), cwd=primary)
        assert rc == 0, out
        rc, out = git(env, *NO_HOOKS, "commit", "-q", "--allow-empty", "-m", name, cwd=tmp / name)
        assert rc == 0, out
    return env, primary, tmp / "one", tmp / "two"


@pytest.mark.slow
def test_a_branch_checked_out_in_another_worktree_cannot_be_moved_from_here(leases):
    env, primary, one, two = leases
    before = rev(env, primary, "refs/heads/one")
    for args in (("update-ref", "refs/heads/one", "main"), ("update-ref", "-d", "refs/heads/one")):
        rc, out = git(env, *args, cwd=two)
        assert rc != 0, out
        assert f"BLOCKED [ref-guard]: one is checked out in {one}" in out, out
    rc, out = git(env, "update-ref", "refs/heads/main", "two", cwd=two)
    assert rc != 0 and f"main is checked out in {primary}" in out, out
    assert rev(env, primary, "refs/heads/one") == before
    assert rev(env, primary, "refs/heads/main") == rev(env, primary, "two~1")


@pytest.mark.slow
def test_a_gitdir_file_without_a_trailing_newline_still_fences_its_branch(leases):
    # red-first: exempt preservation; the guard once skipped such a worktree and unfenced its branch
    env, primary, one, two = leases
    gitdir = primary / ".git/worktrees/one/gitdir"
    gitdir.write_text(gitdir.read_text().rstrip("\n"))
    rc, out = git(env, "update-ref", "refs/heads/one", "main", cwd=two)
    assert rc != 0 and f"one is checked out in {one}" in out, out


@pytest.mark.slow
def test_a_branch_another_worktree_is_rebasing_is_held_until_the_rebase_ends(leases):
    env, _primary, one, two = leases
    rc, out = git(env, "rebase", "-x", "false", "HEAD~1", cwd=one)  # stops after the pick, detached
    assert rc != 0 and git(env, "symbolic-ref", "-q", "HEAD", cwd=one)[0] != 0, out
    rc, out = git(env, "update-ref", "refs/heads/one", "main", cwd=two)
    assert rc != 0 and f"one is checked out in {one}" in out, out
    rc, out = git(env, "rebase", "--continue", cwd=one)  # writes refs/heads/one from its own worktree
    assert rc == 0, out


@pytest.mark.slow
def test_own_branches_new_branches_and_gc_still_work_from_a_linked_worktree(leases):
    # red-first: exempt characterization of git's own ref updates the fence must leave alone
    env, primary, _one, two = leases
    for args in (("commit", "-q", "--allow-empty", "-m", "more"), ("branch", "free"),
                 ("branch", "-f", "free", "HEAD~1"), ("branch", "-D", "free"),
                 ("pack-refs", "--all", "--prune"), ("gc", "-q")):
        rc, out = git(env, *args, cwd=two)
        assert rc == 0 and "BLOCKED" not in out, (args, out)
    rc, out = git(env, "commit", "-q", "--allow-empty", "-m", "on main", cwd=primary)
    assert rc == 0 and "BLOCKED" not in out, out


def commit_in(env: dict[str, str], tree: Path) -> str:
    rc, out = git(env, "commit", "-q", "--allow-empty", "-m", "work", cwd=tree)
    assert rc == 0, out
    return out


@pytest.mark.slow
def test_a_worktree_commit_reports_stray_changes_in_the_primary_checkout(leases):
    env, primary, _one, two = leases
    assert "primary-check" not in commit_in(env, two)
    (primary / "stray.txt").write_text("x\n")
    out = commit_in(env, two)
    assert f"WARNING [primary-check]: {primary} has uncommitted changes" in out, out
    assert "stray.txt" in out, out
    assert "primary-check" not in commit_in(env, primary)  # the primary is not told about itself


@pytest.mark.slow
def test_any_branch_update_in_a_worktree_reports_stray_changes_in_the_primary(leases):
    # red-first: exempt preservation; a guard speedup once warned only for held or protected branches
    env, primary, _one, two = leases
    (primary / "stray.txt").write_text("x\n")
    assert git(env, *NO_HOOKS, "branch", "free", cwd=two)[0] == 0
    for args in (("switch", "-c", "new"), ("branch", "-D", "free")):
        rc, out = git(env, *args, cwd=two)
        assert rc == 0 and "WARNING [primary-check]" in out, (args, out)


@pytest.mark.slow
def test_a_worktree_commit_reports_the_primary_checkout_off_main(leases):
    env, primary, _one, two = leases
    assert git(env, *NO_HOOKS, "switch", "-q", "-c", "side", cwd=primary)[0] == 0
    out = commit_in(env, two)
    assert f"WARNING [primary-check]: {primary} is on side, not main" in out, out


@pytest.mark.slow
def test_bootstrap_links_the_guards_and_a_new_repo_runs_them(phase, tmp_path):
    # red-first: exempt characterization of the shell suite this file replaced
    # The guard links come from base_links_install (phase 1); phase 4's skill links are skills_sh_test.py's.
    box = phase("bin/guard", "git/template", "bin/component.json", "git/component.json", libs=("lib/shell/common.sh", "lib/shell/links.sh"))  # link-ok: base package owns the shared shell library
    home = box.home
    install = box.run('links_load shared mac; base_links_install "${LINKS_ROWS[@]}"')
    assert install.returncode == 0, install.stdout
    pairs = {
        "protect-branches": "bin/guard/protect-branches.sh",
        "protect-refs": "bin/guard/protect-refs.sh",
        "warn-leave-main": "bin/guard/warn-leave-main.sh",
        "reject-agent-trailer": "bin/guard/reject-agent-trailer.sh",
        "template": "git/template",
    }
    for name, rel in pairs.items():
        assert box.points_at(f".config/git/{name}") == str(box.repo / rel), name
    # No rerun here: fix_links_test's rerun fails on any link or backup line, these included.
    env = git_env(home)
    configure(home, home / ".config/git/template")
    repo = tmp_path / "fresh-repo"
    new_repo(env, repo, "main")
    _rc, out = git(env, "switch", "-c", "x", cwd=repo)
    assert warned(out), out
    rc, out = git(env, "commit", "-q", "--allow-empty", "-m",
                  "feat: base\n\nCo-Authored-By: Codebuff <noreply@codebuff.com>", cwd=repo)
    assert rc != 0 and "BLOCKED [commit-msg]" in out, out
