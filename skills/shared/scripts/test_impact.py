"""impact.py on a throwaway repo whose tests are plain `sh` files: what reruns after a change, and what does not."""

import contextlib
import fcntl
import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
import tomllib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

import pytest

HERE = Path(__file__).resolve().parents[3] / "lib/tools"  # link-ok: base package owns the repository tooling
sys.path.insert(0, str(HERE))
import impact  # noqa: E402  # link-ok: base package owns the repository tooling

# Every case sleeps out atime settling (>1 s), so this file sits in the slow tier --fast leaves out.
pytestmark = pytest.mark.slow

FILES = {
    "test-impact.toml": 'jobs = 2\n[[unit]]\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n'
                        '[[unit]]\nname = "names"\nrun = "git ls-files >/dev/null"\n',
    "src/greet.sh": 'greet() { echo "hello $1"; }\n',
    "src/sum.sh": "total() { echo $(( $1 + $2 )); }\n",
    "data/one.txt": "1\n",
    "checks/greet.check": '. src/greet.sh\n[ "$(greet bob)" = "hello bob" ]\n',
    "checks/sum.check": '. src/sum.sh\n[ "$(total 2 3)" = 5 ]\n',
    "checks/count.check": "[ \"$(ls data | wc -l)\" -ge 1 ]\n",
    "checks/told.check": 'echo src/greet.sh > "$TEST_IMPACT_READS"\n',
}


@pytest.mark.pure
def test_board_gate_keys_come_from_the_managed_merge_toml(tmp_path):
    (tmp_path / impact.CONFIG).write_text(
        '[managed_merge]\nboard_source = "web/"\nboard_smoke = ["smoke", "-q"]\n')

    assert impact.board_source(tmp_path) == "web/"
    assert impact.board_smoke(tmp_path) == ["smoke", "-q"]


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
def test_board_gate_keys_refuse_when_the_toml_names_none(tmp_path):
    (tmp_path / impact.CONFIG).write_text("jobs = 2\n")

    with pytest.raises(ValueError, match=r"\[managed_merge\] board_smoke is missing"):
        impact.board_smoke(tmp_path)
    with pytest.raises(ValueError, match=r"\[managed_merge\] board_source is missing"):
        impact.board_source(tmp_path)


@pytest.mark.pure
def test_board_gate_refusals_name_the_selected_config(tmp_path):
    (tmp_path / "tests").mkdir()
    selected = tmp_path / "tests" / impact.CONFIG
    label = r"tests/test-impact\.toml: "
    selected.write_text("jobs = 2\n")
    with pytest.raises(ValueError, match=label + r"\[managed_merge\] board_smoke is missing"):
        impact.board_smoke(tmp_path)
    with pytest.raises(ValueError, match=label + r"\[managed_merge\] board_source is missing"):
        impact.board_source(tmp_path)

    selected.write_text('[managed_merge]\nboard_smoke = "smoke"\nboard_source = 1\n')
    with pytest.raises(ValueError, match=label + r"\[managed_merge\] board_smoke is not a command list"):
        impact.board_smoke(tmp_path)
    with pytest.raises(ValueError, match=label + r"\[managed_merge\] board_source is not a path"):
        impact.board_source(tmp_path)


class Repo(Path):
    """A checkout whose edits land 0.4 s in the past. impact's sync() sleeps until a copied file is out
    of git's racy-index window, and copy2 keeps the mtime, so an edit costs the unit a 0.7 s wait."""

    def write_text(self, data, *args, **kwargs):
        written = super().write_text(data, *args, **kwargs)
        past = time.time() - 0.4
        os.utime(self, (past, past))
        return written


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *args], check=True, capture_output=True)


def populated(root: Path) -> Path:
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(root)], check=True)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    return root


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Repo:
    root = Repo(tmp_path / "repo")
    populated(root)
    monkeypatch.chdir(root)
    # impact.SETTLE stays as on a real run: under load a unit outlasts the late move of an access time that a
    # copy into its clone made, and a wait of 0 then counts that move as the unit's read.
    return root


