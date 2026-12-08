"""edit_check.py hook mode: lint findings on the lines an agent just changed."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import os

from edit_check_support import (
    ANN201,
    MYPY_LINE,
    NEW_FUNCTION,
    PATCH,
    SC2034,
    SCRIPT,
    TOOL_CODES,
    TOOL_PATHS,
    TYPE_ERROR,
    UNUSED_LUA,
    Path,
    committed,
    configured,
    context,
    edit,
    edit_check,
    git,
    git_only_path,
    hook,
    hook_real_budgets,
    json,
    needs,
    new_repo,
    pytest,
    ratcheted,
    repo,
    subprocess,
    sys,
)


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

@pytest.mark.slow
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

@needs("selene")
def test_selene_runs_only_with_repo_config(repo: Path, configured: Path) -> None:
    for root in (configured, repo):
        committed(root, "unused.lua", "local function f()\n  return 1\nend\nreturn f\n").write_text(UNUSED_LUA)
    lines = context(edit(configured / "unused.lua")).splitlines()
    assert lines[1:] == ["unused.lua:2: unused_variable unused is assigned a value, but never used"]
    assert edit(repo / "unused.lua") == ""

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
