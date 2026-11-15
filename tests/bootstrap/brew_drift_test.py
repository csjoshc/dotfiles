"""brew-drift reports Brewfile entries that are not installed, and ignores everything else.

A fake brew serves the lists each case sets. Nothing on this machine is read.
"""

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "skills/brew-drift/scripts/brew-drift.sh"
BREW = """#!/bin/sh
case "$*" in
  "leaves --installed-on-request") printf '%s' "$FAKE_LEAVES" ;;
  "list --formula") printf '%s' "$FAKE_FORMULAE" ;;
  "list --cask") printf '%s' "$FAKE_CASKS" ;;
  *) echo "unexpected brew call: $*" >&2; exit 99 ;;
esac
"""


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    (root / "Brewfile").write_text('brew "git"\nbrew "acme/tap/widget"\ncask "obsidian"\n')
    brew = tmp_path / "bin" / "brew"
    brew.parent.mkdir()
    brew.write_text(BREW)
    brew.chmod(0o755)
    return root


def audit(repo: Path, leaves: str, formulae: str, casks: str) -> subprocess.CompletedProcess[str]:
    env = {
        **os.environ,
        "PATH": f"{repo.parent / 'bin'}{os.pathsep}{os.environ['PATH']}",
        "DOTFILES_REPO": str(repo),
        "FAKE_LEAVES": leaves,
        "FAKE_FORMULAE": formulae,
        "FAKE_CASKS": casks,
    }
    return subprocess.run([str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)


def test_extra_packages_are_not_this_repos_business(repo: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    result = audit(repo, "git\nwidget\nfoo\nnvm\n", "git\nwidget\nfoo\nnvm\nlibdep\n", "obsidian\nslack\n")
    assert result.returncode == 0, result.stderr
    # The whole output on both streams, so no hand-installed name (nvm, slack, foo) slips in.
    assert (result.stdout, result.stderr) == ("brew-drift: clean\n", "")


def test_a_missing_brewfile_formula_is_missing_by_its_short_name(repo: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    result = audit(repo, "git\n", "git\n", "obsidian\n")
    assert result.returncode == 1
    assert "MISSING    widget" in result.stdout.splitlines()


def test_a_declared_formula_installed_as_a_dependency_is_not_missing(repo: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    result = audit(repo, "widget\n", "git\nwidget\n", "obsidian\n")
    assert result.returncode == 0, result.stdout
    assert "MISSING" not in result.stdout


def test_no_brew_on_path_exits_2(repo: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    env = {**os.environ, "PATH": "/usr/bin:/bin", "DOTFILES_REPO": str(repo)}
    result = subprocess.run([str(SCRIPT)], env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 2, result.stdout + result.stderr
