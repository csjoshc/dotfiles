"""lib/tools/coupling.py reads every tracked source of this checkout, and its report counts every folder."""  # link-ok: base package owns the repository tooling

import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib/tools"))
import coupling  # noqa: E402  # link-ok: base package owns the repository tooling


@pytest.mark.slow  # reads every tracked file; the edit hook and test-impact still run it
def test_every_crossing_leaves_its_folder_and_a_tests_reads_count():
    repo = coupling.checkout(REPO)
    # One git call, not 1,777 opens: on /mnt/c the filesystem, not the parse, was the 12 s.
    blobs = coupling.blobs(REPO, [f":{path}" for path in repo.files if coupling.readable(path)])
    texts = {path: blobs[f":{path}"] for path in repo.files if coupling.readable(path)}
    found = coupling.crossings(repo, texts)
    assert found, "the reader found nothing"
    assert [src for src, _ in found if coupling.is_test(src)], "a test is a source: testing a folder brings along what its tests read"
    assert [(src, path) for src, path in found if coupling.folder(src) == coupling.folder(path)] == []
    assert [path for _, path in found if path.rstrip("/") not in repo.files | repo.dirs] == []


def test_the_report_counts_every_top_level_folder(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True, timeout=5)
    for folder in ("app", "lib", "isolated"):
        source = tmp_path / folder / "source.py"
        source.parent.mkdir()
        source.write_text("value = 1\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True, timeout=5)
    monkeypatch.chdir(tmp_path)
    assert coupling.main([]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "folders 3, links 0 (a tree has 2)"
    assert lines[1].startswith("CCD 3, ") and ", NCCD " in lines[1]


@pytest.mark.pure
def test_this_repo_runs_the_check_after_an_edit_and_at_commit():
    assert tomllib.loads((REPO / "pyproject.toml").read_text())["tool"]["edit_check"]["coupling"] is True
    config = (REPO / ".pre-commit-config.yaml").read_text()
    assert "entry: python -B lib/tools/coupling.py --staged\n" in config
    # The root-owned pre-push hooks pass the budget file in; the tools in skills/ name no test file.
    assert "lib/tools/wip_guard.py -- python -B lib/tools/coupling.py --packages --budget suite-budget.toml" in config
    assert 'skills/tdd/scripts/tdd.py --budget suite-budget.toml --work-cmd "python -B lib/tools/impact.py work" budget' in config


@pytest.mark.pure
def test_the_nccd_ceiling_allows_the_measure_at_it_and_refuses_above():
    # The ceilings are written at 2dp, so a measure at 1.6648 sits at its 1.66 ceiling, not over it.
    assert coupling.budget_problems(1.6648, 1.6648, 1.66, {"av": 1.6648}, {"av": 1.6648}, {"av": 1.66}) == []
    over = coupling.budget_problems(3.90, 3.95, 3.90, {}, {}, {})
    assert over and "repo: 3.95 > ceiling 3.9" in over[0]
    folder = coupling.budget_problems(3.90, 3.90, 3.90, {"av": 1.66}, {"av": 1.70}, {"av": 1.66})
    assert folder and "NCCD av: 1.70 > ceiling 1.66" in folder[0]


@pytest.mark.pure
def test_an_nccd_ceiling_above_todays_measure_is_refused():
    # A ceiling left above a measure the branch itself dropped poisons every later push: the
    # PR that drops the measure must drop its ceiling in the same change.
    problems = coupling.budget_problems(1.62, 1.50, 1.62, {"av": 1.62}, {"av": 1.50}, {"av": 1.62})
    assert any("ceiling 1.62 for repo > 1.50 now" in problem for problem in problems), problems
    assert any("ceiling 1.62 for av > 1.50 now" in problem for problem in problems), problems
    assert all("must equal today's measure" in problem for problem in problems), problems


@pytest.mark.pure
def test_an_nccd_ceiling_at_todays_measure_passes_and_below_it_is_refused():
    assert coupling.budget_problems(1.62, 1.50, 1.50, {"av": 1.62}, {"av": 1.50}, {"av": 1.50}) == []
    below = coupling.budget_problems(1.62, 1.62, 1.50, {}, {}, {})
    assert below and "repo: 1.62 > ceiling 1.5" in below[0]


@pytest.mark.pure
def test_an_nccd_ceiling_raised_above_its_base_is_refused():
    # One change may not raise the measure and the ceiling together: the ceiling only falls.
    repo = coupling.budget_problems(3.90, 3.90, 3.95, {}, {}, {})
    assert repo and "ceiling 3.95 for repo > 3.90 on the base" in repo[0]
    folder = coupling.budget_problems(3.90, 3.90, 3.90, {"av": 1.66}, {"av": 1.66}, {"av": 1.70})
    assert folder and "ceiling 1.7 for av > 1.66 on the base" in folder[0]
    assert coupling.budget_problems(None, 1.0, 1.0, {}, {}, {}) == []
