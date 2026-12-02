"""Regressions from Codex session cwd, the system Python runtime and slow git probes."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

# Real git, pytest and background processes: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

GATE = Path(__file__).with_name("merge-gate.py")
ENV = {key: value for key, value in os.environ.items()
       if key not in {"DEVIN_PROJECT_DIR", "CLAUDE_PROJECT_DIR"}}


@pytest.fixture
def main_and_feature(tmp_path: Path) -> tuple[Path, Path]:
    main = tmp_path / "repo"
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(main)]
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(main)], check=True)
    subprocess.run([*git, "commit", "-q", "--allow-empty", "-m", "base"], check=True)
    subprocess.run([*git, "worktree", "add", "-q", "-b", "feat", ".worktrees/feat"], check=True)
    return main, main / ".worktrees" / "feat"


def gate(command: str, session: Path, env: dict[str, str] = ENV) -> subprocess.CompletedProcess[str]:
    payload = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": str(session)}
    return subprocess.run([sys.executable, str(GATE)], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd="/", env=env)


def slow_git(tmp_path: Path, delay: str) -> dict[str, str]:
    """ENV with a git on PATH that runs `delay` first, the way a loaded machine stalls git."""
    shim = tmp_path / "shim"
    shim.mkdir()
    (shim / "git").write_text(f'#!/bin/sh\n{delay}\nexec {shutil.which("git")} "$@"\n')
    (shim / "git").chmod(0o755)
    return {**ENV, "PATH": f"{shim}{os.pathsep}{ENV['PATH']}"}


# Under load (10-20 agents behind an endpoint scanner) one probe took over the old 1 s limit,
# and `git checkout -b` in a lease was blocked as if it moved the primary checkout off main.
def test_slow_git_lets_a_linked_worktree_branch(main_and_feature: tuple[Path, Path],
                                                tmp_path: Path) -> None:
    _, feature = main_and_feature
    result = gate("git checkout -b topic", feature, slow_git(tmp_path, "sleep 1.2"))
    assert result.returncode == 0, result.stderr














