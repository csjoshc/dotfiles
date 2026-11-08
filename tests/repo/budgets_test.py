"""The root conftest.py lists tests over their tier's time budget; only TEST_BUDGETS=enforce fails the run."""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CPUS = os.cpu_count() or 1
# 0.25 s, not more: three serial sleeps plus pytest's start must fit this file's own 2 s budget.
SLEEPS = "".join(f"{mark}def test_{name}():\n    time.sleep(0.25)\n\n\n"
                 for name, mark in (("unmarked", ""), ("e2e", ""), ("pure", "@pytest.mark.pure\n")))
# e2e through a collection hook, the way tests/bootstrap/conftest.py marks its sandbox tests.
CONFTEST = ("import os\n\nimport pytest\n\nos.getloadavg = lambda: ({} * os.cpu_count(), 0, 0)\n\n\n"
            "def pytest_collection_modifyitems(items):\n    [i.add_marker(pytest.mark.e2e) for i in items if i.name == 'test_e2e']\n")


def run_pytest(tree: Path, budgets: str, load_per_cpu: float, *args: str) -> subprocess.CompletedProcess[str]:
    for name in ("pyproject.toml", "conftest.py"):
        shutil.copy2(REPO / name, tree / name)
    (tree / "tests").mkdir(exist_ok=True)
    (tree / "tests/conftest.py").write_text(CONFTEST.format(load_per_cpu))
    (tree / "tests/sleep_test.py").write_text(f"import time\n\nimport pytest\n\n\n{SLEEPS}")
    # Removed or set either way, since this suite itself runs under tests/run.sh --budgets.
    env = {k: v for k, v in os.environ.items() if k != "TEST_BUDGETS"} | ({"TEST_BUDGETS": budgets} if budgets else {})
    return subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "budget_unmarked=0.2",
                           "-o", "budget_e2e=5", *args], cwd=tree, capture_output=True, text=True, timeout=120,
                          check=False, env=env | {"COLUMNS": "300"})


@pytest.mark.slow
def test_an_unmarked_test_over_budget_is_listed_and_the_run_passes(tmp_path: Path):
    result = run_pytest(tmp_path, "", 0)
    assert result.returncode == 0 and re.search(rf"^over budget: slack x1\.00 \(load 0\.0, {CPUS} cpus\)\n"
                                                r"tests/sleep_test\.py::test_unmarked unmarked \d\.\ds > 0\.2s\n"
                                                r"3 passed, 1 over budget in ", result.stdout, re.M), result.stdout


@pytest.mark.slow
def test_enforce_fails_the_run_naming_the_test_under_xdist(tmp_path: Path):
    result = run_pytest(tmp_path, "enforce", 0, "-n", "2")
    # 7, not 1: tests/run.sh marks a suite that failed on budgets alone (conftest.py BUDGET_ONLY).
    assert result.returncode == 7 and re.search(r"cpus\)\ntests/sleep_test\.py::test_unmarked unmarked .*\n"
                                                r"TEST_BUDGETS=enforce .*\n3 passed, 1 over budget in ", result.stdout), result.stdout


@pytest.mark.slow
def test_machine_load_raises_every_budget(tmp_path: Path):
    result = run_pytest(tmp_path, "enforce", 4)
    assert result.returncode == 0 and "over budget" not in result.stdout, result.stdout
    out = run_pytest(tmp_path, "", 4, "-o", "budget_unmarked=0.04", "-k", "unmarked").stdout
    assert f"over budget: slack x5.00 (load {4.0 * CPUS:.1f}, {CPUS} cpus)\n" in out, out


def test_an_unknown_budget_mode_is_a_usage_error(tmp_path: Path):
    result = run_pytest(tmp_path, "yes", 0)
    assert result.returncode == 4 and "TEST_BUDGETS=yes: the only value is enforce" in result.stderr, result.stderr
