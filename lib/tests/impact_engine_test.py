"""impact.py on a throwaway repo whose tests are plain `sh` files: what reruns after a change, and what does not."""
# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one

import tomllib

from impact_support import (
    FILES,
    git,
    impact,
    pytest,
    ran,
    repo,
    seeded,
    seeded_repo,
    subprocess,
    write_impact_log,
)

pytestmark = pytest.mark.slow


@pytest.mark.pure
def test_extra_gate_keys_come_from_the_extra_gates_toml(tmp_path):
    (tmp_path / impact.CONFIG).write_text(
        '[extra_gates]\nsource = "web/"\nsmoke = ["smoke", "-q"]\n')

    assert impact.extra_gate(tmp_path) == ("web/", ["smoke", "-q"])

@pytest.mark.slow  # starts git to select between two committed trees
def test_config_location_follows_the_selected_tree(tmp_path):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    (tmp_path / "test-impact.toml").write_text('[[unit]]\nname = "old"\nrun = "true"\n')
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "old"], check=True)
    old = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert impact.config_path(tmp_path, old) == impact.CONFIG

    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / impact.CONFIG).write_text('[[unit]]\nname = "new"\nrun = "true"\n')
    (tmp_path / "test-impact.toml").unlink()
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "new"], check=True)
    new = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert impact.config_path(tmp_path, new) == "tests/" + impact.CONFIG
    assert 'name = "new"' in (impact.settings(tmp_path, new) or "")
    assert impact.config_path(tmp_path) == "tests/" + impact.CONFIG

    # Both present: the root config wins, in a tree and in the checkout alike.
    (tmp_path / "test-impact.toml").write_text('[[unit]]\nname = "both"\nrun = "true"\n')
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "both"], check=True)
    both = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert impact.config_path(tmp_path, both) == impact.CONFIG
    assert 'name = "both"' in (impact.settings(tmp_path, both) or "")
    assert impact.config_path(tmp_path) == impact.CONFIG
    assert 'name = "both"' in (impact.settings(tmp_path) or "")

@pytest.mark.slow  # starts git to select between two committed trees
def test_config_location_finds_a_non_ascii_subdirectory(tmp_path):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    subdir = "caf\u00e9 tests"
    (tmp_path / subdir).mkdir()
    (tmp_path / subdir / impact.CONFIG).write_text('[[unit]]\nname = "new"\nrun = "true"\n')
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "new"], check=True)
    tree = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    # Without -z git quotes non-ASCII names, so the nested config is invisible to tree discovery.
    assert impact.config_path(tmp_path, tree) == f"{subdir}/{impact.CONFIG}"
    assert 'name = "new"' in (impact.settings(tmp_path, tree) or "")

@pytest.mark.pure
def test_extra_gate_keys_refuse_when_the_toml_names_none(tmp_path):
    (tmp_path / impact.CONFIG).write_text("jobs = 2\n")

    with pytest.raises(ValueError, match=r"\[extra_gates\] is missing"):
        impact.extra_gate(tmp_path)

@pytest.mark.pure
def test_extra_gate_refusals_name_the_selected_config(tmp_path):
    (tmp_path / "tests").mkdir()
    selected = tmp_path / "tests" / impact.CONFIG
    label = r"tests/test-impact\.toml: "
    selected.write_text("jobs = 2\n")
    with pytest.raises(ValueError, match=label + r"\[extra_gates\] is missing"):
        impact.extra_gate(tmp_path)

    selected.write_text('[extra_gates]\nsource = "web/"\nsmoke = "smoke"\n')
    with pytest.raises(ValueError, match=label + r"\[extra_gates\] smoke is not a command list"):
        impact.extra_gate(tmp_path)
    selected.write_text('[extra_gates]\nsource = 1\nsmoke = ["smoke"]\n')
    with pytest.raises(ValueError, match=label + r"\[extra_gates\] source is not a path"):
        impact.extra_gate(tmp_path)
    selected.write_text('[extra_gates]\nenabled = "yes"\nsource = "web/"\nsmoke = ["smoke"]\n')
    with pytest.raises(ValueError, match=label + r"\[extra_gates\] enabled is not a boolean"):
        impact.extra_gate(tmp_path)

