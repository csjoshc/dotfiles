"""edit_check.py hook mode: lint findings on the lines an agent just changed."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[2] / "lib/tools"  # link-ok: base package owns the repository tooling
sys.path.insert(0, str(HERE))
import edit_check  # noqa: E402  # link-ok: base package owns the repository tooling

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


@pytest.fixture(scope="module")
def configured(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A repo that turns on mypy and selene, and whose .shellcheckrc disables SC2034."""
    root = new_repo(tmp_path_factory.mktemp("edit-check") / "configured")
    # pretty wraps mypy's messages over lines; the hook must still read them whole.
    (root / "pyproject.toml").write_text("[tool.mypy]\npretty = true\n")
    (root / "selene.toml").write_text("")
    (root / ".shellcheckrc").write_text("disable=SC2034\n")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def needs(*tools: str) -> pytest.MarkDecorator:
    missing = [tool for tool in tools if not shutil.which(tool)]
    return pytest.mark.skipif(bool(missing), reason=f"not installed: {', '.join(missing)}")


def committed(repo: Path, rel: str, text: str) -> Path:
    path = repo / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(repo, "add", rel)
    git(repo, "commit", "-q", "-m", rel)
    return path


def hook(stdin: str, tool_timeout: float = 60.0) -> str:
    """main() in this process, returning stdout; it must exit 0 whatever the input."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(sys, "stdin", io.StringIO(stdin))
        # A probe timeout skips the file silently, and a tool timeout replaces its findings with one
        # line, so a loaded machine must not turn either into "". A test that wants a timeout asks here.
        patch.setattr(edit_check, "PROBE_TIMEOUT", 60.0)
        patch.setattr(edit_check, "TOOL_TIMEOUT", tool_timeout)
        assert edit_check.main() == 0
    return out.getvalue()


def hook_real_budgets(stdin: str) -> tuple[str, float]:
    """main() at the shipped probe and tool budgets (no raises), timed."""
    out = io.StringIO()
    start = time.perf_counter()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(sys, "stdin", io.StringIO(stdin))
        assert edit_check.main() == 0
    return out.getvalue(), time.perf_counter() - start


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


def test_codex_apply_patch_reports_the_edited_file(repo: Path) -> None:
    path = repo / "codex_patch.py"
    path.write_text("print(codex_undefined)\n")
    payload = {"tool_name": "apply_patch", "cwd": str(repo), "tool_input": {
        "command": "*** Begin Patch\n*** Add File: codex_patch.py\n+print(codex_undefined)\n*** End Patch",
    }}
    assert "codex_patch.py:1: F821 Undefined name `codex_undefined`" in context(hook(json.dumps(payload)))
    assert hook(json.dumps(dict(payload, tool_name="exec_command"))) == ""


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


def test_unconfigured_repo_leaves_no_ruff_cache(tmp_path: Path) -> None:
    fresh = new_repo(tmp_path / "fresh")
    path = committed(fresh, "a.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    assert "a.py:2: F821" in context(edit(path))
    assert not (fresh / ".ruff_cache").exists()


def test_textconv_driver_does_not_shift_changed_lines(tmp_path: Path) -> None:
    fresh = new_repo(tmp_path / "fresh")
    (fresh / ".gitattributes").write_text("*.py diff=pad\n")
    # A textconv that adds two lines on top would move every hunk down two lines.
    git(fresh, "config", "diff.pad.textconv", "sh -c 'printf \"#\\n#\\n\"; cat \"$0\"'")
    path = committed(fresh, "a.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    assert context(edit(path)).splitlines()[1:] == ["a.py:2: F821 Undefined name `missing_name`"]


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
def test_paths_nested_in_lists_and_objects() -> None:
    tool_input = {"entries": [{"path": "a.py", "edits": []}, {"path": "b.py"}, {"path": "a.py"}]}  # OMP edit
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": tool_input}) == [Path("/w/a.py"), Path("/w/b.py")]


@pytest.mark.pure
def test_paths_list_and_absolute_path() -> None:
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": {"paths": ["a.py", "b.py"]}}) == [
        Path("/w/a.py"), Path("/w/b.py")]
    opencode = {"path": "/abs/a.py", "oldString": "x", "newString": "y"}
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": opencode}) == [Path("/abs/a.py")]
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": {"filePath": "/abs/b.py"}}) == [Path("/abs/b.py")]


@pytest.mark.pure
def test_unrelated_strings_are_not_paths() -> None:
    tool_input = {"content": "path: x.py", "entries": [{"path": "a.py", "old_string": "file_path", "new_string": "c.py"}]}
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": tool_input}) == [Path("/w/a.py")]


@pytest.mark.pure
def test_patch_markers_in_content_are_not_paths() -> None:
    tool_input = {"file_path": "a.py", "content": "*** Update File: other.py\n",
                  "new_string": "*** Add File: third.py\n"}
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": tool_input}) == [Path("/w/a.py")]


@pytest.mark.pure
def test_nested_walk_is_bounded() -> None:
    def nest(inner: dict, levels: int) -> dict:
        for _ in range(levels):
            inner = {"next": [inner]}
        return inner
    # Counting tool_input as level 0, near.py's object is at level 4 (the limit) and far.py's at 6.
    tool_input = {"entries": [nest({"path": "near.py"}, 1), nest({"path": "far.py"}, 2)]}
    assert edit_check.edited_paths({"cwd": "/w", "tool_input": tool_input}) == [Path("/w/near.py")]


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
def test_slow_tool_yields_one_line(repo: Path, git_only_path: Path) -> None:
    # exec, so the timeout kills the process holding the pipes, not a shell parent.
    ruff = git_only_path / "ruff"
    ruff.write_text("#!/bin/sh\nexec /bin/sleep 10\n")
    ruff.chmod(0o755)
    path = committed(repo, "slow.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    payload = json.dumps({"tool_name": "edit", "cwd": str(path.parent),
                          "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}})
    assert context(hook(payload, tool_timeout=0.5)) == "edit-check: ruff timed out after 0.5 s"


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
    # The script's own 2 s probe and 5 s linter limits skip a file silently on a loaded host, so the
    # child runs it as __main__ with every subprocess limit raised.
    child = ("import runpy, subprocess, sys\n"
             "run = subprocess.run\n"
             "subprocess.run = lambda *a, **k: run(*a, **{**k, 'timeout': 120})\n"
             "sys.argv = sys.argv[1:]\n"
             "runpy.run_path(sys.argv[0], run_name='__main__')\n")
    proc = subprocess.run([sys.executable, "-c", child, str(SCRIPT)], input=json.dumps(payload),
                          capture_output=True, text=True, check=False, cwd="/", env=os.environ, timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert context(proc.stdout).splitlines()[1:] == ["entry.py:2: F821 Undefined name `missing_name`"]


TYPE_ERROR = 'x: int = 1\ny: int = "s"\n'
MYPY_LINE = 'assignment Incompatible types in assignment (expression has type "str", variable has type "int")'


@needs("mypy")
def test_mypy_error_on_changed_line_is_reported(configured: Path) -> None:
    path = committed(configured, "typed.py", "x: int = 1\n")
    path.write_text(TYPE_ERROR)
    assert context(edit(path)).splitlines()[1:] == [f"typed.py:2: {MYPY_LINE}"]


@needs("mypy")
def test_mypy_runs_only_with_repo_config(repo: Path, configured: Path) -> None:
    for root in (configured, repo):
        committed(root, "optin.py", "x: int = 1\n").write_text(TYPE_ERROR)
    assert context(edit(configured / "optin.py")).splitlines()[1:] == [f"optin.py:2: {MYPY_LINE}"]
    assert edit(repo / "optin.py") == ""


@needs("mypy")
def test_mypy_run_leaves_status_unchanged(configured: Path) -> None:
    path = committed(configured, "status.py", "x: int = 1\n")
    path.write_text(TYPE_ERROR)
    before = path.read_bytes(), git(configured, "status", "--porcelain")
    assert context(edit(path))
    assert (path.read_bytes(), git(configured, "status", "--porcelain")) == before


@needs("mypy")
def test_hook_mode_mypy_report_completes_inside_the_harness_budget(tmp_path: Path) -> None:
    # A fresh repo pays mypy's cold start; the shipped budgets must still report the finding
    # and the whole hook path must finish inside the 15 s the harness allows it.
    root = new_repo(tmp_path / "latency")
    (root / "pyproject.toml").write_text("[tool.mypy]\npretty = true\n")
    path = committed(root, "typed.py", "x: int = 1\n")
    path.write_text(TYPE_ERROR)
    payload = json.dumps({"tool_name": "edit", "cwd": str(path.parent),
                          "tool_input": {"file_path": str(path), "old_string": "a", "new_string": "b"}})
    out, elapsed = hook_real_budgets(payload)
    assert context(out).splitlines()[1:] == [f"typed.py:2: {MYPY_LINE}"]
    assert elapsed < 15.0, f"hook mode took {elapsed:.2f}s"


SC2034 = "SC2034 x appears unused. Verify use (or export if used externally)."


@needs("shellcheck")
def test_shell_warning_on_changed_line_is_reported(repo: Path) -> None:
    path = committed(repo, "unused.sh", "#!/bin/sh\necho hi\n")
    path.write_text("#!/bin/sh\necho hi\nx=1\n")
    assert context(edit(path)).splitlines()[1:] == [f"unused.sh:3: {SC2034}"]


@needs("shellcheck")
def test_a_variable_read_by_a_sourced_file_is_not_reported_and_that_files_own_finding_stays_its_own(repo: Path) -> None:
    # utils/lib/admin.sh sets DRY for the libraries it sources. Judged alone it was "unused", so the
    # commit hook's verdict turned on which other files were in the same call.
    committed(repo, "lib.sh", "#!/bin/sh\nleft_over=1\necho \"$flag\"\n")
    path = committed(repo, "main.sh", "#!/bin/sh\n. ./lib.sh\n")
    path.write_text("#!/bin/sh\nflag=1\n. ./lib.sh\n")
    assert edit(path) == ""


@needs("shellcheck")
def test_repo_shellcheckrc_is_respected(repo: Path, configured: Path) -> None:
    for root in (repo, configured):
        committed(root, "rc.sh", "#!/bin/sh\necho hi\n").write_text("#!/bin/sh\necho hi\nx=1\n")
    assert context(edit(repo / "rc.sh")).splitlines()[1:] == [f"rc.sh:3: {SC2034}"]
    assert edit(configured / "rc.sh") == ""


@needs("shellcheck")
@pytest.mark.parametrize(("rel", "shebang", "checked"), [
    ("bin/tool", "#!/usr/bin/env bash", True),
    ("bin/posix", "#!/bin/sh -e", True),
    ("lib.bash", "#!/bin/bash", True),
    ("bin/ztool", "#!/usr/bin/env zsh", False),
    ("rc.zsh", "#!/bin/zsh", False),
    ("plain.zsh", "", False),
], ids=["env-bash", "sh-with-flag", "bash-ext", "zsh-shebang", "zsh-ext", "zsh-no-shebang"])
def test_shell_detection_by_extension_and_shebang(repo: Path, rel: str, shebang: str, checked: bool) -> None:
    path = committed(repo, rel, f"{shebang}\necho hi\n")
    path.write_text(f"{shebang}\necho hi\nx=1\n")
    out = edit(path)
    assert (context(out).splitlines()[1:] if checked else out) == ([f"{rel}:3: {SC2034}"] if checked else "")


@needs("luac")
def test_lua_syntax_error_is_reported(repo: Path) -> None:
    path = committed(repo, "syntax.lua", "local x = 1\nreturn x\n")
    path.write_text("local x = 1\nlocal y = = 2\nreturn x\n")
    assert context(edit(path)).splitlines()[1:] == ["syntax.lua:2: luac unexpected symbol near '='"]


UNUSED_LUA = "local function f()\n  local unused = 1\n  return 1\nend\nreturn f\n"


@needs("selene")
def test_selene_runs_only_with_repo_config(repo: Path, configured: Path) -> None:
    for root in (configured, repo):
        committed(root, "unused.lua", "local function f()\n  return 1\nend\nreturn f\n").write_text(UNUSED_LUA)
    lines = context(edit(configured / "unused.lua")).splitlines()
    assert lines[1:] == ["unused.lua:2: unused_variable unused is assigned a value, but never used"]
    assert edit(repo / "unused.lua") == ""


TOOL_CODES = {"mypy": "assignment", "shellcheck": "SC2034", "luac": "luac", "selene": "unused_variable"}
TOOL_PATHS = {tool: shutil.which(tool) for tool in TOOL_CODES}  # read before git_only_path narrows PATH


@needs(*TOOL_CODES)
@pytest.mark.parametrize("missing", list(TOOL_CODES))
def test_missing_tools_are_silent(tmp_path: Path, git_only_path: Path, missing: str) -> None:
    """One edit across four files with one tool gone: only that tool's finding disappears."""
    for tool in TOOL_CODES.keys() - {missing}:
        (git_only_path / tool).symlink_to(str(TOOL_PATHS[tool]))
    plain, opted = new_repo(tmp_path / "plain"), new_repo(tmp_path / "opted")
    (opted / "pyproject.toml").write_text("[tool.mypy]\n")
    (opted / "selene.toml").write_text("")
    files = {opted / "typed.py": TYPE_ERROR, plain / "unused.sh": "#!/bin/sh\nx=1\n",
             plain / "syntax.lua": "local y = = 2\n", opted / "unused.lua": UNUSED_LUA}
    for path, text in files.items():
        path.write_text(text)
    patch = "".join(f"*** Update File: {path}\n" for path in files)
    text = context(hook(json.dumps({"tool_name": "apply_patch", "cwd": "/", "tool_input": {"patch": patch}})))
    assert {line.split(" ")[1] for line in text.splitlines()[1:]} == {
        code for tool, code in TOOL_CODES.items() if tool != missing}


