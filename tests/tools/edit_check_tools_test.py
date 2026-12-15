"""edit_check.py hook mode: lint findings on the lines an agent just changed."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

from edit_check_support import (
    ACT_BASE,
    ACT_HEADER,
    ACT_SIGNATURE,
    ANN201,
    COUPLING,
    NEW_FUNCTION,
    OLD_FUNCTION,
    WIDE_FUNCTION,
    Path,
    cli,
    committed,
    context,
    coupled,
    edit,
    edit_check,
    git,
    git_only_path,
    pytest,
    ratcheted,
    repo,
    shipped_ratchet,
    staged_change,
)


def test_no_ratchet_without_config(repo: Path) -> None:
    # red-first: exempt the hook already runs no ratchet; this pins that an absent table keeps it so
    path = committed(repo, "cfg/no_ratchet.py", "x = 1\n")
    path.write_text(NEW_FUNCTION)
    assert edit(path) == ""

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

def test_repo_rooted_enumeration_in_lib_tests_refused(repo: Path) -> None:
    # The moved lib suites are enumerating test files too, so the repo-rooted idiom scan applies there.
    path = staged_change(repo, "lib/tests/scan_rooted_test.py", "x = 1\n",
                         "from pathlib import Path\nROOT = Path(__file__).resolve().parents[2]\n"
                         "for entry in ROOT.iterdir():\n    pass\n")
    code, output = cli("--staged", path)
    assert code == 1
    assert "lib/tests/scan_rooted_test.py:3: SCAN" in output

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
