"""The `timing` marker, tests/timing-tests.toml and test-impact's units agree on which tests depend on wall-clock load."""

import os
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
import repo_scan

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib/tools"))  # link-ok: base package owns the repository tooling
import impact  # noqa: E402  # link-ok: base package owns the repository tooling

LIST = REPO / "tests/timing-tests.toml"
# What test-impact.toml's pytest units pass to pytest: a unit that failed under load would block a push.  link-ok: this test holds the filter the config passes to pytest
UNITS_FILTER = "not e2e and not timing"
# What pytest collects from the testpaths in pyproject.toml.
TEST_FILE = re.compile(r"^(tests|harness/tests|work_template/tests|lib/tests|llm/tests|git/tests|bin/tests|skills/tests|zsh/tests)/(.*/)?(test_[^/]*|[^/]*_test)\.py$")
FIXTURE = "import pytest\n\n\ndef test_plain():\n    pass\n\n\n@pytest.mark.timing\ndef test_clock():\n    pass\n"


def pytest_run(*args: str, cwd: Path = REPO) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-p", "no:cacheprovider", "-p", "no:xdist", *args],
                          cwd=cwd, capture_output=True, text=True, timeout=120, check=False,
                          env={**os.environ, "COLUMNS": "300"})


def problems(marked: set[str], listed: set[str]) -> list[str]:
    return [f"marked but not listed: {i}" for i in sorted(marked - listed)] + [
        f"listed but missing or not marked timing: {i}" for i in sorted(listed - marked)]


@pytest.mark.slow  # starts two pytest runs (2.4 s); the full suite and test-impact keep it
def test_a_test_impact_unit_deselects_timing(tmp_path: Path):
    # red-first: exempt pins the kept invariant that test-impact's units deselect timing; the filter moved here, the behavior did not change
    assert f'-m "{UNITS_FILTER}"' in (impact.settings(REPO) or "")
    for name in ("pyproject.toml", "conftest.py"):
        shutil.copy2(REPO / name, tmp_path / name)
    (tmp_path / "lib").mkdir()
    shutil.copy2(REPO / "lib/caller_env.txt", tmp_path / "lib/caller_env.txt")  # conftest.py reads it
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests/clock_test.py").write_text(FIXTURE)
    unit = pytest_run("-m", UNITS_FILTER, cwd=tmp_path)
    assert "1 passed, 1 deselected" in unit.stdout, unit.stdout
    plain = pytest_run(cwd=tmp_path)
    assert "2 passed" in plain.stdout and "deselected" not in plain.stdout, plain.stdout


def test_unlisted_timing_test_fails():
    assert problems({"tests/a_test.py::test_x"}, set()) == ["marked but not listed: tests/a_test.py::test_x"]


def test_listed_but_missing_fails():
    assert problems(set(), {"tests/a_test.py::gone"}) == [
        "listed but missing or not marked timing: tests/a_test.py::gone"]


@pytest.mark.slow  # collects the marked files in pytest children (8.3 s); the full suite keeps it
def test_every_timing_test_is_listed_and_every_listed_test_is_one():
    listed = {t["id"] for t in tomllib.loads(LIST.read_text()).get("test", [])}
    assert all(t.get("reason") for t in tomllib.loads(LIST.read_text()).get("test", []))
    # A file that marks a test `timing` names the marker, so collecting those files finds every marked
    # test; collecting the whole repo from here was the slowest test in the suite (about 16 s).
    # `:(glob)` so a top-level test file matches too, as TEST_FILE's `(.*/)?` allows.
    named = [rel for rel in repo_scan.candidates(
        "timing", untracked=False, pathspecs=[
            ":(glob)tests/**/*.py", ":(glob)harness/tests/**/*.py", ":(glob)work_template/tests/**/*.py", ":(glob)lib/tests/**/*.py", ":(glob)llm/tests/**/*.py", ":(glob)git/tests/**/*.py", ":(glob)bin/tests/**/*.py", ":(glob)skills/tests/**/*.py", ":(glob)zsh/tests/**/*.py",
        ])
        if TEST_FILE.match(rel)]
    out = pytest_run("--collect-only", "-q", "-m", "timing", *named).stdout if named else ""
    marked = {line for line in out.splitlines() if re.match(r"\S+\.py::\S", line)}
    assert problems(marked, listed) == []