RATCHET_CONFIG = """[tool.ruff.lint]
select = ["F"]

[tool.edit_check]
ruff-select = ["ANN201"]
exclude = ["**/test_*.py"]
"""
NEW_FUNCTION = "x = 1\n\n\ndef public():\n    return 1\n"
ANN201 = "ANN201 Missing return type annotation for public function `public`"


@pytest.fixture
def ratcheted(tmp_path: Path) -> Path:
    """A repo whose [tool.edit_check] adds ANN201 on changed lines; its own repo, as CLI tests stage files."""
    root = new_repo(tmp_path / "ratcheted")
    (root / "pyproject.toml").write_text(RATCHET_CONFIG)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def test_ratchet_rule_on_changed_line_is_reported_by_hook(ratcheted: Path) -> None:
    path = committed(ratcheted, "api.py", "x = 1\n")
    path.write_text(NEW_FUNCTION)
    assert context(edit(path)).splitlines()[1:] == [f"api.py:4: {ANN201}"]


def test_ratchet_ignores_untouched_code(ratcheted: Path) -> None:
    """The committed function is only counted; the new one proves the ratchet ran on this edit."""
    path = committed(ratcheted, "old_api.py", "def old():\n    return 1\n")
    path.write_text("def old():\n    return 1\n\n\ndef public():\n    return 1\n")
    assert context(edit(path)).splitlines()[1:] == [
        f"old_api.py:5: {ANN201}", "old_api.py: 1 other finding on lines you did not change"]


