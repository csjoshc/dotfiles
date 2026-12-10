"""impact.py on a throwaway repo whose tests are plain `sh` files: what reruns after a change, and what does not."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import tomllib

from impact_support import (
    FILES,
    NESTED,
    TOOL,
    bare_value,
    git,
    impact,
    os,
    pytest,
    ran,
    repo,
    seeded,
    seeded_repo,
    subprocess,
)

pytestmark = pytest.mark.slow


def test_prove_reaches_the_units_inside(repo, capsys):
    (repo / "test-impact.toml").write_text(NESTED)
    (repo / "checks/blind.check").write_text("git show HEAD:src/greet.sh | grep -q hello\n")
    (repo / "checks/greet.check").unlink()  # or src/greet.sh is an input of the suite, and stays as it is
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert impact.main(["prove"]) == 1
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "run suite"
    assert any(line.startswith("unproved suite (exit 1") for line in lines)

def test_readers_names_the_units_whose_last_passing_run_read_a_path(seeded, capsys):
    ran(capsys)
    assert impact.main(["readers", "src/greet.sh"]) == 0
    assert capsys.readouterr().out == "checks/greet.check\nchecks/told.check\n"
    # A unit is a reader of its own file; count.check listed data/ and never opened the file in it.
    assert impact.main(["readers", "data/one.txt", "src/sum.sh", "checks/count.check"]) == 0
    assert capsys.readouterr().out == "checks/count.check\nchecks/sum.check\n"
    (seeded / "test-impact.toml").write_text(NESTED)
    ran(capsys)
    assert impact.main(["readers", "src/sum.sh"]) == 0
    assert capsys.readouterr().out == "checks/sum.check\nsuite\n", "the units inside a unit, and the unit that runs them"

def test_a_unit_that_does_not_end_is_stopped_and_fails(repo, capsys):
    (repo / "test-impact.toml").write_text('timeout = 30\n[[unit]]\nname = "hangs"\ntimeout = 0.2\nrun = "sleep 30"\n'
                                           '[[unit]]\nname = "ends"\nrun = "true"\n')
    status, units, _ = ran(capsys)
    assert (status, units) == (1, ["fail hangs", "pass ends"])
    assert ran(capsys, "run")[1] == ["fail hangs"], "it stays stale"

def test_a_unit_that_is_stopped_takes_what_it_started_with_it(tmp_path):
    started = tmp_path / "pid"
    with (tmp_path / "log").open("w") as out:
        assert impact.ended(f"sleep 30 & echo $! >{started}; wait", 2, stdout=out, stderr=subprocess.STDOUT) == 124
    with pytest.raises(ProcessLookupError):
        os.kill(int(started.read_text()), 0)

def test_the_slowest_units_start_first(repo, capsys):
    (repo / "test-impact.toml").write_text('jobs = 1\n[[unit]]\nname = "a quick"\nrun = "true"\n'
                                           '[[unit]]\nname = "z slow"\nrun = "sleep 0.5"\n')
    ran(capsys)
    assert impact.main(["run", "--all"]) == 0
    starting = [line for line in capsys.readouterr().out.splitlines() if line.startswith("run ")]
    assert starting == ["run z slow", "run a quick"]

@pytest.mark.slow
def test_a_folder_with_no_config_is_refused(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert impact.main(["run"]) == 2
    assert "no test-impact.toml" in capsys.readouterr().err

@pytest.mark.pure
def test_a_star_stays_in_a_path_segment_and_a_double_star_crosses_it():
    # fnmatch's `*` crossed `/`: in a second repo `tests/test_*.py` matched tests/test_utils/__init__.py.
    files = ["checks/a.check", "checks/deep/b.check", "checks/deep/deeper/c.check",
             "tests/test_utils/__init__.py", "tests/test_utils/test_x.py"]

    def found(*globs: str, exclude: list[str] | None = None) -> list[str]:
        entry = {"files": list(globs), "run": "sh {file}"}
        if exclude:
            entry["exclude"] = exclude
        return sorted(impact.units({"unit": [entry]}, files))

    assert found("checks/*.check") == ["checks/a.check"]
    assert found("checks/**/*.check") == files[:3], "`**` reaches every depth, one included"
    assert found("checks/**/*.check", exclude=["checks/deep/**"]) == ["checks/a.check"]
    assert found("tests/test_*.py") == []
    assert found("tests/**/test_*.py") == ["tests/test_utils/test_x.py"]
    assert impact.match("a/b/c", "a?/c") is False and impact.match("ab/c", "a?/c") is True

def test_reader_counts_use_newest_leaf_records_once(repo):
    # The suite wrapper's record aggregates its inside units; counting the nested
    # units too would list the same read twice.
    (repo / "test-impact.toml").write_text(
        'jobs = 2\n[[unit]]\nname = "suite"\nrun = "%s run --inside suite"\n'
        '[[unit]]\ninside = "suite"\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n'
        '[[unit]]\nname = "names"\nrun = "git ls-files >/dev/null"\n'
        '[[unit]]\nfiles = ["src/*.sh"]\nrun = "true"\n' % TOOL)
    config = tomllib.loads((repo / "test-impact.toml").read_text())
    all_units = impact.units(config, impact.listed(repo))
    store = impact.Store(repo, config)
    now = impact.state(impact.blobs(repo))
    store.add("suite", all_units["suite"],
              {"src/greet.sh": now["src/greet.sh"], "checks/greet.check": now["checks/greet.check"]}, 0.1, now)
    store.add("names", all_units["names"], {"src/greet.sh": now["src/greet.sh"]}, 0.1, now)
    store.add("src/sum.sh", all_units["src/sum.sh"], {}, 0.1, now)
    counts = impact.reader_counts(repo)
    assert counts is not None
    assert counts["src/greet.sh"] == ["names", "suite"]
    assert counts["checks/greet.check"] == ["suite"]
    assert counts["src/sum.sh"] == ["src/sum.sh"], "a unit counts as a reader of its own file"
    nested = {"checks/count.check", "checks/greet.check", "checks/sum.check", "checks/told.check"}
    listed_units = {unit for readers in counts.values() for unit in readers}
    assert not nested & listed_units
    assert all(len(readers) == len(set(readers)) for readers in counts.values())

def test_reader_counts_use_newest_records_even_when_they_no_longer_hold(repo, tmp_path):
    config = tomllib.loads((repo / "test-impact.toml").read_text())
    all_units = impact.units(config, impact.listed(repo))
    store = impact.Store(repo, config)
    now = impact.state(impact.blobs(repo))
    # greet.check's newest (only) record is for other content: stale for this tree, but it is
    # still the canonical basis, so its reads count (and it counts as a reader of its own
    # file). sum.check has no record at all, so its reads are unknown and it counts nowhere.
    store.add("checks/greet.check", all_units["checks/greet.check"],
              {"src/greet.sh": "100644:" + "0" * 40}, 0.1, now)
    store.add("names", all_units["names"], {"src/greet.sh": now["src/greet.sh"]}, 0.1, now)
    counts = impact.reader_counts(repo)
    assert counts is not None
    assert counts["src/greet.sh"] == ["checks/greet.check", "names"]
    assert counts["checks/greet.check"] == ["checks/greet.check"]
    assert counts["checks/sum.check"] == []
    empty = tmp_path / "empty"
    empty.mkdir()
    assert impact.reader_counts(empty) is None
    assert impact.dir_reader_counts(empty) is None

@pytest.mark.slow  # starts git to clone a slot from a bare-flagged source
def test_slot_cloned_from_bare_source_is_a_working_clone(repo):
    # Pin, not red-first: git 2.56 clone --shared --no-checkout already yields a non-bare slot
    # from a bare source (measured), and sync sets no core.bare itself. This pins that contract.
    files, now = impact.listed(repo), impact.state(impact.blobs(repo))
    git(repo, "config", "core.bare", "true")
    slot = repo / ".git/test-impact/slots/bare-source/0"
    impact.sync(slot, repo, files, [], now)
    assert bare_value(slot) == ("false", "false")
    assert (slot / "src/greet.sh").read_text() == FILES["src/greet.sh"]
    assert subprocess.run(["git", "-C", str(slot), "status", "--porcelain", "--", "."],
                          capture_output=True, text=True, check=True).stdout == ""
    assert bare_value(repo)[0] == "true", "sync heals its slot, not the checkout it cloned from"

@pytest.mark.slow  # starts git to clone slots and flip a reused one bare
def test_sync_heals_a_bare_slot(repo):
    # A reused slot left bare (its config flipped in the slot) must not fail every later sync at checkout.
    slot = repo / ".git/test-impact/slots/bare-heal/0"
    impact.sync(slot, repo, impact.listed(repo), [], impact.state(impact.blobs(repo)))
    git(slot, "config", "core.bare", "true")
    (repo / "data/two.txt").write_text("2\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "advance")
    impact.sync(slot, repo, impact.listed(repo), [], impact.state(impact.blobs(repo)))
    assert bare_value(slot) == ("false", "false")
    assert (slot / "data/two.txt").read_text() == "2\n"
    shown = subprocess.run(["git", "-C", str(slot), "show", "HEAD:data/two.txt"],
                           capture_output=True, text=True, check=True).stdout
    assert shown == "2\n"
    # The other bare shape: the slot itself is a bare gitdir, with no .git directory to checkout from.
    layout = repo / ".git/test-impact/slots/bare-layout/0"
    subprocess.run(["git", "clone", "-q", "--bare", "--template=", str(repo), str(layout)], check=True)
    impact.sync(layout, repo, impact.listed(repo), [], impact.state(impact.blobs(repo)))
    assert bare_value(layout) == ("false", "false")
    assert (layout / "data/two.txt").read_text() == "2\n"
