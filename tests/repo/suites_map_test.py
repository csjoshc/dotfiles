"""tests/suites.toml accounts for the repo, so `run.sh --changed` cannot skip a test by forgetting a path.

Every tracked file is covered by a group, runs everything, or is listed as untested; every pytest file
runs in exactly one group; every shell suite has one tier; every entry still names something; and every
list stays one entry per line.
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


def accounted(path: str) -> bool:
    patterns = [p for g in MAP.groups.values() for p in g.covers] + [*MAP.everything, *MAP.untested]
    return scope.covered(path, patterns)


def test_every_tracked_file_is_covered_runs_everything_or_is_untested():
    assert [p for p in TRACKED if not accounted(p)] == []


def test_every_pytest_file_runs_in_exactly_one_group():
    config = tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["pytest"]["ini_options"]
    collected = [p for p in TRACKED
                 if any(p.startswith(root + "/") for root in config["testpaths"])
                 and any(fnmatch.fnmatchcase(Path(p).name, pat) for pat in config["python_files"])]
    # run_bootstrap's pytest run ignores a file another suite runs by name.
    by_name = set(re.findall(r"--ignore=(tests/[\w/]+\.py)", RUN))
    owners = {p: [g.name for g in MAP.groups.values() if any(p.startswith(t.rstrip("/") + "/") for t in g.tests)]
              for p in collected if p not in by_name}
    assert {p: names for p, names in owners.items() if len(names) != 1} == {}


def test_every_entry_names_something_that_exists():
    suites = set(re.search(r"^suites=\(([^)]*)\)", RUN, re.MULTILINE).group(1).split())  # type: ignore[union-attr]
    assert {g.suite for g in MAP.groups.values() if g.suite} <= suites
    assert [t for g in MAP.groups.values() for t in g.tests if not (REPO / t).is_dir()] == []
    patterns = [p for g in MAP.groups.values() for p in g.covers] + [*MAP.everything, *MAP.untested]
    assert [p for p in patterns if not any(fnmatch.fnmatchcase(f, p) for f in TRACKED)] == [], "a stale entry"


def test_every_list_is_one_entry_per_line_and_sorted():
    bad = []
    for block in re.finditer(r"^(\w+) = \[(.*?)\]", SUITES.read_text(), re.MULTILINE | re.DOTALL):
        body = block.group(2)
        entries = re.findall(r'"([^"]+)"', body)
        lines = [line.strip() for line in body.strip().splitlines()]
        one_per_line = len(entries) <= 1 or lines == [f'"{e}",' for e in entries]
        if not one_per_line or entries != sorted(entries):
            bad.append(block.group(1))
    assert bad == []


def test_a_tidy_edit_runs_the_git_group_without_the_bootstrap_shell_suites():
    # bootstrap, dt and skills read other git/ files; pulling them in made a tidy.py edit cost minutes.
    selection = scope.select(("git/tidy.py",), MAP.groups, MAP.untested, MAP.everything)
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