def test_ratchet_skips_excluded_files(ratcheted: Path) -> None:
    """One patch over three files: `**/test_*.py` excludes a nested and a root-level test file."""
    paths = [committed(ratcheted, rel, "x = 1\n") for rel in ("api.py", "pkg/test_api.py", "test_api.py")]
    for path in paths:
        path.write_text(NEW_FUNCTION)
    patch = "".join(f"*** Update File: {path}\n" for path in paths)
    text = context(hook(json.dumps({"tool_name": "apply_patch", "cwd": "/", "tool_input": {"patch": patch}})))
    assert text.splitlines()[1:] == [f"api.py:4: {ANN201}"]


def test_no_ratchet_without_config(repo: Path) -> None:
    # red-first: exempt the hook already runs no ratchet; this pins that an absent table keeps it so
    path = committed(repo, "cfg/no_ratchet.py", "x = 1\n")
    path.write_text(NEW_FUNCTION)
    assert edit(path) == ""


@pytest.fixture
def coupled(tmp_path: Path) -> Path:
    """A repo that turns the coupling check on: the root reads app, app reads lib, and four folders read nothing."""
    root = new_repo(tmp_path / "coupled")
    files = {"pyproject.toml": "[tool.edit_check]\ncoupling = true\n", "top.zsh": '. "$REPO/app/run.zsh"\n',
             "app/run.zsh": '. "$REPO/lib/common.zsh"\n', "lib/common.zsh": "echo shared\n",
             "lib/private.zsh": "echo private\n", "one/a.txt": "", "two/b.txt": "", "three/c.txt": "", "four/d.txt": ""}
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


COUPLING = "edit-check: this edit adds coupling between top-level folders, or between files inside one:"


def test_an_edit_that_closes_a_loop_between_folders_is_reported(coupled: Path) -> None:
    path = coupled / "lib/common.zsh"
    path.write_text('echo shared\n. "$REPO/app/run.zsh"\n')
    lines = context(edit(path)).splitlines()
    assert lines[0] == COUPLING
    assert [line.split(";")[0] for line in lines[1:]] == [
        "lib/common.zsh:2: loop lib now reads app, and app already reaches lib (app -> lib)"]


