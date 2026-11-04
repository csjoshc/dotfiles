"""tests/suites.toml accounts for the repo, so `run.sh --changed` cannot skip a test by forgetting a path.

Every tracked file is covered by a group, runs everything, or is listed as untested or e2e only; every
pytest file runs in exactly one group; every test file of a file-level group is listed; every shell suite
has one tier; every entry still names something; and every list stays one entry per line.
"""

import fnmatch
import re
import subprocess
import sys
import tomllib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import scope  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
SUITES = REPO / "tests/suites.toml"
RUN = (REPO / "tests/run.sh").read_text()
MAP = scope.load(SUITES)
TRACKED = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, timeout=30,
                         check=True).stdout.splitlines()
PYTEST = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]
COLLECTED = [p for p in TRACKED
             if any(p.startswith(root + "/") for root in PYTEST["testpaths"])
             and any(fnmatch.fnmatchcase(Path(p).name, pat) for pat in PYTEST["python_files"])]
SKILLS_TESTS = {p for p in TRACKED if p.startswith("skills/") and fnmatch.fnmatchcase(Path(p).name, "test_*.py")}


def patterns() -> list[str]:
    """Every pattern the map holds: covers, files entries and keys, and the top-level lists."""
    files = [p for g in MAP.groups.values() for key, reads in g.files.items() for p in (key, *reads)]
    return [p for g in MAP.groups.values() for p in g.covers] + files + [*MAP.everything, *MAP.untested, *MAP.e2e_only]


def selected(*paths: str) -> scope.Selection:
    return scope.select(paths, MAP.groups, MAP.untested, MAP.everything, MAP.e2e_only)


def planned(*paths: str) -> scope.Plan:
    return scope.plan(selected(*paths), MAP.groups, MAP.shell_unmarked, MAP.shell_e2e)


def test_every_tracked_file_is_covered_runs_everything_or_is_untested():
    assert [p for p in TRACKED if not scope.covered(p, patterns())] == []


def test_every_pytest_file_runs_in_exactly_one_group():
    # run_bootstrap's pytest run ignores a file another suite runs by name.
    by_name = set(re.findall(r"--ignore=(tests/[\w/]+\.py)", RUN))
    owners = {p: [g.name for g in MAP.groups.values() if any(p.startswith(t.rstrip("/") + "/") for t in g.tests)]
              for p in COLLECTED if p not in by_name}
    assert {p: names for p, names in owners.items() if len(names) != 1} == {}


def test_every_test_file_of_a_file_level_group_is_listed():
    bootstrap = {p for p in COLLECTED if p.startswith("tests/bootstrap/")}
    assert sorted(set(MAP.groups["bootstrap"].files) ^ bootstrap) == []
    assert sorted(set(MAP.groups["skills"].files) ^ SKILLS_TESTS) == []


def test_editing_a_test_path_runs_it():
    def runs(path: str, group: str) -> bool:
        selection = selected(path)
        return group in selection.groups and path in selection.files.get(group, (path,))
    in_test_dir = [(p, g.name) for g in MAP.groups.values() for t in g.tests for p in TRACKED if p.startswith(t + "/")]
    keys = [(p, g.name) for g in MAP.groups.values() for p in g.files]
    assert [hit for hit in in_test_dir + keys if not runs(*hit)] == []


def test_e2e_only_entries_are_literal_tracked_paths_no_cover_matches():
    assert MAP.e2e_only
    others = [p for p in patterns() if p not in MAP.e2e_only]
    assert [p for p in MAP.e2e_only if re.search(r"[*?\[]", p) or p not in TRACKED or scope.covered(p, others)] == []


def test_every_entry_names_something_that_exists():
    suites = set(re.search(r"^suites=\(([^)]*)\)", RUN, re.MULTILINE).group(1).split())  # type: ignore[union-attr]
    assert {g.suite for g in MAP.groups.values() if g.suite} <= suites
    assert [t for g in MAP.groups.values() for t in g.tests if not (REPO / t).is_dir()] == []
    assert [p for p in patterns() if not any(fnmatch.fnmatchcase(f, p) for f in TRACKED)] == [], "a stale entry"


