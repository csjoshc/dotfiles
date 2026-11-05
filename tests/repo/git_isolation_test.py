"""The root conftest.py keeps the caller's git config out of every test repo, whichever way the caller sets it."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=30,
                          check=True).stdout


def test_a_new_repo_sees_only_its_own_config(tmp_path: Path):
    repo = tmp_path / "repo"
    git(tmp_path, "init", "-q", str(repo))
    git(repo, "config", "user.name", "t")
    git(repo, "config", "user.email", "t@t")
    git(repo, "commit", "-q", "--allow-empty", "-m", "base")
    git(repo, "switch", "-q", "-c", "topic")
    origins = git(repo, "config", "--list", "--show-origin").splitlines()
    assert origins and all(line.startswith("file:.git/config\t") for line in origins), origins
    hooks = sorted(p.name for p in (repo / ".git/hooks").glob("*"))
    assert all(name.endswith(".sample") for name in hooks), hooks


def poison(root: Path) -> dict[str, dict[str, str]]:
    """Hooks and a signer that log to root/mark and fail, and the caller env for each way of setting them."""
    hooks, template = root / "hooks", root / "template/hooks"
    for d in (hooks, template, root / "home", root / "xdg/git"):
        d.mkdir(parents=True)
    for name in ("reference-transaction", "commit-msg", "post-checkout", "pre-commit", "post-commit", "gpg"):
        for d in (hooks, template):
            (d / name).write_text(f'#!/bin/sh\necho {name} >>"{root}/mark"\nexit 1\n')
            (d / name).chmod(0o755)
    config = (f"[core]\n\thooksPath = {hooks}\n[init]\n\ttemplateDir = {template.parent}\n"
              f"[commit]\n\tgpgsign = true\n[gpg]\n\tprogram = {hooks}/gpg\n")
    for path in (root / "gitconfig", root / "home/.gitconfig", root / "xdg/git/config"):
        path.write_text(config)
    return {
        "GIT_CONFIG_GLOBAL": {"GIT_CONFIG_GLOBAL": str(root / "gitconfig")},
        "HOME": {"HOME": str(root / "home")},
        "XDG_CONFIG_HOME": {"XDG_CONFIG_HOME": str(root / "xdg")},
        "GIT_TEMPLATE_DIR": {"GIT_TEMPLATE_DIR": str(template.parent)},
        "GIT_CONFIG_COUNT": {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                             "GIT_CONFIG_VALUE_0": str(hooks)},
        "GIT_CONFIG_PARAMETERS": {"GIT_CONFIG_PARAMETERS": f"'core.hookspath'='{hooks}'"},
    }


@pytest.mark.parametrize("path", ["GIT_CONFIG_GLOBAL", "HOME", "XDG_CONFIG_HOME", "GIT_TEMPLATE_DIR",
                                  "GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"])
def test_a_poisoned_caller_reaches_no_test_repo(tmp_path: Path, path: str):
    env = {**os.environ, **poison(tmp_path)[path]}
    # basetemp under tmp_path: six child sessions at once would otherwise prune each other's numbered dirs.
    child = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist",
                            f"--basetemp={tmp_path / 'child'}",
                            f"{__file__}::test_a_new_repo_sees_only_its_own_config"],
                           cwd=REPO, env=env, capture_output=True, text=True, timeout=60, check=False)
    assert child.returncode == 0, child.stdout + child.stderr
    assert not (tmp_path / "mark").exists(), (tmp_path / "mark").read_text()
