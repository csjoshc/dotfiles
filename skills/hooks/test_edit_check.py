"""edit_check.py hook mode: ruff findings on the lines an agent just changed."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import edit_check  # noqa: E402

SCRIPT = HERE / "edit_check.py"


def git(repo: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(repo), *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout


def new_repo(path: Path) -> Path:
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(path)], check=True)
    return path


@pytest.fixture(scope="module")
def repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """One repo for the module: no ruff config at the root, `cfg/` configures ruff with F and B."""
    root = new_repo(tmp_path_factory.mktemp("edit-check") / "repo")
    (root / "README.md").write_text("readme\n")
    (root / "cfg").mkdir()
    (root / "cfg/pyproject.toml").write_text('[tool.ruff.lint]\nselect = ["F", "B"]\n')
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def committed(repo: Path, rel: str, text: str) -> Path:
    path = repo / rel
    path.write_text(text)
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", rel)
    return path


def hook(stdin: str) -> str:
    """main() in this process, returning stdout; it must exit 0 whatever the input."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(sys, "stdin", io.StringIO(stdin))
        # A probe timeout skips the file silently, so a loaded machine must not turn findings into "".
        patch.setattr(edit_check, "PROBE_TIMEOUT", 60.0)
        assert edit_check.main() == 0
    return out.getvalue()