@pytest.mark.pure
def test_extra_gate_explicitly_disabled_is_none(tmp_path):
    (tmp_path / impact.CONFIG).write_text('[extra_gates]\nenabled = false\n')

    assert impact.extra_gate(tmp_path) is None
    # The same section without the explicit disable runs, and yields its keys.
    (tmp_path / impact.CONFIG).write_text('[extra_gates]\nsource = "web/"\nsmoke = ["smoke"]\n')
    assert impact.extra_gate(tmp_path) == ("web/", ["smoke"])

@pytest.mark.slow  # starts git to read a committed tree
def test_extra_gate_absent_from_a_tree_is_none(tmp_path):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    (tmp_path / impact.CONFIG).write_text("jobs = 2\n")
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "old"], check=True)
    tree = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()

    assert impact.extra_gate(tmp_path, tree) is None
    # A tree that names the gate yields its keys.
    (tmp_path / impact.CONFIG).write_text('[extra_gates]\nsource = "web/"\nsmoke = ["smoke"]\n')
    subprocess.run(["git", "-C", str(tmp_path), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(tmp_path), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "gate"], check=True)
    gated = subprocess.run(["git", "-C", str(tmp_path), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    assert impact.extra_gate(tmp_path, gated) == ("web/", ["smoke"])

def test_running_finds_a_live_catch_up_and_stops_at_a_finished_one(repo):
    log = write_impact_log(repo, "abc", alive=True)
    assert impact.running(repo) == (log, "state=abc")
    log.with_name(log.name + ".pid").unlink()
    log.with_name(log.name + ".exit").write_text("0\n")
    assert impact.running(repo) is None

def test_catch_up_starts_one_queued_run_for_a_checkout_with_stale_units(repo, tmp_path, capsys, monkeypatch):
    calls = tmp_path / "calls"
    fake = tmp_path / "longrun.sh"
    fake.write_text("#!/bin/sh\n"
                    f'echo "$@" >> "{calls}"\n'
                    'case "$1" in\n'
                    '  state) echo "state=abc" ;;\n'
                    '  start) echo "longrun: started impact pid=1 log=/tmp/impact.log eta=~1m" ;;\n'
                    'esac\n')
    fake.chmod(0o755)
    monkeypatch.setattr(impact, "LONGRUN", fake)
    assert impact.main(["catch-up"]) == 0
    assert "started the catch-up" in capsys.readouterr().out
    assert "start impact" in calls.read_text()

def test_a_second_run_with_nothing_changed_runs_nothing(repo, capsys):
    status, units, last = ran(capsys)
    assert (status, len(units)) == (0, 5) and last.startswith("test-impact: 5 passed, 0 failed, 0 unchanged")
    assert ran(capsys)[:2] == (0, [])
    assert capsys.readouterr().out == ""

def test_a_mode_only_change_invalidates_a_passing_record(seeded, capsys):
    # Same bytes, a different file: a merge candidate that chmods an input must rerun its readers.
    assert impact.stale_units(seeded) == {}
    check = seeded / "checks/greet.check"
    check.chmod(check.stat().st_mode | 0o111)
    assert "checks/greet.check" in (impact.stale_units(seeded) or {})

def test_an_edit_reruns_only_the_units_that_read_the_file(seeded, capsys):
    ran(capsys)
    (seeded / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    assert ran(capsys)[:2] == (0, ["pass checks/sum.check"])
    (seeded / "src/greet.sh").write_text('greet() { echo "hello $1"; }  # same output\n')
    # told.check never opens the file; it reports the read through $TEST_IMPACT_READS, as a container run does.
    assert ran(capsys)[:2] == (0, ["pass checks/greet.check", "pass checks/told.check"])

def test_a_failing_unit_fails_the_run_and_stays_stale_until_it_passes(seeded, capsys):
    ran(capsys)
    (seeded / "src/greet.sh").write_text('greet() { echo "hi $1"; }\n')
    status, units, last = ran(capsys)
    assert (status, units) == (1, ["fail checks/greet.check", "pass checks/told.check"])
    assert last.startswith("test-impact: 1 passed, 1 failed, 3 unchanged")
    assert ran(capsys)[:2] == (1, ["fail checks/greet.check"])
    (seeded / "src/greet.sh").write_text(FILES["src/greet.sh"])
    assert ran(capsys)[:2] == (0, []), "the text it passed with is back, and that record is kept"

def test_a_stamped_file_reruns_only_the_stamp_unit(repo, capsys):
    # Every `uv run` reads pyproject.toml to start; recording that in every unit would rerun them all.
    (repo / "pyproject.toml").write_text("")
    (repo / "test-impact.toml").write_text(
        '[stamp]\nfiles = ["pyproject.toml"]\nunit = "stamp"\n'
        '[[unit]]\nname = "stamp"\nrun = "cat pyproject.toml"\n'
        '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')
    assert ran(capsys)[0] == 0
    (repo / "pyproject.toml").write_text("[tool.pytest]\n")
    assert impact.stale_units(repo) == {"stamp": ["pyproject.toml"]}

def test_a_unit_declared_to_read_a_stamped_file_keeps_it(repo, capsys):
    (repo / "pyproject.toml").write_text("")
    (repo / "checks/stamp.check").write_text("cat pyproject.toml >/dev/null\n")
    (repo / "test-impact.toml").write_text(
        '[stamp]\nfiles = ["pyproject.toml"]\nunit = "stamp"\nexcept = ["checks/stamp.check"]\n'
        '[[unit]]\nname = "stamp"\nrun = "cat pyproject.toml"\n'
        '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')
    assert ran(capsys)[0] == 0
    (repo / "pyproject.toml").write_text("[tool.pytest]\n")
    assert sorted(impact.stale_units(repo) or {}) == ["checks/stamp.check", "stamp"]

def _stamp_gate_repo(repo, capsys):
    # Mirrors the real config shape: two stamp files, a startup-only reader, a data reader in
    # `except` that asserts on uv.lock, and a reader of an unrelated file.
    for name in ("greet.check", "sum.check", "count.check", "told.check"):
        (repo / "checks" / name).unlink()
    (repo / "pyproject.toml").write_text("[project]\nname = 'fixture'\n")
    (repo / "uv.lock").write_text("lock v1\n")
    (repo / "checks/startup.check").write_text("cat pyproject.toml uv.lock >/dev/null\n")
    (repo / "checks/data.check").write_text('[ "$(cat uv.lock)" = "lock v1" ]\n')
    (repo / "checks/unrelated.check").write_text('[ "$(cat data/one.txt)" = "1" ]\n')
    (repo / "test-impact.toml").write_text(
        '[stamp]\nfiles = ["pyproject.toml", "uv.lock"]\nunit = "stamp"\nexcept = ["checks/data.check"]\n'
        '[[unit]]\nname = "stamp"\nrun = "cat pyproject.toml uv.lock >/dev/null"\n'
        '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')
    assert ran(capsys)[0] == 0

def test_a_stamp_only_change_reruns_only_the_stamp_unit_and_except_readers(repo, capsys):
    _stamp_gate_repo(repo, capsys)
    (repo / "uv.lock").write_text("lock v2\n")
    assert impact.stale_units(repo) == {"stamp": ["uv.lock"], "checks/data.check": ["uv.lock"]}

def test_an_unrelated_change_does_not_rerun_stamp_except_units_for_the_stamp(repo, capsys):
    _stamp_gate_repo(repo, capsys)
    (repo / "data/one.txt").write_text("2\n")
    assert impact.stale_units(repo) == {"checks/unrelated.check": ["data/one.txt"]}

def test_a_stamped_file_is_kept_from_scrambling_in_prove(repo, capsys):
    # prove scrambles every file a record does not list; a stamped file is read to start, so it stays as it is.
    (repo / "pyproject.toml").write_text("")
    (repo / "test-impact.toml").write_text(
        '[stamp]\nfiles = ["pyproject.toml"]\nunit = "stamp"\n'
        '[[unit]]\nname = "stamp"\nrun = "cat pyproject.toml"\n'
        '[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')
    assert ran(capsys)[0] == 0
    assert impact.main(["prove"]) == 0

def test_a_batchable_directory_schedules_one_process_and_keeps_each_record_narrow(repo, capsys):
    # One pytest start per directory, still one record per file: the siblings a batch imports are not its reads.
    # told.check writes to $TEST_IMPACT_READS, which a batch does not set; the three that run are enough here.
    (repo / "checks/told.check").unlink()
    (repo / "test-impact.toml").write_text(
        '[batch]\nleast = 3\n[[unit]]\nfiles = ["checks/*.check"]\nbatch = true\n'
        'run = "sh -c \'for f do sh \\"$f\\"; done\' sh {file}"\n'
        '[[unit]]\nname = "names"\nrun = "git ls-files >/dev/null"\n')
    config = tomllib.loads((repo / "test-impact.toml").read_text())
    files = impact.listed(repo)
    wanted = impact.units(config, files)
    jobs = impact.scheduled(wanted, impact.batch_templates(config, files), config)
    assert sorted(job.names for job in jobs) == [
        ("checks/count.check", "checks/greet.check", "checks/sum.check"), ("names",)]
    assert ran(capsys)[0] == 0
    (repo / "checks/sum.check").write_text("true\n")
    assert ran(capsys)[1] == ["pass checks/sum.check"]

def test_a_batch_stops_at_most_and_starts_at_least():
    config = tomllib.loads('[batch]\nleast = 3\nmost = 4\n[[unit]]\nfiles = ["checks/*.check"]\n'
                           'batch = true\nrun = "sh {file}"\n[[unit]]\nname = "names"\nrun = "git ls-files"\n'
                           '[[unit]]\nfiles = ["one/*.check"]\nrun = "sh {file}"\n')
    names = [f"checks/{n}.check" for n in "abcde"] + ["one/lone.check", "one/two.check"]
    jobs = impact.scheduled(impact.units(config, names), impact.batch_templates(config, names), config)
    # Five checks in one directory split at `most`; the second chunk is one file, so it runs alone.
    assert sorted((job.names for job in jobs), key=lambda names: (len(names), names)) == [
        ("checks/e.check",), ("names",), ("one/lone.check",), ("one/two.check",),
        ("checks/a.check", "checks/b.check", "checks/c.check", "checks/d.check")]
    # Two files in a directory are below `least`: they keep a process each, so a targeted run stays exact.
    assert impact.scheduled(impact.units(config, ["one/lone.check", "one/two.check"]),
                            impact.batch_templates(config, ["one/lone.check", "one/two.check"]), config) == [
        impact.Job(("names",), "git ls-files"),
        impact.Job(("one/lone.check",), "sh one/lone.check"), impact.Job(("one/two.check",), "sh one/two.check")]

def test_exclude_units_derives_exceptions_from_other_file_units():
    config = tomllib.loads('''[[unit]]
files = ["tests/**/*.py"]
exclude_units = true
batch = true
run = "pytest {file}"
[[unit]]
files = ["tests/slow_test.py"]
run = "pytest --slow {file}"
[[unit]]
inside = "container"
files = ["tests/inside_test.py"]
run = "pytest {file}"
''')
    files = ["tests/fast_test.py", "tests/slow_test.py", "tests/inside_test.py"]

    assert impact.units(config, files) == {
        "tests/fast_test.py": "pytest tests/fast_test.py",
        "tests/slow_test.py": "pytest --slow tests/slow_test.py",
        "tests/inside_test.py": "pytest tests/inside_test.py",
    }
    assert impact.units(config, files, "container") == {
        "tests/inside_test.py": "pytest tests/inside_test.py",
    }
    assert impact.batch_templates(config, files) == {
        "tests/fast_test.py": ("pytest ", ""),
        "tests/inside_test.py": ("pytest ", ""),
    }
    overlap = tomllib.loads('''[[unit]]
files = ["tests/**/*.py"]
exclude_units = true
run = "pytest {file}"
[[unit]]
files = ["tests/example_test.py"]
run = "pytest --a {file}"
[[unit]]
files = ["tests/example_test.py"]
run = "pytest --b {file}"
''')
    with pytest.raises(ValueError, match="overlapping file units"):
        impact.units(overlap, ["tests/example_test.py"])


def test_overlapping_file_units_refuse_without_fallback():
    config = tomllib.loads('''[[unit]]
files = ["tests/**/*.py"]
run = "pytest {file}"
[[unit]]
files = ["tests/example_test.py"]
run = "pytest --special {file}"
''')
    with pytest.raises(ValueError, match="selected by overlapping file units"):
        impact.units(config, ["tests/example_test.py"])
    with pytest.raises(ValueError, match="selected by overlapping file units"):
        impact.batch_templates(config, ["tests/example_test.py"])


def test_exclude_units_refuses_multiple_fallbacks():
    config = tomllib.loads('''[[unit]]
files = ["tests/**/*.py"]
exclude_units = true
run = "pytest {file}"
[[unit]]
files = ["tests/**/test_*.py"]
exclude_units = true
run = "pytest {file}"
''')
    with pytest.raises(ValueError, match="only one exclude_units fallback"):
        impact.units(config, ["tests/example_test.py"])


def test_exclude_units_must_be_boolean(tmp_path):
    (tmp_path / "test-impact.toml").write_text(
        '[[unit]]\nfiles = ["*.py"]\nexclude_units = ["other"]\nrun = "pytest {file}"\n')
    with pytest.raises(ValueError, match="exclude_units must be true or false"):
        impact.settings(tmp_path)


def test_a_config_whose_units_name_no_file_says_nothing_about_a_commit(repo):
    (repo / "test-impact.toml").write_text('[[unit]]\nfiles = ["checks/*.gone"]\nrun = "sh {file}"\n')
    assert impact.stale_units(repo) is None

def test_a_record_whose_list_of_files_is_gone_still_holds(seeded, capsys):
    # The list exists to name a removed file as the reason a directory changed; the inputs alone decide.
    ran(capsys)
    for names in (seeded / ".git/test-impact/names").iterdir():
        names.unlink()
    (seeded / "src/sum.sh").unlink()
    assert ran(capsys)[:2] == (1, ["fail checks/sum.check", "pass names"])

def test_a_new_file_reruns_a_unit_that_listed_its_directory_and_one_that_asked_git(seeded, capsys):
    ran(capsys)
    (seeded / "data/two.txt").write_text("2\n")
    assert ran(capsys)[:2] == (0, ["pass checks/count.check", "pass names"])
    (seeded / "src/unused.sh").write_text(": nothing reads this\n")
    assert ran(capsys)[:2] == (0, ["pass names"])

def test_a_removed_file_reruns_its_readers_and_the_units_that_listed_where_it_was(repo, capsys):
    # exists.check only stats the file, which moves no access time: a dependence on existence alone is not
    # seen, and stays for the full run's backstop. This test commits, so it builds on repo: the seeded
    # copies' slot clones share their object store with the original seed, not with the copy.
    (repo / "checks/exists.check").write_text("[ -e data/one.txt ]\n")
    ran(capsys)
    (repo / "data/one.txt").rename(repo / "data/uno.txt")  # a rename is a removal and an addition
    (repo / "src/greet.sh").unlink()
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "rename and remove")
    stale = impact.stale_units(repo, "HEAD") or {}
    assert sorted(stale) == ["checks/count.check", "checks/greet.check", "checks/told.check", "names"]
    # count.check never opened the file, but it listed data/, whose list of names the record holds a hash of.
    assert stale["checks/count.check"] == ["data/", "data/one.txt (removed)"]
    status, units, _ = ran(capsys)
    assert status == 1 and units == [
        "fail checks/greet.check", "pass checks/count.check", "pass checks/told.check", "pass names"]

def test_a_removed_directory_reruns_the_units_that_read_it_or_what_was_under_it(repo, capsys):
    # exists.check only stats the file, which moves no access time: its dependence is not seen, and it is
    # not rerun even though its check would now fail. A subdirectory is removed, so `./` keeps its names.
    (repo / "data/sub").mkdir()
    (repo / "data/sub/inner.txt").write_text("x\n")
    (repo / "checks/reads.check").write_text('[ "$(cat data/sub/inner.txt)" = x ]\n')
    (repo / "checks/exists.check").write_text("[ -e data/sub/inner.txt ]\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "a subdirectory and its readers")
    ran(capsys)
    git(repo, "rm", "-qr", "data/sub")
    status, units, _ = ran(capsys)
    assert status == 1 and units == ["fail checks/reads.check", "pass checks/count.check", "pass names"]

@pytest.mark.slow
def test_a_commit_is_judged_by_its_own_content_whatever_the_checkout_holds(seeded, capsys):
    ran(capsys)
    base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    (seeded / "src/sum.sh").write_text("total() { echo 5; }\n")
    git(seeded, "commit", "-qam", "edit")
    (seeded / "src/greet.sh").write_text("greet() { echo changed, not committed; }\n")
    assert impact.main(["stale", "--tree", base]) == 0
    assert capsys.readouterr().out == ""
    assert impact.main(["stale", "--tree", "HEAD"]) == 0
    assert capsys.readouterr().out == "stale by input:\n  src/sum.sh: 1 unit\n"
    assert sorted(impact.stale_units(seeded, "HEAD") or {}) == ["checks/sum.check"]

def test_stale_and_why_name_the_input_that_changed_and_inputs_lists_what_a_unit_read(seeded, capsys):
    ran(capsys)
    (seeded / "src/sum.sh").write_text("total() { echo 5; }\n")
    assert impact.main(["stale"]) == 0
    assert capsys.readouterr().out == "stale by input:\n  src/sum.sh: 1 unit\n"
    assert impact.main(["why", "checks/sum.check"]) == 0
    assert capsys.readouterr().out == "checks/sum.check: src/sum.sh\n"
    assert impact.main(["inputs", "checks/greet.check"]) == 0
    assert capsys.readouterr().out == "checks/greet.check\nsrc/greet.sh\n"

def test_radius_counts_the_units_each_file_reruns(seeded, capsys):
    ran(capsys)
    # Of 8 files: greet.sh is read by two units, sum.sh and each of the four checks by one, the other two by none.
    assert impact.main(["radius"]) == 0
    assert capsys.readouterr().out == "5 units; a change to one file reruns 0.9 of them on average (median 1)\n"
    (seeded / "test-impact.toml").write_text('[[unit]]\nname = "one"\nrun = "cat src/greet.sh >/dev/null"\n')
    ran(capsys)
    assert impact.main(["radius"]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == ["files that rerun more than half of the units:", "     1  src/greet.sh"]

@pytest.mark.parametrize("change", ["edit", "add", "remove", "rename", "mode"])
def test_revision_radius_agrees_with_stale(seeded, capsys, change):
    target = seeded / "data/one.txt"
    expected = {"checks/count.check", "names"}
    if change == "edit":
        (seeded / "src/greet.sh").write_text('greet() { echo "hello ${1}"; }\n')
        expected = {"checks/greet.check", "checks/told.check"}
    elif change == "add":
        (target.parent / "two.txt").write_text("2\n")
    elif change == "remove":
        target.unlink()
    elif change == "rename":
        target.rename(target.with_name("two.txt"))
    else:
        (seeded / "src/greet.sh").chmod(0o755)
        expected = {"checks/greet.check", "checks/told.check"}
    git(seeded, "add", "-A")
    git(seeded, "commit", "-qm", change)
    assert impact.main(["radius", "--base", "HEAD^", "--tree", "HEAD"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == f"top-level: {len(expected)} affected, 0 without baseline evidence, 5 total"
    assert {line.strip().split(":", 1)[0] for line in lines[1:]} == expected
    assert set(impact.stale_units(seeded, "HEAD") or {}) == expected
    if change == "remove":
        targeted, full = ran(capsys), ran(capsys, "run", "--all")
        assert targeted[0] == full[0] == 1
        assert [unit for unit in targeted[1] if unit.startswith("fail ")] == [
            unit for unit in full[1] if unit.startswith("fail ")
        ] == ["fail checks/count.check"]

def test_revision_radius_reports_missing_baseline_evidence(repo, capsys):
    assert impact.main(["radius", "--base", "HEAD"]) == 0
    assert capsys.readouterr().out.splitlines()[0] == "top-level: 0 affected, 5 without baseline evidence, 5 total"

def test_run_refuses_to_record_worktree_results_for_a_revision(repo, capsys):
    with pytest.raises(SystemExit, match="2"):
        impact.main(["run", "--tree", "HEAD"])
    assert "--tree is only supported by read-only commands" in capsys.readouterr().err

def test_a_checkout_that_changes_during_sync_cannot_record_a_pass(repo, capsys, monkeypatch):
    sync = impact.sync

    def edit_then_sync(slot, root, files, keep, *args):
        (root / "src/sum.sh").write_text("total() { echo 5; }\n")
        sync(slot, root, files, keep, *args)

    monkeypatch.setattr(impact, "sync", edit_then_sync)
    assert impact.main(["run", "checks/sum.check"]) == 2
    assert "checkout changed while preparing the test clone" in capsys.readouterr().err
    assert (impact.stale_units(repo) or {})["checks/sum.check"] == []


@pytest.mark.pure
def test_worker_count_env_jobs_raises_above_config(monkeypatch):
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 32)
    monkeypatch.delenv("TEST_IMPACT_JOBS", raising=False)
    monkeypatch.delenv("TEST_IMPACT_MAX_PROCESSES", raising=False)
    config = {"jobs": 4}
    assert impact.worker_count(config, 20) == 4
    monkeypatch.setenv("TEST_IMPACT_JOBS", "6")
    assert impact.worker_count(config, 20) == 6
    # The half-CPU ceiling belongs to the config path: an explicit env override drops it.
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 8)
    assert impact.worker_count(config, 20) == 6


@pytest.mark.pure
def test_worker_count_env_max_processes_caps_below_jobs(monkeypatch):
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 64)
    monkeypatch.delenv("TEST_IMPACT_JOBS", raising=False)
    monkeypatch.delenv("TEST_IMPACT_MAX_PROCESSES", raising=False)
    config = {"jobs": 8}
    assert impact.worker_count(config, 20) == 8
    monkeypatch.setenv("TEST_IMPACT_MAX_PROCESSES", "3")
    assert impact.worker_count(config, 20) == 3
    monkeypatch.setenv("TEST_IMPACT_JOBS", "6")
    monkeypatch.setenv("TEST_IMPACT_MAX_PROCESSES", "2")
    assert impact.worker_count(config, 20) == 2


@pytest.mark.pure
def test_worker_count_env_max_processes_alone_also_drops_half_cpu_ceiling(monkeypatch):
    # An explicit override of either variable takes the env path, half-CPU ceiling gone.
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 8)
    monkeypatch.delenv("TEST_IMPACT_JOBS", raising=False)
    monkeypatch.setenv("TEST_IMPACT_MAX_PROCESSES", "6")
    assert impact.worker_count({"jobs": 8}, 20) == 6


@pytest.mark.pure
def test_worker_count_unset_env_keeps_config_path(monkeypatch):
    # red-first: exempt pins unchanged behavior when no env override is set
    monkeypatch.delenv("TEST_IMPACT_JOBS", raising=False)
    monkeypatch.delenv("TEST_IMPACT_MAX_PROCESSES", raising=False)
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 8)
    assert impact.worker_count({"jobs": 8, "max_processes": 7}, 20) == 4
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 32)
    assert impact.worker_count({"jobs": 8, "max_processes": 3}, 20) == 3


