"""tdd.py: the budget file, the commented-out count, the host's fast-tier ceiling and the board.

Short texts and in-memory counts. Nothing here collects a suite or starts a process.
"""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import tdd  # noqa: E402

REPO = HERE.parents[2]


def budget(**overrides: object) -> tdd.Budget:
    values: dict[str, object] = {"max_disabled_cases": 2, "max_fast_seconds": 60.0,
                                 "max_fast_seconds_board": 300.0, "max_strict_seconds": 240.0,
                                 "max_strict_seconds_board": 1200.0}
    values.update(overrides)
    return tdd.Budget(**values)  # type: ignore[arg-type]


def test_the_budget_file_loads_every_ceiling(tmp_path: Path):
    # A made-up budget file: the real one's ceilings are pinned where it lives, not read from here.
    path = tmp_path / "budget.toml"
    path.write_text("max_disabled_cases = 7\nmax_fast_seconds = 11\nmax_fast_seconds_board = 22\n"
                    "max_strict_seconds = 33\nmax_strict_seconds_board = 44\nmax_nccd = 2.5\n"
                    "[nccd_folders]\nalpha = 1.25\nbeta = 0.5\n")
    loaded = tdd.load_budget(path)
    assert loaded.max_disabled_cases == 7
    assert loaded.max_nccd == 2.5 and loaded.nccd_folders == {"alpha": 1.25, "beta": 0.5}
    assert 0 < loaded.max_fast_seconds < loaded.max_strict_seconds < loaded.max_strict_seconds_board
    assert loaded.max_fast_seconds < loaded.max_fast_seconds_board


def test_a_missing_ceiling_fails(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_fast_seconds = 60\n")
    with pytest.raises(tdd.BudgetError, match="missing"):
        tdd.load_budget(path)


def test_a_case_count_is_no_longer_a_ceiling(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_disabled_cases = 0\nmax_fast_seconds = 60\nmax_fast_seconds_board = 300\n"
                    "max_strict_seconds = 240\nmax_strict_seconds_board = 1200\nmax_nccd = 3.90\nmax_cases = 10\n")
    with pytest.raises(tdd.BudgetError, match="unknown keys max_cases"):
        tdd.load_budget(path)


def test_a_loop_ceiling_above_the_merge_ceiling_is_refused(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_disabled_cases = 0\nmax_fast_seconds = 300\nmax_fast_seconds_board = 1200\n"
                    "max_strict_seconds = 240\nmax_strict_seconds_board = 1200\nmax_nccd = 3.90\n")
    with pytest.raises(tdd.BudgetError, match="max_fast_seconds <= max_strict_seconds"):
        tdd.load_budget(path)


def test_a_folder_nccd_ceiling_that_is_no_number_is_refused(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_disabled_cases = 0\nmax_fast_seconds = 60\nmax_fast_seconds_board = 300\n"
                    "max_strict_seconds = 240\nmax_strict_seconds_board = 1200\nmax_nccd = 3.90\n"
                    "[nccd_folders]\nav = \"near\"\n")
    with pytest.raises(tdd.BudgetError, match="nccd_folders"):
        tdd.load_budget(path)


@pytest.mark.slow  # starts git to make the throwaway repo the patterns are read in
def test_a_suite_file_directly_in_a_folder_is_counted(tmp_path: Path):
    # An invented probe in a throwaway repo, not a real suite file of this checkout.
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True, timeout=30)
    probe = tmp_path / "tests" / "probe_direct_test.py"
    probe.parent.mkdir()
    probe.write_text("def test_probe():\n    pass\n")
    assert "tests/probe_direct_test.py" in tdd._tracked(tmp_path, *tdd.TEST_PATTERNS)


def test_the_base_count_uses_the_same_patterns_as_the_working_tree():
    # A dirty tree is a different count by design; the equality holds on the tree a push takes.
    if tdd._run(["git", "status", "--porcelain"], REPO).stdout.strip():
        pytest.skip("working tree differs from HEAD")
    assert tdd.base_disabled_tests(REPO, "HEAD") == tdd.disabled_tests(REPO)


def test_a_checkout_without_the_base_revision_counts_no_base():
    assert tdd.base_disabled_tests(REPO, "refs/heads/no-such-base") is None


def test_a_ceiling_above_the_base_count_is_refused():
    over = tdd.ceiling_above_base(3, 2)
    assert over and "max_disabled_cases 3 > 2 commented-out tests on origin/main" in over[0]
    assert tdd.ceiling_above_base(2, 2) == []
    assert tdd.ceiling_above_base(1, 2) == []
    assert tdd.ceiling_above_base(5, None) == []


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


def test_the_strict_run_over_its_ceiling_fails():
    assert tdd.check_strict(240.0, budget()) == []
    over = tdd.check_strict(240.1, budget())
    assert over and "240.1s > 240s on this machine" in over[0]
    assert tdd.check_strict(1199.0, budget(), board=True) == []
    board = tdd.check_strict(1200.5, budget(), board=True)
    assert board and "1200.5s > 1200s on the Pi 400" in board[0]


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


def test_a_passing_strict_run_reports_and_passes():
    ticks = iter([0.0, 150.0])
    assert tdd.run_strict(budget(), lambda: 0, lambda: next(ticks)) == 0


def test_a_strict_run_over_its_ceiling_fails():
    ticks = iter([0.0, 300.0])
    assert tdd.run_strict(budget(), lambda: 0, lambda: next(ticks)) == 1


def test_a_failing_strict_run_returns_its_code():
    assert tdd.run_strict(budget(), lambda: 2, lambda: 0.0) == 2


def test_a_missing_budget_flag_is_refused_before_any_note(capsys: pytest.CaptureFixture[str]):
    assert tdd.main(["budget"]) == 2
    assert "--budget" in capsys.readouterr().err


def test_a_missing_runner_flag_is_refused_for_a_tier(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    assert tdd.main(["--budget", str(tmp_path / "budget.toml"), "fast"]) == 2
    assert "--runner" in capsys.readouterr().err