def edit(path: Path) -> str:
    """The hook's stdout after a Devin edit of path."""
    return hook(json.dumps({"tool_name": "edit", "cwd": str(path.parent),
                            "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}}))


def context(out: str) -> str:
    data = json.loads(out)
    assert data["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    return data["hookSpecificOutput"]["additionalContext"]


def test_clean_edit_prints_nothing(repo: Path) -> None:
    path = committed(repo, "clean.py", "x = 1\n")
    path.write_text("x = 1\ny = x + 1\n")
    assert edit(path) == ""


def test_undefined_name_on_changed_line_is_reported(repo: Path) -> None:
    path = committed(repo, "undefined.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    text = context(edit(path))
    assert text.splitlines()[0] == "edit-check found issues on lines you changed:"
    assert "undefined.py:2: F821 Undefined name `missing_name`" in text.splitlines()


def test_untouched_findings_are_counted_not_listed(repo: Path) -> None:
    path = committed(repo, "mixed.py", "print(old_name)\nx = 1\n")
    path.write_text("print(old_name)\nx = 1\nprint(new_name)\n")
    lines = context(edit(path)).splitlines()
    assert lines == ["edit-check found issues on lines you changed:",
                     "mixed.py:3: F821 Undefined name `new_name`",
                     "mixed.py: 1 other finding on lines you did not change"]


def test_old_findings_alone_stay_silent(repo: Path) -> None:
    path = committed(repo, "old.py", "print(old_name)\n")
    path.write_text("print(old_name)\nx = 1\n")
    assert edit(path) == ""


def test_unused_import_is_not_reported(repo: Path) -> None:
    path = committed(repo, "cfg/imports.py", "x = 1\n")
    path.write_text("import os\nx = 1\nprint(missing_name)\n")
    lines = context(edit(path)).splitlines()
    assert lines[1:] == ["cfg/imports.py:3: F821 Undefined name `missing_name`"]


def test_untracked_file_checks_every_line(repo: Path, tmp_path: Path) -> None:
    untracked = repo / "untracked.py"
    untracked.write_text("print(missing_name)\n")
    assert "untracked.py:1: F821" in context(edit(untracked))

    fresh = new_repo(tmp_path / "fresh")
    staged = fresh / "staged.py"
    staged.write_text("print(missing_name)\n")
    git(fresh, "add", "staged.py")
    assert "staged.py:1: F821" in context(edit(staged))


def test_file_outside_git_is_skipped(tmp_path: Path) -> None:
    path = tmp_path / "loose.py"
    path.write_text("print(missing_name)\n")
    assert edit(path) == ""


def test_unconfigured_repo_reports_only_bug_class(repo: Path) -> None:
    path = committed(repo, "bugclass.py", "x = 1\n")
    path.write_text(f"x = 1\nl = 1\ns = '{'a' * 130}'\nprint(missing_name)\n")
    lines = context(edit(path)).splitlines()
    assert lines[1:] == ["bugclass.py:4: F821 Undefined name `missing_name`"]


def test_repo_ruff_config_is_used(repo: Path) -> None:
    path = committed(repo, "cfg/defaults.py", "x = 1\n")
    path.write_text("x = 1\n\n\ndef f(items=[]):\n    return items\n")
    lines = context(edit(path)).splitlines()
    assert len(lines) == 2 and lines[1].startswith("cfg/defaults.py:4: B006 "), lines


PATCH = """*** Begin Patch
*** Update File: src/a.py
@@
-x = 1
+x = 2
*** Add File: b.py
+y = 1
*** Update File: old.py
*** Move to: pkg/new.py
*** End Patch"""


@pytest.mark.pure
@pytest.mark.parametrize(("tool_input", "expected"), [
    ({"file_path": "/r/a.py", "old_string": "x", "new_string": "y"}, ["/r/a.py"]),  # Claude Edit, Devin edit
    ({"file_path": "/r/a.py", "content": "x = 1\n"}, ["/r/a.py"]),  # Claude Write, Devin write
    ({"file_path": "/r/a.py", "edits": [{"old_string": "x", "new_string": "y"}]}, ["/r/a.py"]),  # MultiEdit
    ({"file_path": "rel/a.py", "content": ""}, ["/w/rel/a.py"]),
    ({"path": "a.py"}, ["/w/a.py"]),
    ({"patch": PATCH}, ["/w/src/a.py", "/w/b.py", "/w/old.py", "/w/pkg/new.py"]),  # Devin apply_patch
    ({"input": "*** Update File: /abs/c.py\r\n@@\n"}, ["/abs/c.py"]),
], ids=["edit", "write", "multiedit", "relative", "path-key", "apply-patch", "absolute-patch"])
def test_paths_from_each_tool_payload(tool_input: dict, expected: list[str]) -> None:
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": tool_input}) == [Path(p) for p in expected]


@pytest.mark.pure
def test_paths_without_cwd_resolve_against_process_cwd(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert edit_check.edited_paths({"tool_input": {"file_path": "a.py"}}) == [Path.cwd() / "a.py"]


@pytest.mark.pure
@pytest.mark.parametrize(("diff", "expected"), [
    ("@@ -1,0 +2 @@\n+x\n", {2}),
    ("@@ -3,2 +3,3 @@\n@@ -9 +10,0 @@\n@@ -20,1 +21,2 @@\n", {3, 4, 5, 21, 22}),
    ("", set()),
])
def test_changed_lines_come_from_hunk_headers(diff: str, expected: set[int]) -> None:
    assert edit_check.changed_lines(diff) == expected


@pytest.mark.parametrize("stdin", [
    "not json",
    "[1, 2]",
    json.dumps({"tool_name": "Edit", "tool_input": {}}),
    json.dumps({"tool_name": "Edit", "tool_input": "x.py"}),
])
def test_unusable_payloads_are_ignored(stdin: str) -> None:
    assert hook(stdin) == ""


def test_non_python_path_is_ignored(repo: Path) -> None:
    (repo / "README.md").write_text("readme\nprint(missing_name)\n")
    assert edit(repo / "README.md") == ""


@pytest.fixture
def git_only_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A bin dir holding only git, set as PATH; a test adds its own ruff there or leaves it out."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    git_path = shutil.which("git")
    assert git_path
    (bin_dir / "git").symlink_to(git_path)
    monkeypatch.setenv("PATH", str(bin_dir))
    yield bin_dir


def test_missing_ruff_is_silent(repo: Path, git_only_path: Path) -> None:
    path = committed(repo, "noruff.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    assert edit(path) == ""


@pytest.mark.slow
def test_slow_tool_yields_one_line(repo: Path, git_only_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # exec, so the timeout kills the process holding the pipes, not a shell parent.
    ruff = git_only_path / "ruff"
    ruff.write_text("#!/bin/sh\nexec /bin/sleep 10\n")
    ruff.chmod(0o755)
    monkeypatch.setattr(edit_check, "TOOL_TIMEOUT", 0.5)
    path = committed(repo, "slow.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    assert context(edit(path)) == "edit-check: ruff timed out after 0.5 s"


def test_crashing_tool_yields_one_line(repo: Path, git_only_path: Path) -> None:
    ruff = git_only_path / "ruff"
    ruff.write_text("#!/bin/sh\necho boom >&2\nexit 2\n")
    ruff.chmod(0o755)
    path = committed(repo, "crash.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    assert context(edit(path)) == "edit-check: ruff failed (exit 2)"


def test_output_is_capped(repo: Path) -> None:
    path = committed(repo, "many.py", "x = 1\n")
    path.write_text("x = 1\n" + "".join(f"print(missing_{i})\n" for i in range(30)))
    lines = context(edit(path)).splitlines()
    findings = [line for line in lines if " F821 " in line]
    assert len(findings) == 20
    assert findings[0].startswith("many.py:2: ") and findings[-1].startswith("many.py:21: ")
    assert lines[-1] == "edit-check: 10 more findings on changed lines not shown"


def test_hook_leaves_file_and_status_unchanged(repo: Path) -> None:
    path = committed(repo, "readonly.py", "import os\nx = 1\n")
    path.write_text("import os\nx = 1\nprint( missing_name )\n")
    before = path.read_bytes(), git(repo, "status", "--porcelain")
    assert context(edit(path))
    assert (path.read_bytes(), git(repo, "status", "--porcelain")) == before


def test_script_entry_point_reads_stdin(repo: Path) -> None:
    path = committed(repo, "entry.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    payload = {"tool_name": "edit", "cwd": str(repo),
               "tool_input": {"file_path": "entry.py", "old_string": "a", "new_string": "b"}}
    proc = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(payload), capture_output=True,
                          text=True, check=False, cwd="/", env=os.environ, timeout=30)
    assert proc.returncode == 0, proc.stderr
    assert context(proc.stdout).splitlines()[1:] == ["entry.py:2: F821 Undefined name `missing_name`"]
