"""impact.py on a throwaway repo whose tests are plain `sh` files: what reruns after a change, and what does not."""

import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import impact  # noqa: E402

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


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    root = tmp_path / "repo"
    for name, text in FILES.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text)
    # No template: the machine's guard hooks have no place in a throwaway repo.
    subprocess.run(["git", "init", "-q", "--template=", "-b", "main", str(root)], check=True)
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "base")
    monkeypatch.chdir(root)
    return root


def ran(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, list[str], str]:
    """Exit status, the units that ran (sorted, with pass or fail), and the last line."""
    status = impact.main(list(argv) or ["run"])
    lines = capsys.readouterr().out.splitlines()
    return status, sorted(" ".join(line.split()[:2]) for line in lines if line.startswith(("pass ", "fail "))), lines[-1] if lines else ""


def test_a_second_run_with_nothing_changed_runs_nothing(repo, capsys):
    status, units, last = ran(capsys)
    assert (status, len(units)) == (0, 5) and last.startswith("test-impact: 5 passed, 0 failed, 0 unchanged")
    assert ran(capsys)[:2] == (0, [])
    assert capsys.readouterr().out == ""


def test_an_edit_reruns_only_the_units_that_read_the_file(repo, capsys):
    ran(capsys)
    (repo / "src/sum.sh").write_text("total() { echo $(( $1 + $2 + 0 )); }\n")
    assert ran(capsys)[:2] == (0, ["pass checks/sum.check"])
    (repo / "src/greet.sh").write_text('greet() { echo "hello $1"; }  # same output\n')
    # told.check never opens the file; it reports the read through $TEST_IMPACT_READS, as a container run does.
    assert ran(capsys)[:2] == (0, ["pass checks/greet.check", "pass checks/told.check"])


def test_a_failing_unit_fails_the_run_and_stays_stale_until_it_passes(repo, capsys):
    ran(capsys)
    (repo / "src/greet.sh").write_text('greet() { echo "hi $1"; }\n')
    status, units, last = ran(capsys)
    assert (status, units) == (1, ["fail checks/greet.check", "pass checks/told.check"])
    assert last.startswith("test-impact: 1 passed, 1 failed, 3 unchanged")
    assert ran(capsys)[:2] == (1, ["fail checks/greet.check"])
    (repo / "src/greet.sh").write_text(FILES["src/greet.sh"])
    assert ran(capsys)[:2] == (0, []), "the text it passed with is back, and that record is kept"


def test_a_new_file_reruns_a_unit_that_listed_its_directory_and_one_that_asked_git(repo, capsys):
    ran(capsys)
    (repo / "data/two.txt").write_text("2\n")
    assert ran(capsys)[:2] == (0, ["pass checks/count.check", "pass names"])
    (repo / "src/unused.sh").write_text(": nothing reads this\n")
    assert ran(capsys)[:2] == (0, ["pass names"])


def test_a_removed_file_reruns_every_unit_since_one_may_only_have_checked_that_it_exists(repo, capsys):
    (repo / "checks/exists.check").write_text("[ -e data/one.txt ]\n")
    ran(capsys)
    (repo / "data/one.txt").rename(repo / "data/uno.txt")
    status, units, _ = ran(capsys)
    assert status == 1 and "fail checks/exists.check" in units and len(units) == 6


def test_a_commit_is_judged_by_its_own_content_whatever_the_checkout_holds(repo, capsys):
    ran(capsys)
    base = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
    (repo / "src/sum.sh").write_text("total() { echo 5; }\n")
    git(repo, "commit", "-qam", "edit")
    (repo / "src/greet.sh").write_text("greet() { echo changed, not committed; }\n")
    assert impact.main(["stale", "--tree", base]) == 0
    assert capsys.readouterr().out == ""
    assert impact.main(["stale", "--tree", "HEAD"]) == 0
    assert capsys.readouterr().out == "checks/sum.check: src/sum.sh\n"
    assert sorted(impact.stale_units(repo, "HEAD") or {}) == ["checks/sum.check"]


def test_stale_and_why_name_the_input_that_changed_and_inputs_lists_what_a_unit_read(repo, capsys):
    ran(capsys)
    (repo / "src/sum.sh").write_text("total() { echo 5; }\n")
    assert impact.main(["stale"]) == 0
    assert capsys.readouterr().out == "checks/sum.check: src/sum.sh\n"
    assert impact.main(["why", "checks/sum.check"]) == 0
    assert capsys.readouterr().out == "checks/sum.check: src/sum.sh\n"
    assert impact.main(["inputs", "checks/greet.check"]) == 0
    assert capsys.readouterr().out == "checks/greet.check\nsrc/greet.sh\n"


def test_radius_counts_the_units_each_file_reruns(repo, capsys):
    ran(capsys)
    # Of 8 files: greet.sh is read by two units, sum.sh and each of the four checks by one, the other two by none.
    assert impact.main(["radius"]) == 0
    assert capsys.readouterr().out == "5 units; a change to one file reruns 0.9 of them on average (median 1)\n"
    (repo / "test-impact.toml").write_text('[[unit]]\nname = "one"\nrun = "cat src/greet.sh >/dev/null"\n')
    ran(capsys)
    assert impact.main(["radius"]) == 0
    assert capsys.readouterr().out.splitlines()[1:] == ["files that rerun more than half of the units:", "     1  src/greet.sh"]


def test_each_run_of_a_unit_gets_a_directory_of_its_own_in_its_command_and_its_environment(repo, capsys):
    (repo / "test-impact.toml").write_text('[env]\nOUT = "{scratch}/out"\n[[unit]]\nname = "scratch"\n'
                                           'run = "test -d {scratch} && test ! -e $OUT && touch $OUT"\n')
    assert ran(capsys)[:2] == (0, ["pass scratch"])
    assert ran(capsys, "run", "--all")[:2] == (0, ["pass scratch"]), "the second run starts with an empty directory again"


def test_all_runs_every_unit_and_a_name_runs_that_one(repo, capsys):
    ran(capsys)
    assert len(ran(capsys, "run", "--all")[1]) == 5
    assert ran(capsys, "run", "--all", "checks/sum.check")[:2] == (0, ["pass checks/sum.check"])
    assert impact.main(["run", "no/such.check"]) == 2


def test_a_folder_with_no_config_is_refused(tmp_path, monkeypatch, capsys):
    subprocess.run(["git", "init", "-q", "--template=", str(tmp_path)], check=True)
    monkeypatch.chdir(tmp_path)
    assert impact.main(["run"]) == 2
    assert "no test-impact.toml" in capsys.readouterr().err
