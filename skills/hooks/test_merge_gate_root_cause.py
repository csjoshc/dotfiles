"""Regressions from Codex session cwd, the system Python runtime and slow git probes."""

import importlib.util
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


def test_slow_git_keeps_primary_on_main(main_and_feature: tuple[Path, Path], tmp_path: Path) -> None:
    main, _ = main_and_feature
    result = gate("git checkout -b topic", main, slow_git(tmp_path, "sleep 1.2"))
    # Two slow probes can outlast the budget on a loaded machine; either way the call is blocked.
    assert result.returncode == 2, result.stderr
    assert "BLOCKED [merge-gate]" in result.stderr


def test_git_that_never_answers_blocks_with_a_retry_hint(main_and_feature: tuple[Path, Path],
                                                         tmp_path: Path) -> None:
    _, feature = main_and_feature
    # exec, so the probe's timeout kills the sleeper itself and no child holds the pipe open.
    result = gate("git checkout -b topic", feature, slow_git(tmp_path, "exec sleep 30"))
    assert result.returncode == 2
    assert "did not answer" in result.stderr and "retry" in result.stderr
    assert "moving the primary checkout" not in result.stderr


def test_probe_budget_fits_inside_the_hook_timeout() -> None:
    # Deterministic stand-in for a wall-clock bound: startup plus probes must end inside the 5 s hook timeout.
    spec = importlib.util.spec_from_file_location("merge_gate", GATE)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.PROBE_BUDGET <= 5


def test_git_c_allows_history_change_in_feature_checkout(main_and_feature: tuple[Path, Path]) -> None:
    main, feature = main_and_feature
    # red-first: exempt; -C target resolution already exists and is the safe usage pattern.
    result = gate(f"git -C {feature} rebase main", main)
    assert result.returncode == 0, result.stderr


def test_git_c_keeps_primary_main_protected(main_and_feature: tuple[Path, Path]) -> None:
    main, feature = main_and_feature
    # red-first: exempt; explicit main targeting must stay blocked from a feature session.
    result = gate(f"git -C {main} merge feat", feature)
    assert result.returncode == 2


def test_protected_branch_block_reports_session_cwd(main_and_feature: tuple[Path, Path]) -> None:
    main, _ = main_and_feature
    result = gate("git merge feat", main)
    assert result.returncode == 2
    assert f"hook cwd: {main}" in result.stderr


def test_system_python_can_load_gate() -> None:
    system_python = "/usr/bin/python3"
    if not os.path.exists(system_python):
        pytest.skip("no system Python at /usr/bin/python3")
    version = subprocess.run(
        [system_python, "-c", "import json, sys; print(json.dumps(sys.version_info[:2]))"],
        capture_output=True, text=True, check=True).stdout
    if tuple(json.loads(version)) >= (3, 10):
        pytest.skip("system Python already supports evaluated union annotations")
    proc = subprocess.run([system_python, str(GATE)], input=json.dumps({"tool_name": "Read"}),
                          capture_output=True, text=True, check=False, cwd="/", env=ENV)
    assert proc.returncode == 0, proc.stderr