def sorted_one_per_line(body: str) -> bool:
    entries = re.findall(r'"([^"]+)"', body)
    lines = [line.strip() for line in body.strip().splitlines()]
    return (len(entries) <= 1 or lines == [f'"{e}",' for e in entries]) and entries == sorted(entries)


def test_every_list_is_one_entry_per_line_and_sorted():
    blocks = re.finditer(r"^(\w+) = \[(.*?)\]$", SUITES.read_text(), re.MULTILINE | re.DOTALL)
    assert [b.group(1) for b in blocks if not sorted_one_per_line(b.group(2))] == []


def test_every_files_table_is_sorted_one_entry_per_line():
    tables = re.findall(r"^\[(\w+)\.files\]\n(.*?)(?=^\[|\Z)", SUITES.read_text(), re.MULTILINE | re.DOTALL)
    assert sorted(name for name, _ in tables) == sorted(g.name for g in MAP.groups.values() if g.files)
    bad = []
    for name, table in tables:
        lists = re.findall(r'^"([^"]+)" = \[(.*?)\]$', table, re.MULTILINE | re.DOTALL)
        keys = [key for key, _ in lists]
        if keys != sorted(keys) or len(keys) != len(MAP.groups[name].files):
            bad.append(name)
        bad += [key for key, body in lists if not sorted_one_per_line(body)]
    assert bad == []


def test_the_files_a_suite_loads_select_it():
    # skills/sync/sync.py imports harnesslib and opencode from harness/, and harnesslib reads managed.json.
    sync_tests = sorted(p for p in SKILLS_TESTS if p.startswith("skills/sync/") and '"sync.py"' in (REPO / p).read_text())
    assert sync_tests
    for path in ("harness/harnesslib.py", "harness/managed.json", "harness/opencode.py"):
        assert set(sync_tests) <= set(planned(path).skills), path
    # iterm2/agent.py imports the first; iterm2/install.sh snapshots all three.
    for path in ("wsl/program_clone_lease.py", "wsl/procinfo.py", "wsl/opencode_session_owner.py"):
        assert "iterm2" in selected(path).groups, path
    assert "wezterm" in selected("zsh/zshrc").groups  # wezterm/omp/e2e_test.py reads it


def test_a_path_no_test_of_a_suite_reads_does_not_select_it():
    wsl_test = next(p for p in TRACKED if p.startswith("wsl/tests/"))
    for path, not_run in (("lib/common.sh", {"iterm2", "warp", "wezterm", "skills"}), (wsl_test, {"wezterm", "dt"}),
                          ("wezterm/lib/util.lua", {"dt"}), ("agents/AGENTS.md", {"skills"}), (".gitignore", {"skills"})):
        assert not_run & set(selected(path).groups) == set(), path


def test_a_skill_reference_edit_runs_only_the_skill_audit():
    result = planned("skills/spec/references/ticket-template.md")
    assert (result.pytest, result.skills) == (("tests/repo",), ("skills/skillsmith/test_skill_audit.py",))


def test_a_tidy_edit_runs_the_git_group_without_the_bootstrap_shell_suites():
    # bootstrap, dt and skills read other git/ files; pulling them in made a tidy.py edit cost minutes.
    selection = selected("git/tidy.py")
    result = scope.plan(selection, MAP.groups, MAP.shell_unmarked, MAP.shell_e2e)
    assert (selection.groups, result.shell, result.shell_e2e) == (("git", "repo", "wsl"), (), ())


SHELL_SUITES = sorted(Path(p).name for p in TRACKED if re.fullmatch(r"tests/[^/]+_test\.sh", p))


def test_every_shell_suite_has_exactly_one_tier():
    tiers = [*MAP.shell_e2e, *MAP.shell_unmarked]
    assert sorted(tiers) == SHELL_SUITES, "each tests/*_test.sh once, and no entry for a deleted one"


def test_a_shell_suite_that_runs_bootstrap_is_e2e():
    runs_bootstrap = [name for name in SHELL_SUITES if "bootstrap.sh" in (REPO / "tests" / name).read_text()]
    # Empty once the last *_test.sh is gone: delete these two tests and the tier lists with it.
    assert runs_bootstrap and set(runs_bootstrap) <= set(MAP.shell_e2e)
