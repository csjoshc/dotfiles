"""~/.gitconfig and the repo's git hooks: a real local file with a managed block, never a link into the repo.

The cases run in bash against a throwaway REPO and HOME with a stub gh and pre-commit;
a bootstrap.sh run and a dt hooks run check that only dt hooks calls lib/shell/git_setup.sh."""  # link-ok: base package owns the shared shell library

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
TRACKED = REPO / "git/gitconfig"
# bootstrap.sh's own shell options, so a function fails here the way it would fail there.
SETUP = 'set -euo pipefail; . "$LIB/common.sh"; . "$LIB/git_setup.sh"; '  # link-ok: base package owns the shared shell library
HOOK_TYPES = "--hook-type pre-commit --hook-type pre-push --hook-type post-merge --hook-type post-rewrite"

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


class GitSetup:
    """lib/shell/git_setup.sh with REPO (a copy of git/gitconfig), HOME and a stub gh and pre-commit under `root`."""

    def __init__(self, root: Path) -> None:
        self.root = root
        # Not this checkout: a link into the repo that gets written through would edit the tracked file.
        self.repo = root / "repo"
        self.home = root / "home"
        self.bin = root / "bin"
        self.hooklog = root / "hooklog"
        self.tracked = self.repo / "git/gitconfig"
        self.tracked.parent.mkdir(parents=True)
        shutil.copy(TRACKED, self.tracked)
        self.home.mkdir()
        self.bin.mkdir()
        for name, body in {"gh": "exit 0", "pre-commit": f"echo \"$PWD $*\" >> '{self.hooklog}'"}.items():
            (self.bin / name).write_text(f"#!/bin/sh\n{body}\n")
            (self.bin / name).chmod(0o755)

    def run(self, function: str = "git_global_setup", dry: bool = False) -> str:
        """Runs one function and returns its output, stdout and stderr interleaved."""
        env = {**os.environ, "HOME": str(self.home), "PATH": f"{self.bin}{os.pathsep}{os.environ['PATH']}",
               "LIB": str(REPO / "lib" / "shell"), "REPO": str(self.repo), "DRY": str(int(dry)),
               "GITCONFIG_SRC": str(self.repo / "git/gitconfig"), "GH_GUARD_SRC": str(self.repo / "git/gh-guard.sh"),
               "STAMP": "20261104-000000"}
        result = subprocess.run(["bash", "-c", SETUP + function], env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=60)
        assert result.returncode == 0, result.stdout
        return result.stdout

    def hooks(self) -> list[str]:
        return self.hooklog.read_text().splitlines() if self.hooklog.exists() else []


@pytest.fixture
def git_setup(tmp_path: Path) -> GitSetup:
    return GitSetup(tmp_path)


@pytest.fixture
def sandbox(sandbox):
    sandbox.stub("gh", "exit 0")
    sandbox.stub("pre-commit", f"echo \"$PWD\" >> '{sandbox.root}/hooklog'")
    return sandbox


def test_dry_run_writes_nothing_but_says_what_it_would(git_setup):
    h = git_setup.home
    out = git_setup.run(dry=True)
    assert not (h / ".gitconfig").exists()
    assert has_line(rf"^write .*{re.escape(str(h))}/\.gitconfig", out), out


@pytest.mark.slow
def test_a_fresh_home_gets_a_real_file_that_includes_the_tracked_config(git_setup):
    h = git_setup.home
    git_setup.run()
    assert (h / ".gitconfig").is_file() and not (h / ".gitconfig").is_symlink()
    assert git_config(h, "--get-all", "include.path").splitlines()[:1] == [str(git_setup.tracked)]
    assert {key: git_config(h, "--get", key) for key in SHARED_DEFAULTS} == SHARED_DEFAULTS
    helpers = git_config(h, "--get-all", "credential.https://github.com.helper").splitlines()
    assert helpers[-1:] == [f"!{git_setup.bin}/gh auth git-credential"], "the gh helper is an absolute path"
    assert git_config(h, "--get", "commit.gpgsign") == "", "no key, so signing stays off"
    (h / ".gitconfig.local").write_text("[core]\n\tpager = less\n")
    assert git_config(h, "--get", "core.pager") == "less", "a local preference overrides shared defaults"


@pytest.mark.slow
def test_global_writes_land_in_the_home_file_and_survive_a_rerun(git_setup):
    h = git_setup.home
    before = git_setup.tracked.read_text()
    git_setup.run()
    assert git(h, "config", "--global", "user.email", "leak@example.test").returncode == 0
    assert "leak@example.test" in (h / ".gitconfig").read_text()
    assert git_setup.tracked.read_text() == before, "a tool writing global config must not touch the repo"
    (h / ".gitconfig.local").write_text("[core]\n\tpager = less\n")
    out = git_setup.run()
    assert has_line(rf"^ok .*{re.escape(str(h))}/\.gitconfig", out), out
    assert not list(h.glob(".gitconfig.pre-bootstrap.*")), "a second run makes no backup"
    assert "leak@example.test" in (h / ".gitconfig").read_text()


@pytest.mark.slow
def test_a_key_turns_signing_on_and_points_at_the_home_dir(git_setup):
    h = git_setup.home
    (h / ".ssh").mkdir()
    (h / ".ssh/id_ed25519.pub").touch()
    git_setup.run()
    assert git_config(h, "--get", "commit.gpgsign") == "true"
    assert git_config(h, "--get", "user.signingkey") == f"{h}/.ssh/id_ed25519.pub"


