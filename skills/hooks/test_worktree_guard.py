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


def test_a_write_in_the_primary_on_a_feature_branch_is_allowed(repo: Path):
    git(repo, "switch", "-c", "feat/x")
    assert edit(repo / "BOM.md", repo)[0] == 0


def test_a_write_in_a_linked_worktree_is_allowed(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    assert edit(work / "BOM.md", work)[0] == 0


def test_the_target_path_decides_when_the_session_sits_in_the_primary(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    assert edit(work / "BOM.md", repo)[0] == 0


def test_planning_state_in_the_primary_is_exempt(repo: Path):
    assert edit(repo / ".agent-local/plan/PRD.md", repo)[0] == 0


def test_apply_patch_reads_the_file_header(repo: Path):
    patch = "*** Begin Patch\n*** Update File: {name}\n@@\n-x\n+y\n*** End Patch"
    blocked = {"tool_name": "apply_patch", "tool_input": {"input": patch.format(name="BOM.md")},
               "cwd": str(repo)}
    assert run(blocked, repo)[0] == 2
    exempt = {**blocked, "tool_input": {"input": patch.format(name=".agent-local/x")}}
    assert run(exempt, repo)[0] == 0


def test_paths_list_blocks_when_any_target_is_non_exempt(repo: Path):
    mixed = {
        "tool_name": "multi_edit",
        "tool_input": {"paths": [str(repo / ".agent-local/plan.md"), str(repo / "BOM.md")]},
        "cwd": str(repo),
    }
    code, err = run(mixed, repo)
    assert code == 2
    assert "primary checkout on main" in err

    all_exempt = {
        "tool_name": "multi_edit",
        "tool_input": {"paths": [str(repo / ".agent-local/a.md"), str(repo / ".handoff/b.md")]},
        "cwd": str(repo),
    }
    assert run(all_exempt, repo)[0] == 0


def test_paths_list_blocks_primary_even_after_worktree_target(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    mixed = {
        "tool_name": "multi_edit",
        "tool_input": {"paths": [str(work / "BOM.md"), str(repo / "BOM.md")]},
        "cwd": str(work),
    }
    assert run(mixed, work)[0] == 2


def test_apply_patch_multi_file_blocks_when_any_target_is_non_exempt(repo: Path):
    mixed_patch = (
        "*** Begin Patch\n"
        "*** Update File: .agent-local/notes.md\n@@\n-a\n+b\n"
        "*** Update File: BOM.md\n@@\n-x\n+y\n"
        "*** End Patch"
    )
    mixed = {"tool_name": "apply_patch", "tool_input": {"input": mixed_patch}, "cwd": str(repo)}
    assert run(mixed, repo)[0] == 2

    new_subdir_patch = (
        "*** Begin Patch\n"
        "*** Update File: .agent-local/notes.md\n@@\n-a\n+b\n"
        "*** Add File: new_sub/file.py\n+x = 1\n"
        "*** End Patch"
    )
    new_subdir = {"tool_name": "apply_patch", "tool_input": {"input": new_subdir_patch}, "cwd": str(repo)}
    assert run(new_subdir, repo)[0] == 2

    move_patch = (
        "*** Begin Patch\n"
        "*** Update File: .agent-local/draft.md\n"
        "*** Move to: BOM.md\n@@\n-a\n+b\n"
        "*** End Patch"
    )
    move = {"tool_name": "apply_patch", "tool_input": {"input": move_patch}, "cwd": str(repo)}
    assert run(move, repo)[0] == 2

    exempt_patch = (
        "*** Begin Patch\n"
        "*** Update File: .agent-local/notes.md\n@@\n-a\n+b\n"
        "*** Add File: .handoff/summary.md\n+done\n"
        "*** End Patch"
    )
    exempt = {"tool_name": "apply_patch", "tool_input": {"input": exempt_patch}, "cwd": str(repo)}
    assert run(exempt, repo)[0] == 0


def test_outside_a_repository_nothing_is_blocked(tmp_path: Path):
    assert edit(tmp_path / "x.md", tmp_path)[0] == 0


def test_a_shell_call_is_not_this_guard_s_business(repo: Path):
    payload = {"tool_name": "Bash", "tool_input": {"command": "touch x"}, "cwd": str(repo)}
    assert run(payload, repo)[0] == 0


def test_a_malformed_payload_fails_open(repo: Path):
    assert run("{not json", repo)[0] == 0


def test_notebook_edit_reads_notebook_path(repo: Path):
    blocked = {"tool_name": "notebook_edit", "tool_input": {"notebook_path": str(repo / "nb.ipynb")}, "cwd": str(repo)}
    code, err = run(blocked, repo)
    assert code == 2
    assert "primary checkout on main" in err
    exempt = {**blocked, "tool_input": {"notebook_path": str(repo / ".agent-local/nb.ipynb")}}
    assert run(exempt, repo)[0] == 0


def test_symlink_in_worktree_pointing_to_primary_is_blocked(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    link = work / "link.md"
    link.symlink_to(repo / "BOM.md")
    code, err = edit(link, work)
    assert code == 2
    assert "primary checkout on main" in err


def test_omp_entries_list_blocks_primary_from_worktree_and_after_exempt(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    from_worktree = {
        "tool_name": "edit",
        "tool_input": {"entries": [{"path": str(work / "ok.md")}, {"path": str(repo / "BOM.md")}]},
        "cwd": str(work),
    }
    code, err = run(from_worktree, work)
    assert code == 2
    assert "primary checkout on main" in err

    mixed_primary = {
        "tool_name": "edit",
        "tool_input": {"path": str(repo / ".agent-local/plan.md"), "entries": [{"path": str(repo / "BOM.md")}]},
        "cwd": str(repo),
    }
    assert run(mixed_primary, repo)[0] == 2


def test_opencode_patch_text_blocks_primary_and_exempts_planning_state(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    blocked = {
        "tool_name": "patch",
        "tool_input": {"patchText": f"*** Begin Patch\n*** Update File: {repo / 'BOM.md'}\n@@\n-x\n+y\n*** End Patch"},
        "cwd": str(work),
    }
    code, err = run(blocked, work)
    assert code == 2
    assert "primary checkout on main" in err

    exempt = {
        "tool_name": "patch",
        "tool_input": {"patchText": "*** Begin Patch\n*** Update File: .agent-local/notes.md\n@@\n-x\n+y\n*** End Patch"},
        "cwd": str(repo),
    }
    assert run(exempt, repo)[0] == 0


def test_empty_patch_field_does_not_mask_input_patch(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    payload = {
        "tool_name": "apply_patch",
        "tool_input": {
            "patch": "",
            "input": f"*** Begin Patch\n*** Update File: {repo / 'BOM.md'}\n@@\n-x\n+y\n*** End Patch",
        },
        "cwd": str(work),
    }
    assert run(payload, work)[0] == 2


def test_multi_target_edit_caches_git_probes_and_respects_total_budget(repo: Path, tmp_path: Path):
    work = tmp_path / "work"
    git(repo, "worktree", "add", "-b", "feat/x", str(work))
    patch = "*** Begin Patch\n" + "".join(f"*** Update File: f{i}.py\n" for i in range(10)) + "*** End Patch"
    payload = {"tool_name": "apply_patch", "tool_input": {"input": patch}, "cwd": str(work)}
    with mock.patch.object(guard.subprocess, "run", wraps=guard.subprocess.run) as spy:
        assert run(payload, work)[0] == 0
        assert spy.call_count <= 2

    with mock.patch.object(guard, "BUDGET", 0.0), mock.patch.object(guard.subprocess, "run") as spy:
        assert run({"tool_name": "Edit", "tool_input": {"file_path": str(repo / "BOM.md")}, "cwd": str(repo)}, repo)[0] == 0
        assert spy.call_count == 0


def test_delete_file_patch_header_is_blocked(repo: Path):
    # red-first: exempt pins existing Delete File patch header coverage
    payload = {
        "tool_name": "apply_patch",
        "tool_input": {"input": "*** Begin Patch\n*** Delete File: BOM.md\n*** End Patch"},
        "cwd": str(repo),
    }
    assert run(payload, repo)[0] == 2
