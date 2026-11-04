"""The ~/.gitconfig handling in bootstrap.sh: a real local file with a managed block, never a link into the repo.

Every case runs bootstrap.sh against a throwaway HOME with conftest.py's stubs plus a stub gh.
"""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TRACKED = REPO / "git/gitconfig"

# What a fresh home gets from the tracked file.
SHARED_DEFAULTS = {
    "filter.lfs.required": "true",
    "core.pager": "delta",
    # Unified diffs for narrow panes.
    "delta.side-by-side": "false",
    "delta.navigate": "true",
    "diff.tool": "delta",
    "difftool.delta.cmd": 'delta -- "$LOCAL" "$REMOTE"',
    # No second pager nested around delta.
    "pager.difftool": "false",
    "merge.conflictStyle": "zdiff3",
    "rerere.enabled": "true",
    # Reused resolutions still need staging.
    "rerere.autoupdate": "false",
    "fetch.prune": "true",
}

# Local planning dirs the global ignore file keeps out of every repo, with no per-repo edit.
PLANNING_PATHS = [
    ".plan/PRD.md", ".tickets/01-a.md", ".handoff/plan-x.md", "sub/.claude/settings.local.json", ".memory.md",
    "sub/dir/.memory.md", ".agent-local/memory.md", "sub/.agent-local/x", ".agent-local/plan/x",
    ".agent-local/tickets/x", ".agent-local/handoff/x",
]


