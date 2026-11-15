"""tests/scope.py: which test groups a set of changed paths runs, and which paths changed.

A small hand-written map stands in for tests/suites.toml; suites_map_test.py checks the real one.
The REAL tests pin what the container suites select, since each selection costs a container pass.
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scope  # noqa: E402

GROUPS = {
    "repo": scope.Group("repo", tests=("tests/repo",), always=True, covers=(".gitattributes",)),
    "bootstrap": scope.Group("bootstrap", tests=("tests/bootstrap",), covers=("bootstrap.sh", "utils/lib/packs.sh"),
                             files={"tests/bootstrap/a_test.py": ("lib/x.sh",), "tests/bootstrap/b_test.py": ("lib/y.sh",)}),
    "wsl": scope.Group("wsl", suite="wsl", covers=("wsl/*", "utils/lib/packs.sh")),
    "skills": scope.Group("skills", suite="skills", covers=("skills/*",)),
}
UNTESTED = ("docs/*",)
EVERYTHING = ("tests/run.sh",)
E2E_ONLY = ("nvim/init.lua",)


def selected(*changed: str) -> scope.Selection:
    return scope.select(changed, GROUPS, UNTESTED, EVERYTHING, E2E_ONLY)


def test_a_covered_path_runs_its_group_and_the_always_groups():
    assert selected("skills/tdd/SKILL.md").groups == ("repo", "skills")


def test_a_path_two_groups_cover_runs_both():
    assert selected("utils/lib/packs.sh").groups == ("bootstrap", "repo", "wsl")


def test_an_uncovered_path_runs_everything_and_is_named():
    result = selected("skills/x.md", "newdir/tool.py")
    assert result.groups == ("bootstrap", "repo", "skills", "wsl")
    assert result.unmatched == ("newdir/tool.py",)


def test_a_runner_path_runs_everything_without_reporting_a_gap():
    result = selected("tests/run.sh")
    assert result.groups == ("bootstrap", "repo", "skills", "wsl")
    assert result.unmatched == ()


def test_a_path_only_an_always_group_covers_runs_only_the_always_groups():
    result = selected(".gitattributes")
    assert (result.groups, result.unmatched) == (("repo",), ())


def test_an_untested_path_runs_only_the_always_groups():
    assert selected("docs/windows.md").groups == ("repo",)


def test_no_change_runs_nothing():
    assert selected().groups == ()


def plan(*changed: str) -> scope.Plan:
    return scope.plan(selected(*changed), GROUPS)


def test_the_plan_merges_pytest_paths_and_suites():
    assert plan("utils/lib/packs.sh") == scope.Plan(suites=("bootstrap", "wsl"), pytest=("tests/bootstrap", "tests/repo"))
    assert plan("skills/a.md") == scope.Plan(suites=("bootstrap", "skills"), pytest=("tests/repo",), skills=("all",))
    assert plan() == scope.Plan(suites=(), pytest=())


def test_a_path_only_file_entries_read_runs_just_those_test_files():
    assert plan("lib/x.sh").pytest == ("tests/bootstrap/a_test.py", "tests/repo")
    assert plan("lib/x.sh", "lib/y.sh").pytest == ("tests/bootstrap/a_test.py", "tests/bootstrap/b_test.py", "tests/repo")


def test_a_group_cover_runs_the_whole_group_beside_a_file_hit():
    assert plan("lib/x.sh", "bootstrap.sh").pytest == ("tests/bootstrap", "tests/repo")


def test_editing_a_listed_test_file_runs_only_that_file():
    assert plan("tests/bootstrap/b_test.py").pytest == ("tests/bootstrap/b_test.py", "tests/repo")


def test_an_e2e_only_path_runs_only_the_always_groups_and_names_the_e2e_run():
    result = selected("nvim/init.lua")
    assert (result.groups, result.unmatched) == (("repo",), ())
    assert result.reasons == (("nvim/init.lua", ("e2e only; tests/run.sh --changed --e2e runs it",)),)


def test_with_e2e_an_e2e_only_path_runs_every_test_file_that_reads_bootstrap_sh():
    # bootstrap covers bootstrap.sh, so it runs whole; a file of another group whose entry names it runs too.
    skills = scope.Group("skills", suite="skills", covers=("skills/*",),
                         files={"skills/a/test_a.py": ("bootstrap.sh",), "skills/b/test_b.py": ()})
    groups = {**GROUPS, "skills": skills}
    result = scope.select(["nvim/init.lua"], groups, UNTESTED, EVERYTHING, E2E_ONLY, e2e=True)
    assert result.reasons == (("nvim/init.lua", ("bootstrap", "skills (skills/a/test_a.py)")),)
    assert scope.plan(result, groups) == scope.Plan(suites=("bootstrap", "skills"),
                                                    pytest=("tests/bootstrap", "tests/repo"), skills=("skills/a/test_a.py",))


def test_the_e2e_flag_reaches_the_selection(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert scope.main(["--e2e", "--map", str(write_map(tmp_path)), "--paths", "nvim/init.lua"]) == 0
    out, err = capsys.readouterr()
    assert out.splitlines() == ["suites: bootstrap", "pytest: tests/bootstrap tests/repo", "skills: "]
    assert "nvim/init.lua: bootstrap\n" in err


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgsign=false", *args],
                          capture_output=True, text=True, timeout=30, check=True).stdout


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo whose `base` branch has a.txt, b.txt, gone.txt, and a branch that forked from it."""
    git(tmp_path, "init", "-q", "-b", "base")
    for name in ("a.txt", "b.txt", "gone.txt"):
        (tmp_path / name).write_text("1\n")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "-qm", "base")
    git(tmp_path, "switch", "-qc", "work")
    return tmp_path