@pytest.mark.slow
def test_an_existing_file_is_backed_up_and_its_settings_kept(git_setup):
    h = git_setup.home
    (h / ".gitconfig").write_text("[user]\n\tname = Keep Me\n")
    git_setup.run()
    assert list(h.glob(".gitconfig.pre-bootstrap.*"))
    assert git_config(h, "--get", "user.name") == "Keep Me"


@pytest.mark.slow
def test_a_link_into_another_checkout_is_never_written_through(git_setup):
    h = git_setup.home
    old = h / "bootstrap/git/gitconfig"
    old.parent.mkdir(parents=True)
    shutil.copy(TRACKED, old)
    (h / ".gitconfig").symlink_to(old)
    before = git_setup.tracked.read_text()
    out = git_setup.run()
    assert has_line(r"^SKIP .*gitconfig", out), out
    assert (h / ".gitconfig").is_symlink() and (h / ".gitconfig").samefile(old)
    assert git_setup.tracked.read_text() == before


@pytest.mark.slow
def test_a_link_to_anywhere_else_is_never_written_through(git_setup):
    elsewhere = git_setup.root / "elsewhere"
    elsewhere.touch()
    (git_setup.home / ".gitconfig").symlink_to(elsewhere)
    out = git_setup.run()
    assert has_line(r"^SKIP .*gitconfig", out), out
    assert elsewhere.read_text() == ""


@pytest.mark.slow
def test_a_link_into_this_repo_becomes_a_real_file_and_the_tracked_file_is_untouched(git_setup):
    dst = git_setup.home / ".gitconfig"
    dst.symlink_to(git_setup.tracked)
    before = git_setup.tracked.read_bytes()
    out = git_setup.run()
    assert has_line(r"^unlink .*\.gitconfig", out), out
    assert dst.is_file() and not dst.is_symlink()
    assert "# bootstrap: begin" in dst.read_text()
    assert git_setup.tracked.read_bytes() == before


@pytest.mark.slow
def test_only_a_git_checkout_gets_every_hook_type_and_a_dry_run_none(git_setup):
    repo = git_setup.repo
    # An exported tree has the files but no .git, and gets no hooks.
    assert git_setup.run("git_hooks") == ""
    # A linked worktree's .git is a file.
    (repo / ".git").write_text("gitdir: elsewhere\n")
    out = git_setup.run("git_hooks", dry=True)
    assert out == f"hook     pre-commit install in {repo}\n"
    assert git_setup.hooks() == [], "a dry run installs nothing"
    git_setup.run("git_hooks")
    assert git_setup.hooks() == [f"{repo} install {HOOK_TYPES}"]


@pytest.mark.slow
def test_dt_hooks_installs_the_hooks_in_this_checkout(sandbox):
    # One dry run through dt; the full run installs none (test_a_full_run_...), the library tests a real install.
    h = sandbox.home("hooks")
    out = sandbox.dt(h, "hooks", "--dry-run").stdout
    assert has_line(rf"^hook +pre-commit install in {re.escape(str(sandbox.repo))}$", out), out


@pytest.mark.slow
def test_the_global_ignore_keeps_planning_dirs_out_of_every_repo(tmp_path):
    # red-first: exempt characterization of git/ignore, which a full run used to reach.
    proj = tmp_path / "proj"
    git(tmp_path, "init", "-q", str(proj))
    paths = [*PLANNING_PATHS, "src/plan.md"]
    ignored = {p: git(tmp_path, "-c", f"core.excludesFile={REPO}/git/ignore", "-C", str(proj),
                      "check-ignore", "-q", p).returncode == 0 for p in paths}
    assert ignored == {**dict.fromkeys(PLANNING_PATHS, True), "src/plan.md": False}


@pytest.mark.slow
def test_the_base_phase_writes_the_managed_gitconfig_and_links_the_global_ignore(phase):
    # red-first: exempt characterization of the install's calls into lib/shell/git_setup.sh and links.sh.
    # The "no ~/.gitconfig.local" notice and the absence of hooks without the flag are bootstrap.sh's own
    # lines, asserted on the full run in fix_links_test.py.
    box = phase("git/gitconfig", "git/ignore", "git/component.json", libs=("lib/shell/common.sh", "lib/shell/git_setup.sh", "lib/shell/links.sh"))
    h = box.home
    ignore = h / ".config/git/ignore"
    ignore.parent.mkdir(parents=True)
    ignore.write_text("old\n")
    # Stub gh, so the phase never reaches the real one.
    stub = box.root / "bin"
    stub.mkdir()
    (stub / "gh").write_text("#!/bin/sh\nexit 0\n")
    (stub / "gh").chmod(0o755)
    result = box.run('git_global_setup; links_load shared mac; base_links_install "${LINKS_ROWS[@]}"', env={"PATH": f"{stub}{os.pathsep}{os.environ['PATH']}"})
    assert result.returncode == 0, result.stdout
    assert git_config(h, "--get-all", "include.path").splitlines()[:1] == [str(box.repo / "git/gitconfig")]
    assert ignore.samefile(box.repo / "git/ignore")
    assert list(ignore.parent.glob("ignore.pre-bootstrap.*")), "the old ignore file is backed up"


@pytest.mark.slow
def test_the_identity_is_never_guessed():
    assert file_config(TRACKED, "user.useConfigOnly") == "true"
    assert file_config(REPO / "git/gitconfig.local.example", "user.email") == "", "the example sets nothing"
