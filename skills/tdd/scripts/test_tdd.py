"""tdd.py: the budget file, the commented-out count, the host's fast-tier ceiling and the board.

Use scratch commits for pre-push checks and in-memory counts for threshold decisions.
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
                    "[nccd_folders]\nalpha = 1.25\nbeta = 0.5\n"
                    "[nccd_packages]\nprod = 1.30\nalpha = 1.52\n")
    loaded = tdd.load_budget(path)
    assert loaded.max_disabled_cases == 7
    assert loaded.max_nccd == 2.5 and loaded.nccd_folders == {"alpha": 1.25, "beta": 0.5}
    assert loaded.nccd_packages == {"prod": 1.30, "alpha": 1.52}
    assert 0 < loaded.max_fast_seconds < loaded.max_strict_seconds < loaded.max_strict_seconds_board
    assert loaded.max_fast_seconds < loaded.max_fast_seconds_board


def test_a_budget_without_the_retired_max_nccd_loads(tmp_path: Path):
    path = tmp_path / "budget.toml"
    path.write_text("max_disabled_cases = 7\nmax_fast_seconds = 11\nmax_fast_seconds_board = 22\n"
                    "max_strict_seconds = 33\nmax_strict_seconds_board = 44\n"
                    "[nccd_packages]\nprod = 1.30\n")
    loaded = tdd.load_budget(path)
    assert loaded.max_nccd == 3.90 and loaded.nccd_packages == {"prod": 1.30}


def test_a_non_finite_nccd_ceiling_fails(tmp_path: Path):
    path = tmp_path / "budget.toml"
    base = ("max_disabled_cases = 7\nmax_fast_seconds = 11\nmax_fast_seconds_board = 22\n"
            "max_strict_seconds = 33\nmax_strict_seconds_board = 44\nmax_nccd = 2.5\n")
    for extra in ("[nccd_folders]\nalpha = inf\n", "[nccd_packages]\nprod = inf\n",
                  "[nccd_packages]\nprod = nan\n"):
        path.write_text(base + extra)
        with pytest.raises(tdd.BudgetError, match="finite"):
            tdd.load_budget(path)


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
    probe = tmp_path / "tests" / "probe_direct_test.py"  # link-ok: tmp-repo probes prove tests/, lib/tests/, bin/tests/ and wezterm/tests/ suite files count
    probe.parent.mkdir()
    probe.write_text("def test_probe():\n    pass\n")
    # The moved lib suites count too: a disabled case there is still the cheat the ceiling caps.
    lib_probe = tmp_path / "lib" / "tests" / "probe_direct_test.py"
    lib_probe.parent.mkdir(parents=True)
    lib_probe.write_text("# def test_disabled_probe():\n    pass\n")
    bin_probe = tmp_path / "bin" / "tests" / "support" / "probe_support.py"  # link-ok: tmp-repo probe proving the bin support dir counts too
    bin_probe.parent.mkdir(parents=True)
    bin_probe.write_text("x = 1\n")
    wezterm_probe = tmp_path / "wezterm" / "tests" / "probe_direct_test.py"
    wezterm_probe.parent.mkdir(parents=True)
    wezterm_probe.write_text("def test_probe():\n    pass\n")
    tracked = tdd._tracked(tmp_path, *tdd.TEST_PATTERNS)
    assert "tests/probe_direct_test.py" in tracked
    assert "lib/tests/probe_direct_test.py" in tracked
    assert "bin/tests/support/probe_support.py" in tracked
    assert "wezterm/tests/probe_direct_test.py" in tracked
    assert tdd.disabled_tests(tmp_path) == 1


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


def _work_budget(path: Path) -> Path:
    path.write_text("max_disabled_cases = 0\nmax_fast_seconds = 60\nmax_fast_seconds_board = 300\n"
                    "max_strict_seconds = 240\nmax_strict_seconds_board = 1200\nmax_nccd = 1.0\n"
                    "max_stale_units = 50\nmax_smeared_units = 0\nmin_covered_fraction = 0.9\n")
    return path


def _stub_work(tmp_path: Path, report: dict) -> str:
    stub = tmp_path / "stub_work.py"
    stub.write_text(f"import json\nprint(json.dumps({report!r}))\n")
    return f"{sys.executable} -B {stub}"


def _clean_report(**overrides: object) -> dict:
    report: dict[str, object] = {"units": 10, "covered": 10, "cold": 0, "stale": 0, "smeared": 0,
                                 "by_input": {}}
    report.update(overrides)
    return report


def _chdir_checkout(tmp_path: Path, monkeypatch) -> Path:
    # `tdd budget` reads the checkout it runs in, so the stub tests run in a throwaway one.
    root = tmp_path / "checkout"
    root.mkdir()
    subprocess.run(["git", "init", "-q", "--template=", str(root)], check=True, timeout=30)
    monkeypatch.chdir(root)
    return root


@pytest.mark.slow  # starts git to make the throwaway checkout the budget is read in
def test_a_work_report_over_its_ceilings_fails_the_budget(tmp_path: Path, monkeypatch, capsys):
    _chdir_checkout(tmp_path, monkeypatch)
    command = _stub_work(tmp_path, _clean_report(stale=99, smeared=5))
    assert tdd.main(["--budget", str(_work_budget(tmp_path / "budget.toml")),
                     "--work-cmd", command, "budget"]) == 1
    err = capsys.readouterr().err
    assert "99 stale units > max_stale_units 50" in err
    assert "5 smeared units > max_smeared_units 0" in err


@pytest.mark.slow  # starts git to make the throwaway checkout the budget is read in
def test_work_keys_without_a_work_command_are_refused(tmp_path: Path, monkeypatch, capsys):
    _chdir_checkout(tmp_path, monkeypatch)
    path = _work_budget(tmp_path / "budget.toml")
    assert tdd.main(["--budget", str(path), "budget"]) == 2
    assert "--work-cmd" in capsys.readouterr().err
    # A report under every ceiling, with coverage met, passes.
    command = _stub_work(tmp_path, _clean_report(stale=3, smeared=0, covered=9, cold=1))
    assert tdd.main(["--budget", str(path), "--work-cmd", command, "budget"]) == 0


@pytest.mark.slow  # starts git to make the throwaway checkout the budget is read in
def test_zero_smearing_below_the_coverage_threshold_still_fails(tmp_path: Path, monkeypatch, capsys):
    _chdir_checkout(tmp_path, monkeypatch)
    command = _stub_work(tmp_path, _clean_report(covered=4, cold=6, stale=0, smeared=0))
    assert tdd.main(["--budget", str(_work_budget(tmp_path / "budget.toml")),
                     "--work-cmd", command, "budget"]) == 1
    err = capsys.readouterr().err
    assert "4/10" in err and "min_covered_fraction 0.9" in err
    # A tree with zero units has no coverage to claim either.
    assert tdd.work_violations(_clean_report(units=0, covered=0, cold=0), budget(
        max_stale_units=50, max_smeared_units=0, min_covered_fraction=0.9))


@pytest.mark.slow  # starts git to make the throwaway checkout the budget is read in
def test_a_work_report_with_covered_over_units_is_refused(tmp_path: Path, monkeypatch, capsys):
    _chdir_checkout(tmp_path, monkeypatch)
    command = _stub_work(tmp_path, _clean_report(units=10, covered=11, cold=0))
    assert tdd.main(["--budget", str(_work_budget(tmp_path / "budget.toml")),
                     "--work-cmd", command, "budget"]) == 2
    assert "covered 11 exceeds units 10" in capsys.readouterr().err


@pytest.mark.slow
@pytest.mark.parametrize("variable", ["PRE_COMMIT_TO_REF", "PRE_COMMIT_LOCAL_BRANCH"])
def test_push_checks_the_same_commit_for_settings_tests_and_work(tmp_path, monkeypatch, capsys, variable):
    root = _chdir_checkout(tmp_path, monkeypatch)
    path = _work_budget(root / "budget.toml")
    (root / "tests").mkdir()
    case = root / "tests/test_example.py"
    case.write_text("# def test_parked(): pass\n")
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                    "commit", "-qm", "candidate"], check=True)
    sha = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip()
    path.write_text("broken")
    case.write_text("")
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org", "commit", "-qam", "other"], check=True)
    monkeypatch.delenv("PRE_COMMIT_TO_REF", raising=False)
    subprocess.run(["git", "branch", "candidate", sha], check=True)
    monkeypatch.setenv(variable, sha if variable == "PRE_COMMIT_TO_REF" else "refs/heads/candidate")
    command = _stub_work(tmp_path, _clean_report(stale=99))
    stub = tmp_path / "stub_work.py"
    stub.write_text(f"import sys\nassert sys.argv[1:] == ['--tree', '{sha}']\n" + stub.read_text())
    assert tdd.main(["--budget", "budget.toml", "--work-cmd", command, "budget", "--pushed"]) == 1
    err = capsys.readouterr().err
    assert "1 commented-out tests" in err and "99" in err


@pytest.mark.slow
def test_manual_push_check_ignores_a_checkout_symlink(tmp_path, monkeypatch, capsys):
    root = _chdir_checkout(tmp_path, monkeypatch)
    budget = _work_budget(root / "budget.toml")
    (root / "other.toml").write_text(budget.read_text().replace("max_stale_units = 50", "max_stale_units = 100"))
    subprocess.run(["git", "add", "."], check=True)
    subprocess.run(["git", "-c", "user.name=Test", "-c", "user.email=t@example.org",
                    "commit", "-qm", "candidate"], check=True)
    budget.unlink()
    budget.symlink_to("other.toml")
    monkeypatch.delenv("PRE_COMMIT_TO_REF", raising=False)
    monkeypatch.delenv("PRE_COMMIT_LOCAL_BRANCH", raising=False)
    command = _stub_work(tmp_path, _clean_report(stale=99))
    assert tdd.main(["--budget", "budget.toml", "--work-cmd", command, "budget", "--pushed"]) == 1
    assert "max_stale_units" in capsys.readouterr().err