def test_a_loop_in_a_file_git_does_not_track_yet_is_reported(coupled: Path) -> None:
    path = coupled / "lib/new.json"
    path.write_text('{"caller": "app/run.zsh"}\n')
    assert [line.split(":")[0] for line in context(edit(path)).splitlines()[1:]] == ["lib/new.json"]


def test_a_fourth_folder_and_a_first_outside_read_are_warned(coupled: Path) -> None:
    path = coupled / "app/run.zsh"
    path.write_text('. "$REPO/lib/common.zsh"\n. "$REPO/lib/private.zsh"\n'
                    'cat "$REPO/one/a.txt" "$REPO/two/b.txt"\ncat "$REPO/three/c.txt"\n')
    assert context(edit(path)).splitlines() == [
        COUPLING,
        "app/run.zsh:2: interface first read of lib/private.zsh from outside lib, which joins lib's interface",
        "app/run.zsh:3: fan-out app now reads 4 folders with one, three, two; a tree has 2 or 3"]


def test_an_edit_that_adds_no_read_or_a_repo_without_the_setting_says_nothing(coupled: Path, repo: Path) -> None:
    path = coupled / "app/run.zsh"
    path.write_text('. "$REPO/lib/common.zsh"\necho started\n')
    assert edit(path) == ""
    for rel, text in {"lib/common.zsh": "echo shared\n", "app/run.zsh": '. "$REPO/lib/common.zsh"\n'}.items():
        committed(repo, rel, text)
    (repo / "lib/common.zsh").write_text('. "$REPO/app/run.zsh"\n')
    assert edit(repo / "lib/common.zsh") == ""


def cli(*args: str | Path) -> tuple[int, str]:
    """main(args) in this process: the exit code and stdout."""
    out = io.StringIO()
    with pytest.MonkeyPatch.context() as patch, contextlib.redirect_stdout(out):
        patch.setattr(edit_check, "PROBE_TIMEOUT", 60.0)
        patch.setattr(edit_check, "TOOL_TIMEOUT", 60.0)
        code = edit_check.main([str(arg) for arg in args])
    return code, out.getvalue()


def test_staged_mode_fails_on_staged_ratchet_finding(ratcheted: Path) -> None:
    path = committed(ratcheted, "staged.py", "x = 1\n")
    path.write_text(NEW_FUNCTION)
    git(ratcheted, "add", "staged.py")
    assert cli("--staged", path) == (1, f"staged.py:4: {ANN201}\n")