def test_changed_paths_are_everything_since_the_merge_base_including_the_working_tree(repo: Path):
    (repo / "a.txt").write_text("committed\n")
    git(repo, "commit", "-qam", "work")
    git(repo, "switch", "-q", "base")
    (repo / "later.txt").write_text("on base after the fork\n")
    git(repo, "add", "later.txt")
    git(repo, "commit", "-qm", "base moves on")
    git(repo, "switch", "-q", "work")
    (repo / "b.txt").write_text("staged\n")
    git(repo, "add", "b.txt")
    (repo / "gone.txt").unlink()
    (repo / "new.txt").write_text("untracked\n")
    assert scope.changed_paths(repo, "base") == ("a.txt", "b.txt", "gone.txt", "new.txt")


def write_map(tmp_path: Path) -> Path:
    suites = tmp_path / "suites.toml"
    suites.write_text('everything = ["tests/run.sh"]\nuntested = ["docs/*"]\ne2e_only = ["nvim/init.lua"]\n\n'
                      '[repo]\ntests = ["tests/repo"]\nalways = true\n\n'
                      '[bootstrap]\ntests = ["tests/bootstrap"]\ncovers = ["bootstrap.sh"]\n\n'
                      '[bootstrap.files]\n"tests/bootstrap/a_test.py" = ["lib/x.sh"]\n\n'
                      '[wsl]\nsuite = "wsl"\ncovers = ["wsl/*"]\n\n'
                      '[skills]\nsuite = "skills"\ncovers = ["skills/conftest.py"]\n\n'
                      '[skills.files]\n"skills/a/test_a.py" = ["skills/a/*"]\n"skills/b/test_b.py" = ["skills/b/*"]\n')
    return suites


def cli(tmp_path: Path, *paths: str) -> subprocess.CompletedProcess[str]:
    suites = write_map(tmp_path)
    return subprocess.run([sys.executable, str(Path(scope.__file__)), "--map", str(suites), "--paths", *paths],
                          capture_output=True, text=True, timeout=30, check=True)


def test_cli_prints_the_plan_and_names_uncovered_paths(tmp_path: Path):
    out = cli(tmp_path, "wsl/x.sh")
    assert out.stdout.splitlines() == ["suites: bootstrap wsl", "pytest: tests/repo", "skills: "]
    assert "wsl/x.sh: wsl" in out.stderr
    out = cli(tmp_path, "skills/a/SKILL.md", "lib/x.sh")
    assert out.stdout.splitlines()[:3] == ["suites: bootstrap skills", "pytest: tests/bootstrap/a_test.py tests/repo",
                                           "skills: skills/a/test_a.py"]
    assert "lib/x.sh: bootstrap (tests/bootstrap/a_test.py)" in out.stderr
    assert cli(tmp_path, "skills/a/x.md", "skills/conftest.py").stdout.splitlines()[2] == "skills: all"
    assert "new/y: no group covers it; running everything" in cli(tmp_path, "new/y").stderr