@pytest.mark.parametrize("value", ["", "x", "2.5", "0", "-3"])
@pytest.mark.pure
def test_worker_count_invalid_env_values_are_ignored(monkeypatch, value):
    # red-first: exempt pins unchanged behavior for garbage env values; a naive env-present check would fail this
    monkeypatch.setattr(impact.os, "cpu_count", lambda: 8)
    monkeypatch.setenv("TEST_IMPACT_JOBS", value)
    monkeypatch.setenv("TEST_IMPACT_MAX_PROCESSES", value)
    assert impact.worker_count({"jobs": 8, "max_processes": 7}, 20) == 4


def test_shared_failure_reaches_both_consumers_and_missing_evidence_only_reruns_one(repo, capsys):
    checks = ["checks/greet.check", "checks/sum.check"]
    shared = repo / "src/shared.sh"
    shared.write_text("true\n")
    for check in checks:
        (repo / check).write_text(". src/shared.sh || exit 1\n" + FILES[check])
    git(repo, "add", "src/shared.sh")
    assert ran(capsys)[0] == 0

    shared.write_text("false\n")
    assert ran(capsys)[:2] == (1, [f"fail {check}" for check in checks])
    shared.write_text("true\n")
    assert ran(capsys)[:2] == (0, [])

    config = tomllib.loads(FILES["test-impact.toml"])
    command = impact.units(config, impact.listed(repo))[checks[0]]
    impact.Store(repo, config).path(checks[0], command).unlink()
    assert ran(capsys)[:2] == (0, ["pass checks/greet.check"])