def git(home: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Runs git as `home`'s user, so --global means `home`/.gitconfig."""
    return subprocess.run(["git", *args], env={**os.environ, "HOME": str(home)},
                          capture_output=True, text=True, timeout=30, check=False)


def git_config(home: Path, *args: str) -> str:
    return git(home, "config", "--global", "--includes", *args).stdout.rstrip("\n")


def file_config(path: Path, key: str) -> str:
    return subprocess.run(["git", "config", "--file", str(path), "--get", key],
                          capture_output=True, text=True, timeout=30, check=False).stdout.rstrip("\n")


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


@pytest.fixture
def sandbox(sandbox):
    sandbox.stub("gh", "exit 0")
    return sandbox


def test_dry_run_writes_nothing_but_says_what_it_would(sandbox):
    h = sandbox.home("dry")
    out = sandbox.run(h, "--dry-run")
    assert not (h / ".gitconfig").exists()
    assert has_line(rf"^write .*{re.escape(str(h))}/\.gitconfig", out), out


def test_a_fresh_home_gets_a_real_file_that_includes_the_tracked_config(sandbox):
    h = sandbox.home("fresh")
    out = sandbox.run(h)
    assert (h / ".gitconfig").is_file() and not (h / ".gitconfig").is_symlink()
    assert git_config(h, "--get-all", "include.path").splitlines()[:1] == [str(sandbox.repo / "git/gitconfig")]
    assert {key: git_config(h, "--get", key) for key in SHARED_DEFAULTS} == SHARED_DEFAULTS
    helpers = git_config(h, "--get-all", "credential.https://github.com.helper").splitlines()
    assert helpers[-1:] == [f"!{sandbox.bin}/gh auth git-credential"], "the gh helper is an absolute path"
    assert git_config(h, "--get", "commit.gpgsign") == "", "no key, so signing stays off"
    assert has_line(r"^git: no ~/\.gitconfig\.local", out), out
    (h / ".gitconfig.local").write_text("[core]\n\tpager = less\n")
    assert git_config(h, "--get", "core.pager") == "less", "a local preference overrides shared defaults"


def test_global_writes_land_in_the_home_file_and_survive_a_rerun(sandbox):
    h = sandbox.home("edits")
    tracked = sandbox.repo / "git/gitconfig"
    before = tracked.read_text()
    sandbox.run(h)
    assert git(h, "config", "--global", "user.email", "leak@example.test").returncode == 0
    assert "leak@example.test" in (h / ".gitconfig").read_text()
    assert tracked.read_text() == before, "a tool writing global config must not touch the repo"
    (h / ".gitconfig.local").write_text("[core]\n\tpager = less\n")
    out = sandbox.run(h)
    assert has_line(rf"^ok .*{re.escape(str(h))}/\.gitconfig", out), out
    assert not list(h.glob(".gitconfig.pre-bootstrap.*")), "a second run makes no backup"
    assert "leak@example.test" in (h / ".gitconfig").read_text()


def test_a_key_turns_signing_on_and_points_at_the_home_dir(sandbox):
    h = sandbox.home("key")
    (h / ".ssh").mkdir()
    (h / ".ssh/id_ed25519.pub").touch()
    sandbox.run(h)
    assert git_config(h, "--get", "commit.gpgsign") == "true"
    assert git_config(h, "--get", "user.signingkey") == f"{h}/.ssh/id_ed25519.pub"


def test_an_existing_file_is_backed_up_and_its_settings_kept(sandbox):
    h = sandbox.home("existing")
    (h / ".gitconfig").write_text("[user]\n\tname = Keep Me\n")
    sandbox.run(h)
    assert list(h.glob(".gitconfig.pre-bootstrap.*"))
    assert git_config(h, "--get", "user.name") == "Keep Me"


def test_a_link_into_another_checkout_is_never_written_through(sandbox):
    h = sandbox.home("oldlink")
    old = h / "bootstrap/git/gitconfig"
    old.parent.mkdir(parents=True)
    shutil.copy(TRACKED, old)
    (h / ".gitconfig").symlink_to(old)
    tracked = sandbox.repo / "git/gitconfig"
    before = tracked.read_text()
    out = sandbox.run(h)
    assert has_line(r"^SKIP .*gitconfig", out), out
    assert (h / ".gitconfig").is_symlink() and (h / ".gitconfig").samefile(old)
    assert tracked.read_text() == before


def test_a_link_to_anywhere_else_is_never_written_through(sandbox):
    h = sandbox.home("foreign")
    elsewhere = sandbox.root / "elsewhere"
    elsewhere.touch()
    (h / ".gitconfig").symlink_to(elsewhere)
    out = sandbox.run(h)
    assert has_line(r"^SKIP .*gitconfig", out), out
    assert elsewhere.read_text() == ""


def test_git_hooks_install_only_with_the_flag_and_only_in_repos_with_a_config(sandbox):
    log = sandbox.root / "hooklog"
    log.touch()
    sandbox.stub("pre-commit", 'echo "$PWD" >> "$HOOKLOG"')
    env = {"HOOKLOG": str(log)}
    h = sandbox.home("hooks")
    sandbox.run(h, env=env)
    assert log.read_text() == "", "no hooks without the flag"
    sandbox.run(h, "--dry-run", "--git-hooks", env=env)
    assert log.read_text() == "", "a dry run installs nothing"
    sandbox.run(h, "--git-hooks", env=env)
    assert log.read_text().splitlines() == [str(sandbox.repo)]


def test_the_global_ignore_keeps_planning_dirs_out_of_every_repo(sandbox):
    h = sandbox.home("ignore")
    ignore = h / ".config/git/ignore"
    ignore.parent.mkdir(parents=True)
    ignore.write_text("old\n")
    sandbox.run(h)
    assert ignore.samefile(sandbox.repo / "git/ignore")
    assert list(ignore.parent.glob("ignore.pre-bootstrap.*")), "the old ignore file is backed up"
    proj = h / "proj"
    git(h, "init", "-q", str(proj))
    paths = [*PLANNING_PATHS, "src/plan.md"]
    ignored = {p: git(h, "-C", str(proj), "check-ignore", "-q", p).returncode == 0 for p in paths}
    assert ignored == {**dict.fromkeys(PLANNING_PATHS, True), "src/plan.md": False}


def test_the_identity_is_never_guessed():
    assert file_config(TRACKED, "user.useConfigOnly") == "true"
    assert file_config(REPO / "git/gitconfig.local.example", "user.email") == "", "the example sets nothing"
