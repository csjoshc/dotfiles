"""worktree-guard blocks edits in the primary checkout while it is on a protected branch."""

import contextlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from unittest import mock

import pytest

GUARD = Path(__file__).with_name("worktree-guard.py")
ENV = {k: v for k, v in os.environ.items() if k not in {"DEVIN_PROJECT_DIR", "CLAUDE_PROJECT_DIR"}}

_spec = importlib.util.spec_from_file_location("worktree_guard", GUARD)
assert _spec and _spec.loader
guard = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(guard)
# The guard fails open when git outlasts its 2 s probe budget, so under host load a test that
# expects a block read exit 0. A long budget keeps these tests about the decision, not the speed.
setattr(guard, "BUDGET", 60.0)  # noqa: B010 - a loaded module has no declared BUDGET for mypy


def run(payload: dict | str, cwd: Path) -> tuple[int, str]:
    stdin = payload if isinstance(payload, str) else json.dumps(payload)
    stderr = io.StringIO()
    with (mock.patch.object(sys, "stdin", io.StringIO(stdin)), mock.patch.dict(os.environ, ENV, clear=True),
          contextlib.chdir(cwd), contextlib.redirect_stderr(stderr)):
        return guard.main(), stderr.getvalue()


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com",
                    *args], check=True, capture_output=True, text=True, env=ENV)


def edit(path: Path, cwd: Path, tool: str = "Edit") -> tuple[int, str]:
    return run({"tool_name": tool, "tool_input": {"file_path": str(path)}, "cwd": str(cwd)}, cwd)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "commit", "--allow-empty", "-m", "init")
    return root


def test_a_write_in_the_primary_on_main_is_blocked(repo: Path):
    code, err = edit(repo / "BOM.md", repo)
    assert code == 2
    assert "primary checkout on main" in err
    assert "worktree" in err




































