"""tdd.py: the node-id parsing, the ceilings, and the fast-tier time check.

The cases are short texts and in-memory counts. Nothing here collects a suite or starts a process.
"""

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tdd  # noqa: E402

REPO = HERE.parents[2]
COLLECTED = """\
tests/a_test.py::test_one
tests/a_test.py::test_two[alpha]
tests/a_test.py::test_two[beta]
skills/x/test_y.py::Case::test_three
no tests ran in 0.01s
"""


def budget(**overrides: object) -> tdd.Budget:
    values: dict[str, object] = {"max_cases": 10, "max_cases_per_file": 5, "max_disabled_cases": 2,
                                 "max_fast_seconds": 30.0, "exceptions": {}}
    values.update(overrides)
    return tdd.Budget(**values)  # type: ignore[arg-type]


def test_node_ids_read_each_collected_case_and_ignore_the_summary():
    assert tdd.node_ids(COLLECTED) == [
        "tests/a_test.py::test_one",
        "tests/a_test.py::test_two[alpha]",
        "tests/a_test.py::test_two[beta]",
        "skills/x/test_y.py::Case::test_three",
    ]


def test_counts_are_per_file_and_a_parametrized_test_is_cases_not_functions():
    counts = tdd.count_cases(tdd.node_ids(COLLECTED), disabled=0)
    assert counts.cases == 4
    assert counts.per_file == {"tests/a_test.py": 3, "skills/x/test_y.py": 1}


def test_the_budget_file_loads_every_ceiling_and_exception():
    loaded = tdd.load_budget(REPO / "tests/suite-budget.toml")
    assert loaded.max_cases >= 1 and loaded.max_cases_per_file >= 1
    assert loaded.max_disabled_cases >= 0 and loaded.max_fast_seconds > 0
    assert all(entry.max >= 1 and entry.reason for entry in loaded.exceptions.values())


def test_testpaths_come_from_pyproject(tmp_path: Path):
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\ntestpaths = ["one", "two"]\n')
    assert tdd.testpaths(tmp_path) == ["one", "two"]


def test_a_missing_ceiling_fails(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_cases = 10\n")
    with pytest.raises(tdd.BudgetError, match="missing"):
        tdd.load_budget(path)


def test_an_exception_needs_a_reason(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_cases = 10\nmax_cases_per_file = 5\nmax_disabled_cases = 2\nmax_fast_seconds = 30\n"
                    '[[exception]]\npath = "a.py"\nmax = 9\nreason = " "\n')
    with pytest.raises(tdd.BudgetError, match="needs a reason"):
        tdd.load_budget(path)


def test_total_over_the_ceiling_fails_naming_the_ceiling():
    counts = tdd.count_cases(["a_test.py::test_one"] * 11, disabled=0)
    assert tdd.violations(counts, budget(max_cases_per_file=20)) == [
        "11 collected cases > max_cases 10: add inputs to an existing table-driven test, remove a redundant case, "
        "or raise max_cases in tests/suite-budget.toml"]


def test_a_new_file_over_its_cap_fails():
    counts = tdd.count_cases(["a_test.py::test_one"] * 6, disabled=0)
    assert tdd.violations(counts, budget(max_cases=10)) == [
        "a_test.py: 6 cases > max_cases_per_file 5: split the file, or name it in a [[exception]] with a reason"]


def test_an_exception_lifts_one_file_to_its_ceiling_and_no_further():
    counts = tdd.count_cases(["big_test.py::test_one"] * 6, disabled=0)
    lifted = budget(exceptions={"big_test.py": tdd.Exception(max=6, reason="one case per rule")})
    assert tdd.violations(counts, lifted) == []
    too_many = tdd.count_cases(["big_test.py::test_one"] * 7, disabled=0)
    assert tdd.violations(too_many, lifted) == [
        "big_test.py: 7 cases > its [[exception]] max 6: split the file or lower its count"]


def test_an_exception_that_names_no_file_fails():
    counts = tdd.count_cases(["a_test.py::test_one"], disabled=0)
    stale = budget(exceptions={"gone_test.py": tdd.Exception(max=9, reason="one case per rule")})
    assert tdd.violations(counts, stale) == [
        "[[exception]] names no collected test file: gone_test.py: remove the stale entry"]


def test_a_commented_out_test_growing_past_its_ceiling_fails():
    counts = tdd.count_cases(["a_test.py::test_one"], disabled=3)
    assert tdd.violations(counts, budget()) == [
        "3 commented-out tests > max_disabled_cases 2: delete the test deliberately, or fix and reinstate it"]


def test_a_suite_under_every_ceiling_passes_and_says_what_to_lower():
    counts = tdd.count_cases(["a_test.py::test_one"], disabled=1)
    assert tdd.violations(counts, budget()) == []
    assert tdd.hints(counts, budget(exceptions={"a_test.py": tdd.Exception(max=2, reason="r")})) == [
        "lower max_cases from 10 to 1",
        "lower max_disabled_cases from 2 to 1",
        "lower the [[exception]] for a_test.py from 2 to 1",
    ]


def test_the_fast_tier_over_its_ceiling_fails():
    assert tdd.check_fast(30.0, budget()) == []
    over = tdd.check_fast(30.1, budget())
    assert over and "30.1s > max_fast_seconds 30" in over[0]


def test_a_failing_fast_run_returns_its_code_before_the_time_check():
    assert tdd.run_fast(budget(), lambda: 3, lambda: 0.0) == 3


def test_a_passing_fast_run_reports_and_passes():
    ticks = iter([0.0, 12.0])
    assert tdd.run_fast(budget(), lambda: 0, lambda: next(ticks)) == 0
