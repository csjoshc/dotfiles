"""tests/scope.py: which test groups a set of changed paths runs, and which paths changed.

A small hand-written map stands in for tests/suites.toml; suites_map_test.py checks the real one.
"""

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scope  # noqa: E402

GROUPS = {
    "repo": scope.Group("repo", tests=("tests/repo",), always=True, covers=(".gitattributes",)),
    "bootstrap": scope.Group("bootstrap", tests=("tests/bootstrap",), shell=True, covers=("bootstrap.sh", "lib/*")),
    "wsl": scope.Group("wsl", suite="wsl", covers=("wsl/*", "lib/packs.sh")),
    "skills": scope.Group("skills", suite="skills", covers=("skills/*",)),
}
UNTESTED = ("docs/*",)
EVERYTHING = ("tests/run.sh",)
# A user templateDir would install this repo's hooks into the fixture repo, and its ref guard blocks commits.
GIT_ENV = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


def selected(*changed: str) -> scope.Selection:
    return scope.select(changed, GROUPS, UNTESTED, EVERYTHING)


def test_a_covered_path_runs_its_group_and_the_always_groups():
    assert selected("skills/tdd/SKILL.md").groups == ("repo", "skills")


def test_a_path_two_groups_cover_runs_both():
    assert selected("lib/packs.sh").groups == ("bootstrap", "repo", "wsl")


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


def plan(*changed: str, unmarked: tuple[str, ...] = ("a_test.sh",), e2e: tuple[str, ...] = ()) -> scope.Plan:
    return scope.plan(selected(*changed), GROUPS, unmarked, e2e)


def test_the_plan_merges_pytest_paths_suites_and_the_shell_flag():
    assert plan("lib/packs.sh") == scope.Plan(suites=("bootstrap", "wsl"), pytest=("tests/bootstrap", "tests/repo"),
                                              shell=("a_test.sh",), shell_e2e=())
    assert plan("skills/a.md") == scope.Plan(suites=("bootstrap", "skills"), pytest=("tests/repo",), shell=(),
                                             shell_e2e=())
    assert plan() == scope.Plan(suites=(), pytest=(), shell=(), shell_e2e=())


def test_the_plan_runs_unmarked_shell_suites_and_names_the_e2e_ones():
    result = plan("lib/a.sh", unmarked=("fast_test.sh",), e2e=("slow_test.sh",))
    assert (result.shell, result.shell_e2e) == (("fast_test.sh",), ("slow_test.sh",))
    # A change no shell group covers neither runs a shell suite nor reports one as left out.
    assert plan("skills/a.md", unmarked=("fast_test.sh",), e2e=("slow_test.sh",)).shell_e2e == ()


def git(repo: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                           "-c", "commit.gpgsign=false", *args],
                          capture_output=True, text=True, timeout=30, check=True, env=GIT_ENV).stdout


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


def test_cli_prints_the_plan_and_names_uncovered_paths(tmp_path: Path):
    suites = tmp_path / "suites.toml"
    suites.write_text('everything = ["tests/run.sh"]\nuntested = ["docs/*"]\n\n[repo]\ntests = ["tests/repo"]\nalways = true\n\n'
                      '[wsl]\nsuite = "wsl"\ncovers = ["wsl/*"]\n')
    out = subprocess.run([sys.executable, str(Path(scope.__file__)), "--map", str(suites), "--paths", "wsl/x.sh"],
                         capture_output=True, text=True, timeout=30, check=True)
    assert out.stdout.splitlines() == ["suites: bootstrap wsl", "pytest: tests/repo", "shell: ", "shell e2e: "]
    assert "wsl/x.sh: wsl" in out.stderr
    out = subprocess.run([sys.executable, str(Path(scope.__file__)), "--map", str(suites), "--paths", "new/y"],
                         capture_output=True, text=True, timeout=30, check=True)
    assert "new/y: no group covers it; running everything" in out.stderr