@pytest.fixture(scope="session")
def seeded_repo(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A FILES repo with the first `run` behind it: `seeded` copies the checkout, the records and the
    slot clones, so a test pays for the runs its own edits make stale, not for a baseline of five."""
    root = populated(Path(tmp_path_factory.mktemp("impact-seed")) / "repo")
    cwd = os.getcwd()
    os.chdir(root)
    try:
        with contextlib.redirect_stdout(io.StringIO()):
            assert impact.main(["run"]) == 0
    finally:
        os.chdir(cwd)
    return root


@pytest.fixture
def seeded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, seeded_repo: Path) -> Repo:
    root = Repo(tmp_path / "repo")
    shutil.copytree(seeded_repo, root)
    # run() names the clones' directory after the checkout path's hash; the copies take this one's.
    slots = root / ".git/test-impact/slots"
    for entry in slots.iterdir():
        moved = entry.rename(slots / hashlib.blake2b(str(root.resolve()).encode(), digest_size=6).hexdigest())
        for alternate in moved.glob("*/.git/objects/info/alternates"):
            alternate.write_text(f"{root / '.git/objects'}\n")
    monkeypatch.chdir(root)
    return root


def slot_dir(root: Path) -> Path:
    """The slots directory run() names for this checkout, as the seeded fixture renames it."""
    root = Path(root).resolve()
    name = hashlib.blake2b(str(root).encode(), digest_size=6).hexdigest()
    return root / ".git/test-impact/slots" / name


def ran(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
    """Exit status, the units that ran (sorted, with pass or fail), and the last line."""
    status = impact.main(list(argv) or ["run"])
    lines = capsys.readouterr().out.splitlines()
    return status, sorted(" ".join(line.split()[:2]) for line in lines if line.startswith(("pass ", "fail "))), lines[-1] if lines else ""


def write_impact_log(root: Path, state: str, alive: bool) -> Path:
    logs = root / ".agent-local/logs"
    logs.mkdir(parents=True, exist_ok=True)
    log = logs / "impact-20260101-000000.log"
    log.write_text(f"state={state}\nlongrun: impact in {root}: {sys.executable} -B {HERE / 'impact.py'} run \n")
    sidecar = log.with_name(log.name + (".pid" if alive else ".exit"))
    sidecar.write_text(f"{os.getpid()} 0 impact\n" if alive else "0\n")
    return log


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


def test_a_commit_is_judged_by_its_own_content_whatever_the_checkout_holds(seeded, capsys):
    ran(capsys)
    base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    (seeded / "src/sum.sh").write_text("total() { echo 5; }\n")
    git(seeded, "commit", "-qam", "edit")
    (seeded / "src/greet.sh").write_text("greet() { echo changed, not committed; }\n")
    assert impact.main(["stale", "--tree", base]) == 0
    assert capsys.readouterr().out == ""
    assert impact.main(["stale", "--tree", "HEAD"]) == 0
    assert capsys.readouterr().out == "checks/sum.check: src/sum.sh\n"
    assert sorted(impact.stale_units(seeded, "HEAD") or {}) == ["checks/sum.check"]


def test_stale_and_why_name_the_input_that_changed_and_inputs_lists_what_a_unit_read(seeded, capsys):
    ran(capsys)
    (seeded / "src/sum.sh").write_text("total() { echo 5; }\n")
    assert impact.main(["stale"]) == 0
    assert capsys.readouterr().out == "checks/sum.check: src/sum.sh\n"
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


def test_a_half_built_slot_is_discarded_and_rebuilt(repo, capsys):
    # A clone killed between creating .git and finishing left an empty .git behind, and `fresh` then
    # stayed false forever: every sync died in checkout until a human removed the slot by hand.
    slots = slot_dir(repo)
    slot = slots / "0"
    (slot / ".git").mkdir(parents=True)
    litter = slots / ".tmp-0-999-killed"
    litter.mkdir()
    (litter / "partial").write_text("x\n")
    # Another slot's litter may be a concurrent run's live build, never this holder's to remove.
    other = slots / ".tmp-1-999-building"
    other.mkdir()
    (other / "partial").write_text("x\n")
    assert ran(capsys, "run", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    assert not litter.exists(), "the killed clone's litter is cleaned on sight, only for this slot"
    assert (other / "partial").is_file(), "slot 1's in-progress build survives a slot 0 sync"
    assert (slot / ".git" / "HEAD").is_file()
    # A lock left by a crashed holder is stale in the same way, and is discarded with the slot.
    (slot / ".git" / "index.lock").write_text("")
    (slot / ".git" / "HEAD.lock").write_text("")
    assert ran(capsys, "run", "--all", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])


def test_a_corrupt_index_discards_the_slot_and_retries_the_sync_once(repo, capsys):
    # The healthy-looking slot (HEAD verifies, no lock files) fails in fetch on its garbage index:
    # sync quarantines it and retries from a fresh clone instead of killing the run.
    assert ran(capsys, "run", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    slot = slot_dir(repo) / "0"
    (slot / ".git" / "index").write_bytes(b"garbage-not-an-index")
    assert ran(capsys, "run", "--all", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    assert (slot / ".git" / "index").is_file()


@pytest.mark.pure
def test_a_second_sync_failure_propagates_chained_from_the_first(tmp_path, monkeypatch):
    # The wrapper retries a git failure once from a discarded slot; the second failure propagates,
    # chained from the first so a differently-failing rebuild keeps both commands in the traceback.
    # The seam is _sync_once, the attempt the wrapper retries: patching sync itself cannot tell
    # one attempt from two.
    slot = tmp_path / "0"
    first = subprocess.CalledProcessError(1, ["git", "first-attempt"])
    second = subprocess.CalledProcessError(1, ["git", "second-attempt"])
    failures = [first, second]
    seen = []

    def fail(slot, *_args):
        seen.append(slot.exists())
        slot.mkdir(exist_ok=True)
        raise failures.pop(0)

    monkeypatch.setattr(impact, "_sync_once", fail)
    with pytest.raises(subprocess.CalledProcessError) as caught:
        impact.sync(slot, tmp_path, [], [], {})
    assert caught.value is second
    assert caught.value.__cause__ is first
    assert seen == [False, False], "the slot a failed attempt built is discarded before the retry"


@pytest.mark.pure
def test_a_changed_checkout_aborts_sync_without_a_retry(tmp_path, monkeypatch):
    # SnapshotChanged is no corruption, so the wrapper must not discard-and-retry it: exactly one
    # attempt, and the same exception object propagates. Raised at the _sync_once seam, where the
    # retry decision is made; the existing checkout-changed test patches sync itself and passes either way.
    changed = impact.SnapshotChanged("checkout changed while preparing the test clone")
    attempts = []

    def fail(*args):
        attempts.append(args[0])
        raise changed

    monkeypatch.setattr(impact, "_sync_once", fail)
    with pytest.raises(impact.SnapshotChanged) as caught:
        impact.sync(tmp_path / "0", tmp_path, [], [], {})
    assert caught.value is changed
    assert len(attempts) == 1


def test_a_run_uses_another_slot_when_slot_zero_is_held_elsewhere(repo, capsys):
    # The push gate's catch-up and a manual run in one checkout used to serialise on one run-wide
    # lock; now each worker holds only its slot's lock, so this run allocates around a held zero.
    slots = slot_dir(repo)
    slots.mkdir(parents=True, exist_ok=True)
    with (slots / "0.lock").open("w") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        assert ran(capsys, "run", "checks/greet.check")[:2] == (0, ["pass checks/greet.check"])
    assert (slots / "1").is_dir() and not (slots / "0").exists()


@pytest.mark.pure
def test_slot_allocation_probes_lowest_free_and_refuses_past_its_bound(tmp_path):
    slots = tmp_path / "slots"
    slots.mkdir()
    held = {}
    try:
        for expected in range(3):
            number, held[number] = impact.acquire_slot(slots)
            assert number == expected
        held.pop(0).close()  # a released number is the lowest free one again
        number, held[number] = impact.acquire_slot(slots)
        assert number == 0
        while len(held) < impact.SLOTS:
            number, held[number] = impact.acquire_slot(slots)
        with pytest.raises(RuntimeError, match=f"all {impact.SLOTS} slots"):
            impact.acquire_slot(slots)
    finally:
        for handle in held.values():
            handle.close()


def test_a_reported_path_tracks_missing_files_and_mode_only_changes(repo, capsys):
    (repo / "test-impact.toml").write_text(
        '[[unit]]\nname = "mode"\nrun = "echo data/optional >> $TEST_IMPACT_READS; test ! -x data/optional"\n'
    )
    assert ran(capsys)[:2] == (0, ["pass mode"])
    path = repo / "data/optional"
    path.write_text("data\n")
    git(repo, "add", "data/optional")
    git(repo, "commit", "-qm", "optional file")
    assert ran(capsys)[:2] == (0, ["pass mode"])
    path.chmod(0o755)
    assert ran(capsys)[:2] == (1, ["fail mode"])
    assert ran(capsys, "run", "--all")[:2] == (1, ["fail mode"])


def test_a_declared_absent_input_is_rechecked_after_it_is_added(repo, capsys):
    (repo / "test-impact.toml").write_text(
        '[inputs]\nprobe = ["data/optional"]\n[[unit]]\nname = "probe"\nrun = "test ! -e data/optional"\n'
    )
    assert ran(capsys)[:2] == (0, ["pass probe"])
    (repo / "data/optional").write_text("unexpected\n")
    assert ran(capsys)[:2] == (1, ["fail probe"])


def test_each_run_of_a_unit_gets_a_directory_of_its_own_in_its_command_and_its_environment(repo, capsys):
    (repo / "test-impact.toml").write_text('[env]\nOUT = "{scratch}/out"\n[[unit]]\nname = "scratch"\n'
                                           'run = "test -d {scratch} && test ! -e $OUT && touch $OUT"\n')
    assert ran(capsys)[:2] == (0, ["pass scratch"])
    assert ran(capsys, "run", "--all")[:2] == (0, ["pass scratch"]), "the second run starts with an empty directory again"


def test_a_process_a_unit_leaves_writing_in_its_directory_does_not_break_the_run(repo, tmp_path, capsys):
    # Overlapping runs slow a unit's leftovers (a server, a .pyc under PYTHONPYCACHEPREFIX) enough that they
    # still write in {scratch} after the shell ends, and the cleanup's rmdir met a refilled directory.
    writer = tmp_path / "writer.py"
    writer.write_text("import sys, time\n"
                      "i, end = 0, time.monotonic() + 1.5\n"
                      "while time.monotonic() < end:\n"
                      "    try:\n"
                      "        open(f'{sys.argv[1]}/{i}', 'w').close()\n"
                      "    except OSError:\n"
                      "        break\n"
                      "    i += 1\n")
    (repo / "test-impact.toml").write_text(
        f'[[unit]]\nname = "leaves"\nrun = "mkdir {{scratch}}/w && python3 {writer} {{scratch}}/w >/dev/null 2>&1 & '
        f'while [ ! -e {{scratch}}/w/100 ]; do sleep 0.01; done"\n')
    assert ran(capsys)[:2] == (0, ["pass leaves"])


def test_a_directory_a_unit_leaves_without_write_permission_does_not_break_the_run(repo, capsys):
    (repo / "test-impact.toml").write_text(
        '[[unit]]\nname = "locked"\nrun = "mkdir {scratch}/ro && touch {scratch}/ro/f && chmod 555 {scratch}/ro"\n')
    assert ran(capsys)[:2] == (0, ["pass locked"])


def test_all_runs_every_unit_and_a_name_runs_that_one(seeded, capsys):
    ran(capsys)
    assert len(ran(capsys, "run", "--all")[1]) == 5
    assert ran(capsys, "run", "--all", "checks/sum.check")[:2] == (0, ["pass checks/sum.check"])
    assert impact.main(["run", "no/such.check"]) == 2


@pytest.mark.slow
def test_concurrent_writers_keep_both_passing_records(repo, monkeypatch):
    first, second = impact.Store(repo, {}), impact.Store(repo, {})
    first_read = Event()
    second_saved = Event()
    read = first.records

    def hold_after_read(name, command):
        records = read(name, command)
        first_read.set()
        second_saved.wait(timeout=2)
        return records

    monkeypatch.setattr(first, "records", hold_after_read)
    before = impact.state({"src/greet.sh": "before"})
    after = impact.state({"src/greet.sh": "after"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        earlier = pool.submit(first.add, "unit", "test", {"src/greet.sh": "before"}, 0, before)
        assert first_read.wait(timeout=5)
        later = pool.submit(second.add, "unit", "test", {"src/greet.sh": "after"}, 0, after)
        try:
            later.result(timeout=5)
        finally:
            second_saved.set()
        earlier.result(timeout=5)

    records = second.records("unit", "test")
    assert impact.stale(records, before, second) is None
    assert impact.stale(records, after, second) is None


def test_noatime_checkout_uses_an_isolated_state_store(repo, tmp_path, monkeypatch):
    common = (repo / ".git").resolve()
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(impact, "times_move", lambda folder: Path(folder).resolve() != common)
    store = impact.Store(repo, {})
    assert store.dir.is_relative_to(tmp_path / "state")
    assert store.dir == impact.Store(repo, {}).dir
    assert store.kept == store.dir


def test_the_clone_a_unit_runs_in_has_the_uncommitted_files_committed(seeded, capsys):
    (seeded / "data/two.txt").write_text("2\n")
    (seeded / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    (seeded / "checks/head.check").write_text('[ -z "$(git status --porcelain)" ] && [ "$(git show HEAD:data/two.txt)" = 2 ] '
                                            '&& git show HEAD:src/sum.sh | grep -q "+ 0"\n')
    status, units, _ = ran(capsys)
    assert status == 0 and "pass checks/head.check" in units
    (seeded / "data/two.txt").unlink()
    (seeded / "checks/head.check").write_text('[ -z "$(git status --porcelain)" ] && ! git cat-file -e HEAD:data/two.txt 2>/dev/null\n')
    status, units, _ = ran(capsys)
    assert status == 0 and "pass checks/head.check" in units, "the file left the checkout, so it left the clone's commit"


TOOL = f"{sys.executable} -B {HERE / 'impact.py'}"


def test_a_copy_of_the_checkout_is_no_read_and_what_is_read_in_the_copy_is(seeded, capsys):
    # touch -r puts the append's mtime exactly on the commit second, as a one-second store would: the
    # mtime alone then cannot tell the appended file from an untouched one.
    (seeded / "checks/copy.check").write_text(
        f'c=$(mktemp -d) && {TOOL} copy "$c/copy" && . "$c/copy/src/sum.sh" && [ "$(total 2 3)" = 5 ] && '
        f'echo 2 >> "$c/copy/data/one.txt" && touch -r "$c/copy/src/greet.sh" "$c/copy/data/one.txt" && {TOOL} reads "$c/copy"\n'
        's=$?; rm -rf "$c"; exit $s\n')
    assert ran(capsys)[0] == 0
    assert impact.main(["inputs", "checks/copy.check"]) == 0
    read = set(capsys.readouterr().out.split())
    # data/one.txt: what the test wrote there came from the file, in a way no access time shows. Not an exact
    # list: under load macOS moves the time of a directory of the copy later than the wait for it.
    assert {"checks/copy.check", "data/one.txt", "src/sum.sh"} <= read and "src/greet.sh" not in read
    (seeded / "src/greet.sh").write_text('greet() { echo "hello $1"; }  # same output\n')
    assert "pass checks/copy.check" not in ran(capsys)[1]
    (seeded / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    assert ran(capsys)[:2] == (0, ["pass checks/copy.check", "pass checks/sum.check"])


def test_outside_a_run_a_copy_holds_the_files_as_they_are_on_disk(repo, tmp_path, capsys):
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "ignored.txt").write_text("ignored\n")
    (repo / "data/two.txt").write_text("2\n")
    (repo / "src/sum.sh").write_text("edited\n")
    (repo / "data/one.txt").unlink()
    (repo / "link").symlink_to("src/sum.sh")
    assert impact.main(["copy", str(tmp_path / "copy")]) == 0
    held = sorted(str(path.relative_to(tmp_path / "copy")) for path in (tmp_path / "copy").rglob("*") if not path.is_dir())
    assert held == sorted([".gitignore", "link", "data/two.txt", *(set(FILES) - {"data/one.txt"})])
    assert ((tmp_path / "copy/src/sum.sh").read_text(), (tmp_path / "copy/link").is_symlink()) == ("edited\n", True)
    assert impact.main(["reads", str(tmp_path / "copy")]) == 0
    assert capsys.readouterr().out == ""
    with pytest.raises(SystemExit):  # not a run of every stale unit
        impact.main(["copy"])


def test_an_untracked_nested_checkout_is_no_file_of_the_checkout(repo, tmp_path, capsys):
    # git lists a nested repo as one directory entry. Reading it as a file raised IsADirectoryError in
    # `blobs` (so `stale` and `run` died) and copy2 failed in `copy`.
    nested = repo / "vendor/dep"
    nested.mkdir(parents=True)
    (nested / "lib.sh").write_text("echo dep\n")
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(nested)], check=True)
    git(nested, "add", "-A")
    git(nested, "commit", "-q", "-m", "dep")

    assert "vendor/dep" not in {name.rstrip("/") for name in impact.listed(repo)}
    assert not any(name.startswith("vendor/dep") for name in impact.blobs(repo))
    assert impact.main(["stale"]) == 0
    capsys.readouterr()
    assert impact.main(["copy", str(tmp_path / "copy")]) == 0
    assert not (tmp_path / "copy/vendor").exists()


def test_prove_fails_a_unit_that_needs_a_file_its_run_was_not_seen_to_read(seeded, capsys):
    # The committed text, never the file: no access time moves, so the record does not list src/greet.sh.
    (seeded / "checks/blind.check").write_text("git show HEAD:src/greet.sh | grep -q hello\n")
    ran(capsys)
    status = impact.main(["prove"])
    lines = capsys.readouterr().out.splitlines()
    assert status == 1 and lines[-1].startswith("test-impact: 5 proved, 1 not")
    assert sorted(" ".join(line.split()[:2]) for line in lines if line.startswith(("proved ", "unproved "))) == [
        "proved checks/count.check", "proved checks/greet.check", "proved checks/sum.check", "proved checks/told.check",
        "proved names", "unproved checks/blind.check"]
    assert len(ran(capsys, "run", "--all")[1]) == 6 and ran(capsys, "run", "--all")[0] == 0, "the clones hold the real files again"
    (seeded / "src/sum.sh").write_text("total() { echo 5; }\n")
    assert impact.main(["prove", "checks/sum.check"]) == 1
    assert capsys.readouterr().out.splitlines()[0] == "stale checks/sum.check: run it first"


def test_prove_fails_a_unit_that_reads_a_file_its_record_lacks_even_when_it_passes(seeded, tmp_path, capsys):
    # A unit that does not read the same files on every run: its record is of one run, and misses an input.
    later = tmp_path / "a-later-run"
    (seeded / "checks/varies.check").write_text(f"[ ! -e {later} ] || cat src/greet.sh >/dev/null\n")
    ran(capsys)
    later.touch()
    assert impact.main(["prove", "checks/varies.check"]) == 1
    assert "unproved checks/varies.check (exit 0, read what its record does not list: src/greet.sh)" in capsys.readouterr().out


def test_what_a_unit_leaves_in_its_clone_is_gone_before_the_next_unit_unless_the_config_keeps_it(repo, capsys):
    # An ignored file is what a cache is: a .pyc left by one unit would answer the next one's import unread.
    (repo / ".gitignore").write_text("*.cache\nkept/\n")
    (repo / "test-impact.toml").write_text('jobs = 1\nkeep = ["kept"]\n[[unit]]\nname = "leaves"\n'
                                           'run = "touch left.cache src/left.cache && mkdir -p kept && touch kept/venv"\n'
                                           '[[unit]]\nname = "looks"\nrun = "test ! -e left.cache -a ! -e src/left.cache -a -e kept/venv"\n')
    assert ran(capsys)[:2] == (0, ["pass leaves", "pass looks"])
    # A unit that changed a file of the checkout: the next one gets the file as it was.
    (repo / "test-impact.toml").write_text('jobs = 1\n[[unit]]\nname = "edits"\nrun = "echo changed > data/one.txt"\n'
                                           '[[unit]]\nname = "reads"\nrun = "test $(cat data/one.txt) = 1"\n')
    assert ran(capsys)[:2] == (0, ["pass edits", "pass reads"])


def test_a_change_to_what_a_trace_can_see_reruns_every_unit(seeded, capsys):
    # A record made with a cache still on may lack the file the cache answered for.
    ran(capsys)
    (seeded / "test-impact.toml").write_text(FILES["test-impact.toml"] + '[env]\nPYTHONPYCACHEPREFIX = "{scratch}/pyc"\n')
    assert len(ran(capsys)[1]) == 5
    (seeded / "test-impact.toml").write_text('keep = [".venv"]\n' + FILES["test-impact.toml"] + '[env]\nPYTHONPYCACHEPREFIX = "{scratch}/pyc"\n')
    assert len(ran(capsys)[1]) == 5
    assert ran(capsys)[:2] == (0, [])


NESTED = ('jobs = 2\n[[unit]]\nname = "suite"\nrun = "%s run --inside suite"\n'
          '[[unit]]\ninside = "suite"\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n') % TOOL


def inside(capsys: pytest.CaptureFixture[str], *argv: str) -> list[str]:
    assert impact.main([*argv, "--inside", "suite"]) == 0
    return capsys.readouterr().out.splitlines()


def test_a_unit_that_runs_units_of_its_own_reruns_only_the_stale_ones_and_has_all_their_inputs(repo, capsys):
    # A suite that runs elsewhere (a container) as one unit here: its files are units where it runs.
    (repo / "test-impact.toml").write_text(NESTED)
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert impact.main(["inputs", "suite"]) == 0
    assert {"src/greet.sh", "src/sum.sh", "data/", "checks/sum.check"} <= set(capsys.readouterr().out.split())
    assert inside(capsys, "stale") == [], "the units inside were recorded where the unit here can see them"
    (repo / "data/one.txt").write_text("changed, and no unit inside reads it\n")
    assert ran(capsys)[:2] == (0, [])
    (repo / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    assert inside(capsys, "stale") == ["checks/sum.check: src/sum.sh"]
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert inside(capsys, "stale") == []
    log = next(path for path in (repo / ".git/test-impact/logs").iterdir())
    assert [line.split()[:2] for line in log.read_text().splitlines() if line.startswith("pass ")] == [["pass", "checks/sum.check"]]


def test_a_unit_inside_that_fails_fails_the_unit_that_runs_it(repo, capsys):
    (repo / "test-impact.toml").write_text(NESTED)
    (repo / "src/greet.sh").write_text('greet() { echo "hi $1"; }\n')
    status, units, _ = ran(capsys)  # the lines of the units inside are in the log's tail, which a failure prints
    assert status == 1 and "fail suite" in units and "pass suite" not in units
    assert inside(capsys, "stale") == ["checks/greet.check: no passing run recorded"]


def test_a_missing_nested_record_makes_its_parent_stale(repo, capsys):
    (repo / "test-impact.toml").write_text(NESTED)
    git(repo, "commit", "-qam", "nested units")
    assert ran(capsys)[:2] == (0, ["pass suite"])
    config = impact.tomllib.loads(NESTED)
    store = impact.Store(repo, config)
    check = "checks/count.check"
    store.path(check, impact.units(config, impact.listed(repo), "suite")[check]).unlink()
    assert impact.stale_units(repo) == {"suite": [f"nested unit {check}: no passing run recorded"]}
    assert impact.main(["radius", "--base", "HEAD"]) == 0
    assert "inside suite: 0 affected, 1 without baseline evidence" in capsys.readouterr().out
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert impact.stale_units(repo) == {}


def test_prove_reaches_the_units_inside(repo, capsys):
    (repo / "test-impact.toml").write_text(NESTED)
    (repo / "checks/blind.check").write_text("git show HEAD:src/greet.sh | grep -q hello\n")
    (repo / "checks/greet.check").unlink()  # or src/greet.sh is an input of the suite, and stays as it is
    assert ran(capsys)[:2] == (0, ["pass suite"])
    assert impact.main(["prove"]) == 1
    assert capsys.readouterr().out.splitlines()[0].startswith("unproved suite (exit 1")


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
    assert [line.split()[1] for line in capsys.readouterr().out.splitlines()[:2]] == ["z", "a"]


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


def bare_value(root: Path) -> tuple[str, str]:
    config = subprocess.run(["git", "-C", str(root), "config", "--bool", "core.bare"],
                            capture_output=True, text=True, check=True).stdout.strip()
    is_bare = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-bare-repository"],
                             capture_output=True, text=True, check=True).stdout.strip()
    return config, is_bare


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
