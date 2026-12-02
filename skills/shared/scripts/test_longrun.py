import os
import re
import signal
import subprocess
import time
import uuid
from pathlib import Path

import pytest

# Real git, pytest and background processes: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

SCRIPT = Path(__file__).with_name("longrun.sh")
# macOS ships bash 3.2 here; running it directly keeps the script honest about portability.
BASH = "/bin/bash"
GIT = ["git", "-c", "commit.gpgsign=false", "-c", "user.name=lr-test", "-c", "user.email=test@invalid"]
# Blocks until $RELEASE exists, then exits $CODE: the same argv in every test, so only env tells jobs apart.
HOLD = ["sh", "-c", 'echo held; while [ ! -e "$RELEASE" ]; do sleep 0.1; done; exit "${CODE:-0}"']


def longrun(*args, env=None, cwd=None):
    return subprocess.run([BASH, str(SCRIPT), *args], capture_output=True, text=True, timeout=30, env=env, cwd=cwd)


def alive(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone_within(pid, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(0.05)
    return False


def job_pid(log):
    return int(Path(f"{log}.pid").read_text().split()[0])


@pytest.fixture
def jobs(tmp_path, monkeypatch):
    """Starts jobs with history in a temp state dir; stops whatever a test leaves running."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    logs = []

    def start(name, cmd, logdir, *flags, **env):
        r = longrun("start", name, "--dir", str(logdir), *flags, "--", *cmd, env={**os.environ, **env}, cwd=tmp_path)
        assert r.returncode == 0, r.stderr
        m = re.search(r"log=(\S+)", r.stdout)
        assert m, r.stdout
        logs.append(m.group(1))
        return m.group(1), r.stdout

    yield start
    for log in logs:
        if not Path(f"{log}.exit").exists():
            try:
                os.killpg(job_pid(log), signal.SIGKILL)
            except (ProcessLookupError, FileNotFoundError, ValueError):
                pass


def test_wait_returns_the_commands_result_and_the_log_records_it(jobs, tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([*GIT, "-C", str(repo), "init", "-q"], check=True)
    r = longrun("start", "fails", "--dir", str(tmp_path / "logs"), "--", "sh", "-c", "echo boom; exit 3", cwd=repo)
    assert r.returncode == 0, r.stderr
    found = re.search(r"log=(\S+)", r.stdout)
    assert found, r.stdout
    log = found.group(1)
    assert re.match(r"longrun: started fails pid=\d+ log=\S+ eta=unknown; next: \S*/longrun.sh wait \S+$", r.stdout)

    w = longrun("wait", log, "--max", "0")

    assert w.returncode == 1
    assert "exit=3" in w.stdout and log in w.stdout and "boom" in w.stdout
    assert Path(f"{log}.exit").read_text().strip() == "3"
    lines = Path(log).read_text().splitlines()
    assert lines[0] == longrun("state", cwd=repo).stdout.strip()
    assert re.fullmatch(r"state=[0-9a-f]{40,}", lines[0])

    ok, _ = jobs("passes", ["true"], tmp_path / "logs")
    assert longrun("wait", ok, "--max", "0").returncode == 0


def test_state_changes_when_the_tree_changes(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([*GIT, "-C", str(repo), "init", "-q"], check=True)
    (repo / "a.txt").write_text("one\n")
    subprocess.run([*GIT, "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
    states = [longrun("state", cwd=repo).stdout]
    (repo / "a.txt").write_text("two\n")
    states.append(longrun("state", cwd=repo).stdout)
    (repo / "new.txt").write_text("untracked\n")
    states.append(longrun("state", cwd=repo).stdout)
    (repo / "new.txt").rename(repo / "renamed.txt")
    states.append(longrun("state", cwd=repo).stdout)
    assert len(set(states)) == 4, states


































@pytest.fixture
def queue_class():
    """A serial class of this test's own, so its lock never meets a real run's; the lock file is removed after."""
    name = f"test-{uuid.uuid4().hex[:12]}"
    yield name
    for slot in Path("/tmp").glob(f"longrun-{name}-{os.getuid()}.lock.*"):
        slot.unlink(missing_ok=True)


def wait_until(condition, seconds=5):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if condition():
            return True
        time.sleep(0.05)
    return False


def ran(log):
    """HOLD prints `held` on a line of its own once it runs; the log's command line also spells the word."""
    return re.search(r"^held$", Path(log).read_text(), re.M) is not None













