"""impact.work_report: per-tree stale, covered, cold and smeared counts for the work budgets."""

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import json

from impact_support import impact, pytest, ran, repo

pytestmark = pytest.mark.slow


def test_the_work_report_counts_stale_covered_and_cold_units(repo, capsys):
    (repo / "test-impact.toml").write_text(
        '[[unit]]\nname = "a"\nrun = "cat data/one.txt >/dev/null"\n'
        '[[unit]]\nname = "b"\nrun = "cat data/one.txt >/dev/null"\n'
        '[[unit]]\nname = "c"\nrun = "true"\n')
    assert ran(capsys, "run", "a", "b")[0] == 0
    # c never ran: cold, so stale but never covered. a and b read the file that is about to change.
    (repo / "data/one.txt").write_text("2\n")
    expected = {"units": 3, "covered": 2, "cold": 1, "stale": 3, "smeared": 0,
                "by_input": {"data/one.txt": 2, "no passing run recorded": 1}}
    assert impact.work_report(repo) == expected
    assert impact.main(["work"]) == 0
    line = capsys.readouterr().out.strip()
    assert line == json.dumps(expected, sort_keys=True)
    assert json.loads(line) == expected


def test_smearing_counts_only_non_except_stamp_readers(repo):
    # Records carrying the stamp file as an input (as records made before the stamp
    # filter existed do): a stamp change makes every carrier stale, but only a
    # non-except, non-stamp-unit carrier counts as smeared. The nested suite's
    # reason is a sentence naming its inside unit, never a stamp path.
    (repo / "pyproject.toml").write_text("")
    (repo / "test-impact.toml").write_text(
        '[stamp]\nfiles = ["pyproject.toml"]\nunit = "stamp"\nexcept = ["kept"]\n'
        '[[unit]]\nname = "stamp"\nrun = "cat pyproject.toml"\n'
        '[[unit]]\nname = "kept"\nrun = "cat pyproject.toml"\n'
        '[[unit]]\nname = "reader"\nrun = "cat pyproject.toml"\n'
        '[[unit]]\nname = "clean"\nrun = "cat data/one.txt >/dev/null"\n'
        '[[unit]]\nname = "suite"\nrun = "true"\n'
        '[[unit]]\ninside = "suite"\nname = "in"\nrun = "cat pyproject.toml"\n')
    config = impact.tomllib.loads((repo / "test-impact.toml").read_text())
    found = impact.blobs(repo)
    store, now = impact.Store(repo, config), impact.state(found)
    stamp = {"pyproject.toml": found["pyproject.toml"]}
    for name in ("stamp", "kept", "reader", "in"):
        store.add(name, "cat pyproject.toml", stamp, 0.1, now)
    store.add("clean", "cat data/one.txt >/dev/null", {"data/one.txt": found["data/one.txt"]}, 0.1, now)
    store.add("suite", "true", {}, 0.1, now)
    (repo / "pyproject.toml").write_text("[project]\n")
    assert impact.work_report(repo) == {
        "units": 5, "covered": 5, "cold": 0, "stale": 4, "smeared": 1,
        "by_input": {"nested unit in: pyproject.toml": 1, "pyproject.toml": 3}}


def test_work_report_is_none_exactly_where_stale_units_are_none(repo, capsys):
    (repo / "test-impact.toml").unlink()
    assert impact.stale_units(repo) is None
    assert impact.work_report(repo) is None
    assert impact.main(["work"]) == 2
    (repo / "test-impact.toml").write_text('[[unit]]\nfiles = ["nope/*.x"]\nrun = "true"\n')
    assert impact.stale_units(repo) is None
    assert impact.work_report(repo) is None
    assert impact.main(["work"]) == 2
    assert "test-impact.toml" in capsys.readouterr().err
