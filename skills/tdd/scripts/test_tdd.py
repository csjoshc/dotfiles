"""tdd.py: the budget file, the commented-out count, the host's fast-tier ceiling and the board.

Short texts and in-memory counts. Nothing here collects a suite or starts a process.
"""

import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tdd  # noqa: E402

REPO = HERE.parents[2]


def budget(**overrides: object) -> tdd.Budget:
    values: dict[str, object] = {"max_disabled_cases": 2, "max_fast_seconds": 60.0,
                                 "max_fast_seconds_board": 300.0}
    values.update(overrides)
    return tdd.Budget(**values)  # type: ignore[arg-type]


def test_the_budget_file_loads_every_ceiling():
    loaded = tdd.load_budget(REPO / "tests/suite-budget.toml")
    assert loaded.max_disabled_cases >= 0
    assert 0 < loaded.max_fast_seconds < loaded.max_fast_seconds_board


def test_a_missing_ceiling_fails(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_fast_seconds = 60\n")
    with pytest.raises(tdd.BudgetError, match="missing"):
        tdd.load_budget(path)


def test_a_case_count_is_no_longer_a_ceiling(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_disabled_cases = 0\nmax_fast_seconds = 60\nmax_fast_seconds_board = 300\n"
                    "max_cases = 10\n")
    with pytest.raises(tdd.BudgetError, match="unknown keys max_cases"):
        tdd.load_budget(path)


def test_a_commented_out_test_growing_past_its_ceiling_fails():
    assert tdd.violations(3, budget()) == [
        "3 commented-out tests > max_disabled_cases 2: delete the test deliberately, or fix and reinstate it"]


def test_a_suite_under_the_anti_cheat_passes_and_says_what_to_lower():
    assert tdd.violations(1, budget()) == []
    assert tdd.hints(1, budget()) == ["lower max_disabled_cases from 2 to 1"]


def test_the_fast_tier_over_this_machines_ceiling_fails():
    assert tdd.check_fast(60.0, budget()) == []
    over = tdd.check_fast(60.1, budget())
    assert over and "60.1s > 60s on this machine" in over[0]


def test_the_board_gets_a_longer_ceiling():
    assert tdd.check_fast(299.0, budget(), board=True) == []
    over = tdd.check_fast(300.1, budget(), board=True)
    assert over and "300.1s > 300s on the Pi 400" in over[0]


def test_a_pi_400_reads_as_the_board(tmp_path: Path):
    model = tmp_path / "model"
    model.write_text("Raspberry Pi 400 Rev 1.0\n")
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("model name : AMD Ryzen 7\n")
    assert tdd.on_board(model, cpuinfo)


def test_a_laptop_is_not_the_board(tmp_path: Path):
    model = tmp_path / "model"
    model.write_text("MacBook Pro\n")
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("model name : AMD Ryzen 7 7800X3D\n")
    assert not tdd.on_board(model, cpuinfo)


def test_a_missing_model_file_falls_back_to_cpuinfo(tmp_path: Path):
    cpuinfo = tmp_path / "cpuinfo"
    cpuinfo.write_text("Hardware\t: BCM2711\n")
    assert tdd.on_board(tmp_path / "gone", cpuinfo)


def test_a_failing_fast_run_returns_its_code_before_the_time_check():
    assert tdd.run_fast(budget(), lambda: 3, lambda: 0.0) == 3


def test_a_passing_fast_run_reports_and_passes():
    ticks = iter([0.0, 12.0])
    assert tdd.run_fast(budget(), lambda: 0, lambda: next(ticks)) == 0


def test_a_passing_fast_run_over_the_ceiling_fails():
    ticks = iter([0.0, 120.0])
    assert tdd.run_fast(budget(), lambda: 0, lambda: next(ticks)) == 1