def test_staged_mode_fails_on_a_pyproject_that_does_not_parse(ratcheted: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = committed(ratcheted, "staged.py", "x = 1\n")
    path.write_text(NEW_FUNCTION)
    (ratcheted / "pyproject.toml").write_text("[tool.edit_check\n")
    git(ratcheted, "add", "staged.py", "pyproject.toml")
    assert cli("--staged", path) == (1, "")
    assert "pyproject.toml does not parse" in capsys.readouterr().err


def test_staged_mode_reads_the_index_diff(ratcheted: Path) -> None:
    """Line 2 is staged clean; the working tree puts the function on line 2, so linting the file would fail."""
    path = committed(ratcheted, "index.py", "x = 1\n")
    path.write_text("x = 1\ny = 2\n")
    git(ratcheted, "add", "index.py")
    path.write_text("x = 1\ndef public():\n    return 1\ny = 2\n")
    assert cli("--staged", path) == (0, "")


def test_staged_mode_runs_only_ratchet_rules(ratcheted: Path) -> None:
    path = committed(ratcheted, "base_rule.py", "x = 1\n")
    path.write_text("x = 1\nprint(missing_name)\n")
    git(ratcheted, "add", "base_rule.py")
    assert "F821" in context(edit(path))  # the repo's base rules flag it; --staged leaves it to the ruff hook
    assert cli("--staged", path) == (0, "")


OLD_FUNCTION = "def old():\n    return 1\n\n\nx = 1\n"


def test_staged_rename_keeps_old_lines_unchanged(ratcheted: Path) -> None:
    """git mv plus a one-line edit: only the edited line is new, so the moved old() passes the ratchet."""
    committed(ratcheted, "moved_from.py", OLD_FUNCTION)
    git(ratcheted, "mv", "moved_from.py", "moved_to.py")
    path = ratcheted / "moved_to.py"
    path.write_text(OLD_FUNCTION + "y = 2\n")
    git(ratcheted, "add", "moved_to.py")
    assert cli("--staged", path) == (0, "")


def test_hook_after_rename_lists_only_edited_lines(ratcheted: Path) -> None:
    committed(ratcheted, "hook_from.py", OLD_FUNCTION)
    git(ratcheted, "mv", "hook_from.py", "hook_to.py")
    path = ratcheted / "hook_to.py"
    path.write_text(OLD_FUNCTION + "\n\ndef public():\n    return 1\n")
    assert context(edit(path)).splitlines()[1:] == [
        f"hook_to.py:8: {ANN201}", "hook_to.py: 1 other finding on lines you did not change"]


def test_base_mode_diffs_the_working_tree_against_the_ref(ratcheted: Path) -> None:
    committed(ratcheted, "branch.py", "x = 1\n")
    path = committed(ratcheted, "branch.py", NEW_FUNCTION)
    assert cli(path) == (0, "")  # nothing changed against HEAD
    assert cli("--base", "HEAD~1", path) == (1, f"branch.py:4: {ANN201}\n")


def test_unexpected_error_still_exits_zero(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(root: Path, rel: Path) -> list:
        raise RuntimeError("bug in a checker\nsecond line")

    monkeypatch.setitem(edit_check.CHECKERS, ".py", (broken,))
    path = committed(repo, "broken.py", "x = 1\n")
    path.write_text("x = 2\n")
    assert context(edit(path)) == "edit-check: internal error (RuntimeError)"



WIDE_FUNCTION = ("def wide(first: int, second: int, third: int, fourth: int, fifth: int, sixth: int) -> int:\n"
                 "    return first\n")
ACT_HEADER = "from collections.abc import Callable\nfrom pathlib import Path\nfrom typing import Any\n\n\n"
ACT_BASE = ACT_HEADER + "def step(project: Path) -> None:\n    return None\n"
ACT_SIGNATURE = ("def step(project: Path, verb: Any, bead: Any, harness: Any = None, folder: Any = None,  # noqa: PLR0913\n"
                 "         changed: Callable[[Path], None] | None = None, request: Any = None) -> None:\n"
                 "    return None\n")


@pytest.fixture
def shipped_ratchet(tmp_path: Path) -> Path:
    """A repo carrying this repo's own pyproject, so the ratchet rules under test are the shipped ones."""
    root = new_repo(tmp_path / "shipped")
    shutil.copyfile(Path(__file__).resolve().parents[2] / "pyproject.toml", root / "pyproject.toml")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


def test_staged_six_arg_def_refused_for_too_many_arguments(shipped_ratchet: Path) -> None:
    path = committed(shipped_ratchet, "wide.py", "x = 1\n")
    path.write_text("x = 1\n\n\n" + WIDE_FUNCTION)
    git(shipped_ratchet, "add", "wide.py")
    code, output = cli("--staged", path)
    assert code == 1
    assert "wide.py:4: PLR0913" in output


def test_staged_wide_def_refused_despite_unstaged_config_weakening(
        shipped_ratchet: Path, capsys: pytest.CaptureFixture[str]) -> None:
    # The staged lint reads its rules from the index: dropping PLR0913 in the working
    # tree only (unstaged) cannot let the wide def through, and staging that same
    # weakening is honoured, because then the index really carries it.
    path = committed(shipped_ratchet, "wide.py", "x = 1\n")
    path.write_text("x = 1\n\n\n" + WIDE_FUNCTION)
    git(shipped_ratchet, "add", "wide.py")
    config = (shipped_ratchet / "pyproject.toml").read_text()
    (shipped_ratchet / "pyproject.toml").write_text(config.replace('"PLR0913", "UP"', '"UP"'))
    assert cli("--staged", path) == (1, "")
    assert "differs between the index and the working tree" in capsys.readouterr().err
    git(shipped_ratchet, "add", "pyproject.toml")
    assert cli("--staged", path) == (0, "")


def test_act_step_signature_passes_with_line_noqa(shipped_ratchet: Path) -> None:
    # red-first: exempt PLR0913 is absent at base, so this cannot fail there; it fails if the rule lands without the noqa
    path = committed(shipped_ratchet, "step_candidate.py", ACT_BASE)
    path.write_text(ACT_HEADER + ACT_SIGNATURE)
    git(shipped_ratchet, "add", "step_candidate.py")
    assert cli("--staged", path) == (0, "")


def test_second_wide_def_refused_in_noqa_file(shipped_ratchet: Path) -> None:
    # The noqa scopes to step's line only: a second wide def in the same file still refuses.
    path = committed(shipped_ratchet, "step_candidate.py", ACT_BASE)
    path.write_text(ACT_HEADER + ACT_SIGNATURE + "\n\n" + WIDE_FUNCTION)
    git(shipped_ratchet, "add", "step_candidate.py")
    code, output = cli("--staged", path)
    assert code == 1
    assert "step_candidate.py:11: PLR0913" in output
    assert "step_candidate.py:6:" not in output


def test_staged_missing_ruff_fails_closed_naming_ruff(
        shipped_ratchet: Path, git_only_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = committed(shipped_ratchet, "wide.py", "x = 1\n")
    path.write_text("x = 1\n\n\n" + WIDE_FUNCTION)
    git(shipped_ratchet, "add", "wide.py")
    assert cli("--staged", path) == (1, "")
    assert "ruff is missing" in capsys.readouterr().err
    # An excluded test file needs no ruff run, so a missing ruff stays silent there.
    helper = committed(shipped_ratchet, "wide_helper_test.py", "x = 1\n")
    helper.write_text("x = 1\n\n\n" + WIDE_FUNCTION)
    git(shipped_ratchet, "add", "wide_helper_test.py")
    assert cli("--staged", helper) == (0, "")


def test_staged_wide_test_helper_is_excluded(shipped_ratchet: Path) -> None:
    # red-first: exempt no PLR0913 at base either; this pins the exclude keeping wide test helpers legal once it lands
    path = committed(shipped_ratchet, "wide_helper_test.py", "x = 1\n")
    path.write_text("x = 1\n\n\n" + WIDE_FUNCTION)
    git(shipped_ratchet, "add", "wide_helper_test.py")
    assert cli("--staged", path) == (0, "")


@pytest.mark.slow
def test_staged_process_boundary_requires_a_reason_or_tier(repo: Path) -> None:
    path = committed(repo, "boundary_test.py", "import subprocess\nimport pytest\n")
    path.write_text(
        "import subprocess\nimport pytest\n"
        "def test_unmarked():\n    subprocess.run(['example'], check=True)\n"
        "@pytest.mark.slow\n"
        "def test_tiered():\n    subprocess.run(['example'], check=True)\n"
        "def test_explained():\n"
        "    # boundary reason: exercise the executable entry point\n"
        "    subprocess.run(['example'], check=True)\n"
    )
    git(repo, "add", "boundary_test.py")
    code, output = cli("--staged", path)
    assert code == 1
    assert len(output.splitlines()) == 1
    assert "boundary_test.py:4: TESTPROC" in output


def staged_change(root: Path, rel: str, before: str, after: str) -> Path:
    path = committed(root, rel, before)
    path.write_text(after)
    git(root, "add", rel)
    return path


def test_staged_subprocess_git_ls_files_without_pathspec_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_argv.py", "import subprocess\n",
                         "import subprocess\nsubprocess.run(['git', 'ls-files'], check=True)\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_argv.py:2: SCAN" in output
    assert "git ls-files" in output and "pathspec" in output


def test_staged_split_argv_git_ls_files_without_pathspec_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_split.py", "import subprocess\n",
                         "import subprocess\nsubprocess.run('git ls-files'.split(), check=True)\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_split.py:2: SCAN" in output
    assert "git ls-files" in output


def test_staged_os_walk_whole_tree_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_walk.py", "import os\n", "import os\nroots = list(os.walk('.'))\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_walk.py:2: SCAN" in output
    assert "os.walk" in output


def test_staged_path_rglob_whole_tree_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_rglob.py", "from pathlib import Path\n",
                         "from pathlib import Path\nfound = list(Path('.').rglob('*.py'))\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_rglob.py:2: SCAN" in output
    assert "rglob" in output


def test_staged_shell_bare_git_ls_files_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_lines.sh", "echo start\n", "echo start\ngit ls-files\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_lines.sh:2: SCAN" in output
    assert "git ls-files" in output


def test_staged_extensionless_shell_scan_refused(repo: Path) -> None:
    path = staged_change(repo, "bin/tool", "#!/bin/sh\necho start\n", "#!/bin/sh\necho start\ngit ls-files\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "bin/tool:3: SCAN" in output


def test_staged_walk_import_alias_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_alias.py", "x = 1\n", "from os import walk as w\nw('.')\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_alias.py:2: SCAN" in output


def test_staged_glob_keyword_pattern_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_glob.py", "x = 1\n", "import glob\nglob.glob(pathname='**/*.py')\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_glob.py:2: SCAN" in output


def test_staged_subprocess_alias_bare_git_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_sp.py", "import subprocess as sp\n",
                         "import subprocess as sp\nsp.run(['git', 'ls-files'], check=True)\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_sp.py:2: SCAN" in output
    assert "git ls-files" in output


def test_staged_from_import_run_bare_git_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_run.py", "from subprocess import run\n",
                         "from subprocess import run\nrun(['git', 'ls-files'], check=True)\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_run.py:2: SCAN" in output


def test_staged_os_popen_bare_git_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_popen.py", "import os\n", "import os\nos.popen('git ls-files')\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_popen.py:2: SCAN" in output


def test_staged_asyncio_exec_varargs_bare_git_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_exec.py", "import asyncio\n",
                         "import asyncio\nasyncio.create_subprocess_exec('git', 'ls-files')\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_exec.py:2: SCAN" in output


def test_staged_variable_receiver_glob_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_var_glob.py", "x = 1\n",
                         "from pathlib import Path\np = Path('.')\np.glob('**/*.py')\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_var_glob.py:3: SCAN" in output


def test_echo_git_argument_passes(repo: Path) -> None:
    # git as an echo argument is not the command: no scan, in list or shell-string form.
    path = staged_change(repo, "scan_echo.py", "import os\nimport subprocess\n",
                         "import os\nimport subprocess\n"
                         "subprocess.run(['echo', 'git', 'status'], check=True)\n"
                         "os.system('echo git status')\n")
    assert cli("--staged", path) == (0, "")


def test_env_and_quoted_git_still_refused(repo: Path) -> None:
    path = staged_change(repo, "scan_env.py", "import subprocess\n",
                         "import subprocess\nsubprocess.run(['env', 'git', 'ls-files'], check=True)\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_env.py:2: SCAN" in output
    shell = staged_change(repo, "scan_quoted.sh", "echo start\n", "echo start\n'git' ls-files\n")
    code, output = cli("--staged", shell)
    assert code == 1
    assert "scan_quoted.sh:2: SCAN" in output


def test_scan_ok_inside_string_does_not_exempt(repo: Path) -> None:
    after = "import subprocess\nsubprocess.run(['git', 'ls-files'], input='scan-ok: fake')\n"
    path = staged_change(repo, "scan_string.py", "import subprocess\n", after)
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_string.py:2: SCAN" in output


def test_five_arg_def_passes_the_ratchet(shipped_ratchet: Path) -> None:
    path = committed(shipped_ratchet, "five.py", "x = 1\n")
    path.write_text("x = 1\n\n\ndef five(first: int, second: int, third: int, fourth: int, fifth: int) -> int:\n"
                    "    return first\n")
    git(shipped_ratchet, "add", "five.py")
    assert cli("--staged", path) == (0, "")


def test_scan_ok_reason_exempts_the_line(repo: Path) -> None:
    # red-first: exempt no scan runs at base, so exempted lines pass there too; this fails if scan-ok stops exempting
    path = staged_change(
        repo, "scan_exempt.py", "import subprocess\n",
        "import subprocess\nfrom pathlib import Path\n"
        "subprocess.run(['git', 'ls-files'], check=True)  # scan-ok: list every tracked file on purpose\n"
        "found = list(Path('.').rglob('*.py'))  # scan-ok: deliberate whole-tree invariant\n")
    assert cli("--staged", path) == (0, "")
    shell = staged_change(repo, "scan_exempt.sh", "echo start\n",
                          "echo start\ngit ls-files  # scan-ok: print the whole index on purpose\n")
    assert cli("--staged", shell) == (0, "")


def test_idiom_inside_string_literal_only_passes(repo: Path) -> None:
    # red-first: exempt no scan runs at base either; this fails if detection ever flags string literals
    path = staged_change(repo, "scan_fixture_test.py", "x = 1\n",
                         "TEXT = \"subprocess.run(['git', 'ls-files'])\"\n"
                         "WALK = \"os.walk('.')\"\n"
                         "GLOB = \"Path('.').rglob('*.py')\"\n")
    assert cli("--staged", path) == (0, "")


def test_scan_call_inside_test_file_refused_despite_ratchet_exclude(shipped_ratchet: Path) -> None:
    path = staged_change(shipped_ratchet, "scan_call_test.py", "import subprocess\n",
                         "import subprocess\nsubprocess.run(['git', 'ls-files'], check=True)\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "scan_call_test.py:2: SCAN" in output


def test_git_ls_files_with_pathspec_passes(repo: Path) -> None:
    # red-first: exempt no scan runs at base either; this fails if a pathspec stops counting once refusal lands
    path = staged_change(repo, "scan_pathspec.py", "import subprocess\n",
                         "import subprocess\n"
                         "subprocess.run(['git', 'ls-files', 'lib/tools'], check=True)\n"
                         "subprocess.run(['git', 'status', '--', 'lib/tools'], check=True)\n")
    assert cli("--staged", path) == (0, "")


def test_bare_scan_on_unchanged_line_passes_staged(repo: Path) -> None:
    # red-first: exempt no scan runs at base either; this fails if staged mode ever flags unchanged lines
    path = committed(repo, "scan_committed.py",
                     "import subprocess\nsubprocess.run(['git', 'ls-files'], check=True)\n")
    path.write_text("import subprocess\nsubprocess.run(['git', 'ls-files'], check=True)\ny = 2\n")
    git(repo, "add", "scan_committed.py")
    assert cli("--staged", path) == (0, "")


def test_staged_repo_rooted_iterdir_in_test_file_refused(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_iter_test.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "tests/scan_iter_test.py:3: SCAN" in output and "iterdir" in output


def test_staged_repo_rooted_listdir_scandir_and_glob_in_test_files_refused(repo: Path) -> None:
    cases = [
        ("tests/scan_listdir_test.py", "import os\nREPO = object()\nfound = os.listdir(REPO / 'tests')\n",
         "listdir"),
        ("tests/scan_scandir_test.py", "from os import scandir\nfrom pathlib import Path\nROOT = Path('.')\nfound = list(scandir(ROOT / 'tests'))\n",
         "scandir"),
        ("tests/scan_glob1_test.py", "from pathlib import Path\nROOT = Path('.')\nfound = list(ROOT.glob('*.toml'))\n",
         "glob"),
        ("harness/tests/scan_iter_test.py", "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n",
         "iterdir"),
        ("skills/test_scan_glob.py", "from pathlib import Path\nROOT = Path('.')\nfound = list(ROOT.glob('*.py'))\n",
         "glob"),
    ]
    for rel, after, idiom in cases:
        path = staged_change(repo, rel, "x = 1\n", after)
        code, output = cli("--staged", path)
        assert code == 1 and " SCAN " in output and idiom in output, (rel, output)


def test_staged_file_chain_and_lowercase_alias_receivers_refused(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_file_iter_test.py", "x = 1\n",
                         "from pathlib import Path\nfound = list(Path(__file__).parent.iterdir())\n")
    code, output = cli("--staged", path)
    assert code == 1 and "tests/scan_file_iter_test.py:2: SCAN" in output
    path = staged_change(repo, "tests/scan_alias_iter_test.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nmine = REPO / 'tests'\nfound = list(mine.iterdir())\n")
    code, output = cli("--staged", path)
    assert code == 1 and "tests/scan_alias_iter_test.py:4: SCAN" in output


def test_staged_fixture_enumeration_in_test_file_passes(repo: Path) -> None:
    # tmp_path receivers are lowercase fixture names, not repo-rooted: identical idioms pass.
    path = staged_change(repo, "tests/scan_tmp_test.py", "x = 1\n",
                         "def test_listing(tmp_path):\n"
                         "    assert list(tmp_path.iterdir()) == []\n"
                         "    assert list(tmp_path.glob('*.txt')) == []\n")
    assert cli("--staged", path) == (0, "")


def test_staged_module_glob_with_rooted_pattern_in_test_file_refused(repo: Path) -> None:
    cases = [
        ("tests/scan_modglob_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = glob.glob(ROOT + '/*.toml')\n",
         "glob"),
        ("tests/scan_strglob_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = glob.glob(str(ROOT / '*.toml'))\n",
         "glob"),
        ("tests/scan_kwlistdir_test.py", "import os\nfrom pathlib import Path\nREPO = Path('.')\nfound = os.listdir(path=REPO / 'tests')\n",
         "listdir"),
        ("tests/scan_rootdir_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = glob.glob('*.toml', root_dir=ROOT)\n",
         "glob"),
        ("tests/scan_irootdir_test.py", "import glob\nfrom pathlib import Path\nROOT = Path('.')\nfound = list(glob.iglob('*.toml', root_dir=ROOT))\n",
         "glob"),
    ]
    for rel, after, idiom in cases:
        path = staged_change(repo, rel, "x = 1\n", after)
        code, output = cli("--staged", path)
        assert code == 1 and " SCAN " in output and idiom in output, (rel, output)


def test_staged_module_glob_with_tmp_path_pattern_passes(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_tmpglob_test.py", "x = 1\n",
                         "import glob\ndef test_listing(tmp_path):\n"
                         "    assert glob.glob(str(tmp_path / '*.toml')) == []\n")
    assert cli("--staged", path) == (0, "")
    path = staged_change(repo, "tests/scan_tmprootdir_test.py", "x = 1\n",
                         "import glob\ndef test_listing(tmp_path):\n"
                         "    assert glob.glob('*.toml', root_dir=tmp_path) == []\n")
    assert cli("--staged", path) == (0, "")


def test_staged_repo_rooted_iterdir_with_scan_ok_passes(repo: Path) -> None:
    path = staged_change(repo, "tests/scan_iter_ok_test.py", "from pathlib import Path\nREPO = Path('.')\n",
                         "from pathlib import Path\nREPO = Path('.')\n"
                         "found = list(REPO.iterdir())  # scan-ok: enumerate the checkout on purpose\n")
    assert cli("--staged", path) == (0, "")


def test_staged_repo_rooted_iterdir_outside_test_files_passes(repo: Path) -> None:
    # The enumeration rule is scoped to test files; the same idiom elsewhere is untouched by it.
    path = staged_change(repo, "scan_plain_iter.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    assert cli("--staged", path) == (0, "")
    path = staged_change(repo, "skills/helper_iter.py", "x = 1\n",
                         "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    assert cli("--staged", path) == (0, "")


def test_repo_rooted_iterdir_on_unchanged_line_passes_staged(repo: Path) -> None:
    # red-first: exempt no scan runs at base either; this fails if staged mode ever flags unchanged lines
    path = committed(repo, "tests/scan_kept_iter_test.py",
                     "from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\n")
    path.write_text("from pathlib import Path\nREPO = Path('.')\nfound = list(REPO.iterdir())\ny = 2\n")
    git(repo, "add", "tests/scan_kept_iter_test.py")
    assert cli("--staged", path) == (0, "")


def moved_repo(tmp_path: Path, refs: dict[str, str]) -> Path:
    """A repo whose oldlib/tool.sh moves to lib/tool.sh; refs are committed before the move."""
    root = new_repo(tmp_path / "moved")
    committed(root, "oldlib/tool.sh", "#!/bin/sh\necho tool\n")
    for rel, text in refs.items():
        committed(root, rel, text)
    (root / "lib").mkdir()
    git(root, "mv", "oldlib/tool.sh", "lib/tool.sh")
    return root


def test_staged_rename_flags_a_stale_glob_over_the_moved_dir(tmp_path: Path) -> None:
    path = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\nfor s in "$REPO"/oldlib/*.sh; do echo "$s"; done\n'}) / "run.sh"
    code, output = cli("--staged", "--moved-only", path)
    assert code == 1
    assert "run.sh:2: STALE-PATH" in output and "oldlib/tool.sh" in output and "lib/tool.sh" in output

    path.write_text('#!/bin/sh\nfor s in "$REPO"/lib/*.sh; do echo "$s"; done\n')
    git(path.parent, "add", "run.sh")
    assert cli("--staged", "--moved-only", path) == (0, "")


def test_staged_rename_flags_stale_loop_var_and_split_join(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {
        "loop.sh": '#!/bin/sh\nfor name in "$REPO"/oldlib/$tool; do echo "$name"; done\n',
        "join.py": 'from pathlib import Path\nTOOL = Path("oldlib") / "tool.sh"\n',
    })
    code, output = cli("--staged", "--moved-only", root / "loop.sh")
    assert code == 1
    assert "loop.sh:2: STALE-PATH" in output
    assert "join.py:2: STALE-PATH" in output


def test_staged_rename_flags_os_path_join_spellings(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {
        "join.py": "import os\nTOOL = os.path.join('oldlib', 'tool.sh')\n",
        "nested.py": "import os\nTOOL = os.path.join(os.path.join('oldlib', 'sub'), 'tool.sh')\n",
    })
    code, output = cli("--staged", "--moved-only", root / "join.py")
    assert code == 1
    assert "join.py:2: STALE-PATH" in output and "nested.py:2: STALE-PATH" in output


def test_staged_rename_flags_a_symlink_to_the_old_path(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {})
    link = root / "link.sh"
    link.symlink_to("oldlib/tool.sh")
    git(root, "add", "link.sh")
    code, output = cli("--staged", "--moved-only", link)
    assert code == 1
    assert "link.sh:1: STALE-PATH" in output and "oldlib/tool.sh" in output

    link.unlink()
    link.symlink_to("lib/tool.sh")
    git(root, "add", "link.sh")
    assert cli("--staged", "--moved-only", link) == (0, "")


def test_a_clean_rename_with_updated_refs_passes(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\n. "$REPO/lib/tool.sh"\n'})
    # The moved file may still name its old home; only other files' references are stale.
    (root / "lib/tool.sh").write_text("#!/bin/sh\n# moved from oldlib/tool.sh\necho tool\n")
    git(root, "add", "-A")
    assert cli("--staged", "--moved-only", root / "run.sh") == (0, "")
    assert cli("--base", "HEAD", "--moved-only", root / "run.sh") == (0, "")


def test_a_dated_record_naming_the_old_path_passes(tmp_path: Path) -> None:
    root = moved_repo(tmp_path, {"docs/decisions/record.md": "# Record\n\nKept `oldlib/tool.sh` as it was then.\n"})
    assert cli("--staged", "--moved-only", root / "docs/decisions/record.md") == (0, "")


def test_moved_sweep_with_a_bad_base_fails_closed(tmp_path: Path,
                                                  capsys: pytest.CaptureFixture[str]) -> None:
    path = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\n. "$REPO/oldlib/tool.sh"\n'}) / "run.sh"
    code, output = cli("--base", "no-such-ref-xyz", "--moved-only", path)
    err = capsys.readouterr().err
    assert code == 1 and output == ""
    assert "no-such-ref-xyz" in err and "git diff" in err


def test_moved_sweep_with_a_failed_ls_files_fails_closed(tmp_path: Path,
                                                         capsys: pytest.CaptureFixture[str],
                                                         monkeypatch: pytest.MonkeyPatch) -> None:
    path = moved_repo(tmp_path, {"run.sh": '#!/bin/sh\n. "$REPO/oldlib/tool.sh"\n'}) / "run.sh"
    real_git = edit_check._git

    def broken_ls_files(cwd, *args):
        if args[:1] == ("ls-files",):
            return subprocess.CompletedProcess(args=list(args), returncode=1, stdout="",
                                               stderr="fatal: ls-files boom\n")
        return real_git(cwd, *args)

    monkeypatch.setattr(edit_check, "_git", broken_ls_files)
    code, output = cli("--staged", "--moved-only", path)
    err = capsys.readouterr().err
    assert code == 1 and output == ""
    assert "git ls-files" in err and "ls-files boom" in err
