"""Support for the split test files: shared imports, fixtures and helpers."""

import contextlib
import fcntl
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parents[3] / "lib/tools"  # link-ok: base package owns the repository tooling

sys.path.insert(0, str(HERE))

import impact  # noqa: E402  # link-ok: base package owns the repository tooling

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

    def write_text(self, data: str, *args, **kwargs) -> int:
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

def records_of(repo: Path, name: str) -> list[dict]:
    config = impact.tomllib.loads((repo / "test-impact.toml").read_text())
    store = impact.Store(repo, config)
    return store.records(name, impact.units(config, impact.listed(repo))[name])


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

TOOL = f"{sys.executable} -B {HERE / 'impact.py'}"

NESTED = (f'jobs = 2\n[[unit]]\nname = "suite"\nrun = "{TOOL} run --inside suite"\n'
          '[[unit]]\ninside = "suite"\nfiles = ["checks/*.check"]\nrun = "sh {file}"\n')

def inside(capsys: pytest.CaptureFixture[str], *argv: str) -> list[str]:
    assert impact.main([*argv, "--inside", "suite"]) == 0
    return capsys.readouterr().out.splitlines()

def probe_double(monkeypatch: pytest.MonkeyPatch,
                 probes: dict[str, tuple[int, str]]) -> list[tuple[list[str], Path, float]]:
    """Rig impact._run_probe: probes maps 'docker info' / 'docker image' / 'uv sync' to (exit, stdout)."""
    calls: list[tuple[list[str], Path, float]] = []

    def fake(argv: list[str], cwd: Path, timeout: float = 15) -> subprocess.CompletedProcess[str]:
        calls.append((list(argv), Path(cwd), timeout))
        code, out = probes.get(" ".join(argv[:2]), (0, ""))
        return subprocess.CompletedProcess(argv, code, stdout=out, stderr="")

    monkeypatch.setattr(impact, "_run_probe", fake)
    return calls


LAUNCHER = ('[preflight]\ndocker_image = "dotfiles-test"\n'
            'docker_image_warm = "tests/container/run.sh true (builds the dotfiles-test image once)"\n'
            '[[unit]]\nname = "suite"\nrun = "true"\n'
            '[[unit]]\ninside = "suite"\nname = "in"\nrun = "true"\n')


def uv_fixture_repo(repo: Path) -> None:
    """pyproject and lockfile plus one unit whose command text carries `uv run` in a comment.

    Preflight keys on the command text, so that puts the unit under its uv probe while the
    fixture's own run stays a harmless `true`.
    """
    (repo / "pyproject.toml").write_text('[project]\nname = "fixture"\nversion = "0.1.0"\n')
    (repo / "uv.lock").write_text("# lock\n")
    (repo / "test-impact.toml").write_text('[[unit]]\nname = "uvunit"\nrun = "true # uv run"\n')


def bare_value(root: Path) -> tuple[str, str]:
    config = subprocess.run(["git", "-C", str(root), "config", "--bool", "core.bare"],
                            capture_output=True, text=True, check=True).stdout.strip()
    is_bare = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-bare-repository"],
                             capture_output=True, text=True, check=True).stdout.strip()
    return config, is_bare

def store_for(root: Path):
    config = impact.tomllib.loads((root / "test-impact.toml").read_text())
    return impact.Store(root, config)


def make_records(store, filename, count, prefix):
    """One record file with `count` records, newest first, each referencing its own name list."""
    names_dir = store.kept / "names"
    names_dir.mkdir(parents=True, exist_ok=True)
    records = []
    for index in range(count):
        (names_dir / f"{prefix}{index}").write_text(f"{prefix}{index}\n")
        records.append({"inputs": {}, "seconds": 0.1, "names": f"{prefix}{index}"})
    records_dir = store.kept / "records"
    records_dir.mkdir(parents=True, exist_ok=True)
    (records_dir / filename).write_text(json.dumps(records))
    return records


def addressed_name(store) -> str:
    """The record filename the fixture repo's `names` unit addresses."""
    return store.path("names", "git ls-files >/dev/null").name


def dead_pid() -> int:
    done = subprocess.Popen([sys.executable, "-c", "pass"])
    done.wait()
    return done.pid


def make_slot(root, number, pid, hold=False, size=None):
    slots = slot_dir(root)
    slots.mkdir(parents=True, exist_ok=True)
    clone = slots / str(number)
    clone.mkdir(parents=True, exist_ok=True)
    (clone / "clone.txt").write_text(f"slot {number}\n")
    lock = slots / f"{number}.lock"
    lock.write_text(f"{pid} {size}\n" if size is not None else f"{pid}\n")
    handle = None
    if hold:
        handle = lock.open("a+")
        fcntl.flock(handle, fcntl.LOCK_EX)
    return clone, lock, handle
