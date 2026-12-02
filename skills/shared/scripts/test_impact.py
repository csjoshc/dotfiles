"""impact.py on a throwaway repo whose tests are plain `sh` files: what reruns after a change, and what does not."""

import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import impact  # noqa: E402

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
        entry.rename(slots / hashlib.blake2b(str(root.resolve()).encode(), digest_size=6).hexdigest())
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


def test_a_mode_only_change_invalidates_a_passing_record(seeded, capsys):
    # Same bytes, a different file: a merge candidate that chmods an input must rerun its readers.
    assert impact.stale_units(seeded) == {}
    check = seeded / "checks/greet.check"
    check.chmod(check.stat().st_mode | 0o111)
    assert "checks/greet.check" in (impact.stale_units(seeded) or {})




































TOOL = f"{sys.executable} -B {HERE / 'impact.py'}"
















NESTED = ('jobs = 2\n[[unit]]\nname = "suite"\nrun = "%s run --inside suite"\n'
          '[[unit]]\ninside = "suite"\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n') % TOOL


def inside(capsys: pytest.CaptureFixture[str], *argv: str) -> list[str]:
    assert impact.main([*argv, "--inside", "suite"]) == 0
    return capsys.readouterr().out.splitlines()


















