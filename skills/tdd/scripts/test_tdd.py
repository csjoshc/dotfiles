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










def test_a_missing_ceiling_fails(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_cases = 10\n")
    with pytest.raises(tdd.BudgetError, match="missing"):
        tdd.load_budget(path)






def test_a_new_file_over_its_cap_fails():
    counts = tdd.count_cases(["a_test.py::test_one"] * 6, disabled=0)
    assert tdd.violations(counts, budget(max_cases=10)) == [
        "a_test.py: 6 cases > max_cases_per_file 5: split the file, or name it in a [[exception]] with a reason"]






def test_a_commented_out_test_growing_past_its_ceiling_fails():
    counts = tdd.count_cases(["a_test.py::test_one"], disabled=3)
    assert tdd.violations(counts, budget()) == [
        "3 commented-out tests > max_disabled_cases 2: delete the test deliberately, or fix and reinstate it"]








def test_a_passing_fast_run_reports_and_passes():
    ticks = iter([0.0, 12.0])
    assert tdd.run_fast(budget(), lambda: 0, lambda: next(ticks)) == 0