REAL = scope.load(Path(scope.__file__).with_name("suites.toml"))


def real_groups(path: str) -> tuple[str, ...]:
    return scope.select([path], REAL.groups, REAL.untested, REAL.everything, REAL.e2e_only).groups


def test_windows_inputs_select_the_windows_suite():
    # windows/tests/test_obsidian.py and the windows/lib/*.ps1 that test_apps and test_host run read these.
    for path in ("obsidian/community-plugins.json", "vscode/settings.json", "windows/lib/apps.ps1", "bootstrap.ps1",
                 "git/gitconfig"):
        assert "windows" in real_groups(path), path


def test_a_path_the_windows_suite_reads_only_on_windows_does_not_select_it():
    # Where tests/run.sh runs that suite (Linux, or the container) test_host builds its own bin/guard, and the
    # tests that reach utils/lib, harness/managed.json, wezterm/ and wsl/ skip: a read trace of the container run
    # found none of these (docs/decisions/testing.md), and tests/container/windows_reads_test.py repeats it.
    for path in ("bin/guard/protect-branches.sh", "utils/lib/common.sh", "utils/lib/vaults.sh", "utils/lib/packs.sh",
                 "harness/managed.json", "wezterm/lib/look.lua", "wsl/herdr_commands.py"):
        assert "windows" not in real_groups(path), path


def test_a_dt_change_selects_wsl_not_windows():
    # Off Windows only the wsl suite runs dt_platform_test.py, so what it alone reads skips the windows container.
    for path in ("utils/tools/dt.py", "utils/lib/check.sh", "harness/apply.py", "config/global-agent-rules.md"):
        groups = real_groups(path)
        assert "wsl" in groups and "windows" not in groups, (path, groups)


def test_ubuntu_check_inputs_select_the_wsl_suite():
    # The checks wsl/tests/run.sh runs after its pytest pass, and what they read.
    for path in ("wezterm/tmux/tmux.conf", "tests/terminal/tmux_conf_test.py", "wezterm/tests/tmux_wsl_test.py",
                 "tests/git/tidy_git_test.py", "tests/bootstrap/commit_msg_guard_test.py",
                 "tests/bootstrap/link_helpers_test.py", "tests/bootstrap/notes_store_test.py",
                 "tests/dt/dt_platform_test.py",
                 # link_helpers_test.py links every BASE_LINKS source in utils/lib/links.sh and expects it to exist.
                 "zsh/zshrc", "fresh/themes/x.json", "wezterm/wezterm.lua"):
        assert "wsl" in real_groups(path), path


def test_a_base_links_source_runs_the_link_tests_natively():
    # link_helpers_test.py links every BASE_LINKS source in utils/lib/links.sh, and fix_links_test.py's full bootstrap.sh
    # runs (e2e) do too; a container pass must not be the only place a renamed source fails.
    for path in ("fresh/config.json", "fresh/themes/catppuccin-mocha.json", "wezterm/lib/util.lua",
                 "git/template/hooks/commit-msg", "zsh/starship.toml"):
        selection = scope.select([path], REAL.groups, REAL.untested, REAL.everything, REAL.e2e_only)
        files = set(scope.plan(selection, REAL.groups).pytest)
        assert {"tests/bootstrap/fix_links_test.py", "tests/bootstrap/link_helpers_test.py"} <= files, (path, files)


def test_only_the_helper_selects_the_container_suites():
    for path in ("tests/container/run.sh", "skills/shared/scripts/gate_lock.py", "tests/container/Dockerfile"):
        assert {"wsl", "windows", "wezterm"} <= set(real_groups(path)), path
    # Its own test runs against a fake docker; editing it must not cost three container passes.
    groups = real_groups("tests/container/container_run_test.py")
    assert "container" in groups and {"wsl", "windows", "wezterm"} & set(groups) == set(), groups


def test_a_skill_doc_does_not_select_the_wsl_suite():
    assert "wsl" not in real_groups("skills/pr-review/SKILL.md")


def test_an_uncovered_path_still_runs_every_group_whole(tmp_path: Path):
    out = cli(tmp_path, "lib/x.sh", "skills/a/x.md", "new/y")
    assert out.stdout.splitlines()[:3] == ["suites: bootstrap skills wsl", "pytest: tests/bootstrap tests/repo",
                                           "skills: all"]
    assert "new/y: no group covers it; running everything" in out.stderr

