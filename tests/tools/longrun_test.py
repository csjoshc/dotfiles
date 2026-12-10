import os

# ruff: noqa: F401, F811 - fixtures are imported for pytest to discover, and a test may shadow one
import re
import shlex
import signal
import subprocess
import time
import uuid
from pathlib import Path

import pytest

# Real git, pytest and background processes: seconds a test, so --fast leaves them out.
pytestmark = pytest.mark.slow

SCRIPT = Path(__file__).resolve().parents[2] / "lib/tools/longrun.sh"  # link-ok: base package owns the repository tooling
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


def test_state_survives_committing_the_tested_content(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([*GIT, "-C", str(repo), "init", "-q"], check=True)
    (repo / "a.txt").write_text("one\n")
    subprocess.run([*GIT, "-C", str(repo), "add", "a.txt"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "base"], check=True)
    (repo / "a.txt").write_text("two\n")
    (repo / "new.txt").write_text("untracked\n")
    tested = longrun("state", cwd=repo).stdout

    subprocess.run([*GIT, "-C", str(repo), "add", "-A"], check=True)
    subprocess.run([*GIT, "-C", str(repo), "commit", "-q", "-m", "tested"], check=True)

    tree = subprocess.run([*GIT, "-C", str(repo), "rev-parse", "HEAD^{tree}"], capture_output=True, text=True).stdout
    assert longrun("state", cwd=repo).stdout == tested == f"state={tree}"


def test_wait_max_on_a_running_job_exits_75_and_leaves_it_running(jobs, tmp_path):
    release = tmp_path / "release"
    log, _ = jobs("held", HOLD, tmp_path / "logs", RELEASE=str(release), CODE="0")

    w = longrun("wait", log, "--max", "1")

    assert w.returncode == 75
    assert re.search(r"held running \S+", w.stdout) and log in w.stdout, w.stdout
    assert alive(job_pid(log))
    release.touch()
    assert longrun("wait", log, "--max", "0").returncode == 0


def test_wait_reports_a_dead_job_while_its_pid_is_still_a_zombie(tmp_path):
    log = tmp_path / "interrupted.log"
    log.write_text("state=test\n")
    with subprocess.Popen(["true"]) as child:
        for _ in range(50):
            words = subprocess.check_output(
                ["ps", "-o", "stat=", "-o", "lstart=", "-p", str(child.pid)], text=True, timeout=3
            ).split()
            if words[0].startswith("Z"):
                break
            time.sleep(0.02)
        assert words[0].startswith("Z"), words
        Path(f"{log}.pid").write_text(f"{child.pid} 1 interrupted {' '.join(words[1:])}\n")

        waited = longrun("wait", str(log), "--max", "1")

        assert waited.returncode == 1 and "exit=died" in waited.stdout, waited
        assert not Path(f"{log}.exit").exists()


def test_wait_watches_the_checks_group_after_its_leader_dies(jobs, tmp_path):
    release = tmp_path / "release"
    log, _ = jobs("orphaned", HOLD, tmp_path / "logs", RELEASE=str(release))
    for _ in range(50):
        if "\nheld\n" in Path(log).read_text():
            break
        time.sleep(0.02)
    assert "\nheld\n" in Path(log).read_text()
    os.kill(job_pid(log), signal.SIGKILL)

    assert longrun("wait", log, "--max", "1").returncode == 75
    assert log in longrun("status", "--dir", str(tmp_path / "logs")).stdout
    stopped = longrun("stop", log)
    assert stopped.returncode == 2 and "the leader is gone" in stopped.stderr, stopped
    release.touch()
    waited = longrun("wait", log, "--max", "5")
    assert waited.returncode == 1 and "exit=died" in waited.stdout, waited
    assert not Path(f"{log}.exit").exists()


def test_interrupted_start_does_not_run_the_unpublished_job(tmp_path, monkeypatch):
    ps = tmp_path / "ps"
    ps.write_text('#!/bin/sh\nfor last do :; done\nprintf "%s\\n" "$last" >"$PUBLISHING"\n'
                  'while [ ! -e "$RELEASE" ]; do sleep .02; done\n')
    ps.chmod(0o755)
    publishing, release, ran = (tmp_path / name for name in ("publishing", "release", "ran"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}",
           "PUBLISHING": str(publishing), "RELEASE": str(release)}
    argv = [BASH, str(SCRIPT), "start", "interrupted", "--dir", str(tmp_path / "logs"), "--", "touch", str(ran)]
    with subprocess.Popen(argv, cwd=tmp_path, env=env) as launcher:
        try:
            for _ in range(100):
                if publishing.exists() and publishing.read_text().strip():
                    break
                time.sleep(.02)
            leader = publishing.read_text().strip()
            launcher.kill()
            launcher.wait(timeout=5)
        finally:
            release.touch()
    for _ in range(100):
        state = subprocess.run(["ps", "-o", "stat=", "-p", leader], capture_output=True, text=True, timeout=3)
        if not state.stdout.strip() or state.stdout.strip().startswith("Z"):
            break
        time.sleep(.02)
    assert not state.stdout.strip() or state.stdout.strip().startswith("Z")
    assert not ran.exists()
    assert not list((tmp_path / "logs").glob("*.pid"))


def test_jobs_with_the_same_command_in_different_dirs_never_see_each_other(jobs, tmp_path):
    rel_a, rel_b = tmp_path / "release-a", tmp_path / "release-b"
    log_a, _ = jobs("suite", HOLD, tmp_path / "a", RELEASE=str(rel_a), CODE="0")
    log_b, _ = jobs("suite", HOLD, tmp_path / "b", RELEASE=str(rel_b), CODE="4")

    status_a = longrun("status", "--dir", str(tmp_path / "a")).stdout
    assert log_a in status_a and log_b not in status_a

    rel_a.touch()
    assert longrun("wait", log_a, "--max", "0").returncode == 0
    assert longrun("wait", log_b, "--max", "1").returncode == 75
    assert log_b in longrun("status", "--dir", str(tmp_path / "b")).stdout
    assert log_b not in longrun("status", "--dir", str(tmp_path / "a")).stdout
    rel_b.touch()
    assert longrun("wait", log_b, "--max", "0").returncode == 1


def test_status_reports_load_against_cpu_count(tmp_path):
    out = longrun("status", "--dir", str(tmp_path)).stdout
    assert re.match(r"load [0-9.]+ on \d+ cpus", out), out


def cpu_count():
    out = subprocess.run(["getconf", "_NPROCESSORS_ONLN"], capture_output=True, text=True, timeout=10).stdout.strip()
    return int(out) if out.isdigit() else os.cpu_count() or 1


def rigged_start(tmp_path, load, *, override=False, name="strict"):
    """A start under a rigged 1-minute load (LONG_RUNNING_LOADAVG), holding the strict token."""
    env = {k: v for k, v in os.environ.items()
           if k not in ("LONG_RUNNING_STRICT_LOAD_OK", "LONG_RUNNING_LOADAVG", "DT_FULL_SUITE_OK")}
    env.update({"LONG_RUNNING_LOADAVG": str(load), "DT_FULL_SUITE_OK": "1",
                "XDG_STATE_HOME": str(tmp_path / "state")})
    if override:
        env["LONG_RUNNING_STRICT_LOAD_OK"] = "1"
    return longrun("start", name, "--dir", str(tmp_path / "logs"), "--", "true", env=env, cwd=tmp_path)


def started_log(result):
    m = re.search(r"log=(\S+)", result.stdout)
    assert m, result.stdout
    return m.group(1)


def test_strict_load_gate_refuses_over_threshold(tmp_path):
    r = rigged_start(tmp_path, 2 * cpu_count() + 1)

    assert r.returncode == 2, r.stdout + r.stderr
    assert "load" in r.stderr and "LONG_RUNNING_STRICT_LOAD_OK" in r.stderr, r.stderr
    assert not list((tmp_path / "logs").glob("strict-*.log")), "a refused start created a job log"


def test_strict_load_gate_override_allows(tmp_path):
    refused = rigged_start(tmp_path, 2 * cpu_count() + 1)
    assert refused.returncode == 2, refused.stdout + refused.stderr
    r = rigged_start(tmp_path, 2 * cpu_count() + 1, override=True)

    assert r.returncode == 0, r.stderr
    assert "started strict" in r.stdout, r.stdout
    log = started_log(r)
    assert longrun("wait", log, "--max", "10").returncode == 0


def test_strict_load_gate_allows_under_threshold(tmp_path):
    # red-first: exempt allow direction passes at base by construction; the refusal half is
    # pinned by test_strict_load_gate_refuses_over_threshold.
    # Rigged at exactly 2x CPUs: the gate refuses only load that exceeds the threshold.
    r = rigged_start(tmp_path, f"{2 * cpu_count()}.0")

    assert r.returncode == 0, r.stderr
    assert "started strict" in r.stdout, r.stdout
    log = started_log(r)
    assert longrun("wait", log, "--max", "10").returncode == 0


def test_strict_load_gate_leaves_other_starts_alone(tmp_path):
    # red-first: exempt preservation passes at base by construction; this pins the gate's
    # scope (strict starts only) so widening it to every start fails here on purpose.
    r = rigged_start(tmp_path, 4 * cpu_count(), name="quick")

    assert r.returncode == 0, r.stderr
    assert "started quick" in r.stdout, r.stdout
    log = started_log(r)
    assert longrun("wait", log, "--max", "10").returncode == 0


def test_strict_load_gate_refuses_while_catch_up_runs(jobs, tmp_path):
    # A catch-up is an `impact` job still running in this log dir; load is rigged low,
    # so only the catch-up can refuse the strict start.
    logs = tmp_path / "logs"
    release = tmp_path / "release"
    catch_up, _ = jobs("impact", HOLD, logs, RELEASE=str(release))
    assert wait_until(lambda: ran(catch_up))

    refused = rigged_start(tmp_path, "0")
    assert refused.returncode == 2, refused.stdout + refused.stderr
    assert "catch-up" in refused.stderr and catch_up in refused.stderr, refused.stderr

    allowed = rigged_start(tmp_path, "0", override=True)
    assert allowed.returncode == 0, allowed.stderr
    log = started_log(allowed)
    assert longrun("wait", log, "--max", "10").returncode == 0

    release.touch()
    assert longrun("wait", catch_up, "--max", "10").returncode == 0


def test_eta_appears_after_one_recorded_run(jobs, tmp_path):
    logs = tmp_path / "logs"
    first, out = jobs("quick", ["true"], logs)
    assert "eta=unknown" in out
    assert longrun("wait", first, "--max", "0").returncode == 0
    assert (tmp_path / "state" / "longrun" / "quick.tsv").exists()

    _, out = jobs("quick", ["true"], logs)
    assert re.search(r"eta=~\d+s", out), out


def test_eta_is_the_median_of_the_last_five_runs(jobs, tmp_path):
    hist = tmp_path / "state" / "longrun"
    hist.mkdir(parents=True)
    # Last five: 30 240 300 600 3000, median 300 s. All seven would give 240 s and a mean 834 s.
    rows = [10, 20, 30, 240, 300, 600, 3000]
    (hist / "slow.tsv").write_text("".join(f"{1700000000 + i}\t{s}\t0\n" for i, s in enumerate(rows)))

    _, out = jobs("slow", ["true"], tmp_path / "logs")

    assert re.search(r"eta=~5m\b", out), out


def test_stop_kills_its_job_group_and_spares_an_identical_command(jobs, tmp_path):
    cmd = ["sh", "-c", "sleep 300 & echo child=$!; wait"]
    outsider = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, start_new_session=True)
    try:
        log, _ = jobs("victim", cmd, tmp_path / "logs")
        deadline = time.monotonic() + 5
        while not (m := re.search(r"child=(\d+)", Path(log).read_text())) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert m, Path(log).read_text()
        child = int(m.group(1))
        leader = job_pid(log)

        s = longrun("stop", log)

        assert s.returncode == 0, s.stderr
        assert gone_within(leader) and gone_within(child)
        assert outsider.poll() is None
        assert longrun("wait", log, "--max", "0").returncode == 1
    finally:
        os.killpg(outsider.pid, signal.SIGKILL)
        outsider.wait()


def test_a_reused_pid_is_never_trusted(jobs, tmp_path):
    """A job killed before it writes .exit leaves a .pid whose pid can later belong to a stranger."""
    logs = tmp_path / "logs"
    log, _ = jobs("crashed", HOLD, logs, RELEASE=str(tmp_path / "never"))
    leader, t0, name, _ = Path(f"{log}.pid").read_text().split(" ", 3)
    os.killpg(int(leader), signal.SIGKILL)
    assert gone_within(int(leader))
    stranger = subprocess.Popen(["sleep", "300"], start_new_session=True)
    try:
        # Real reuse comes long after the job started; ps start times only resolve to the second.
        Path(f"{log}.pid").write_text(f"{stranger.pid} {t0} {name} Mon Jan 1 00:00:00 2001\n")

        assert longrun("stop", log).returncode == 0
        assert longrun("wait", log, "--max", "0").returncode == 1
        assert log not in longrun("status", "--dir", str(logs)).stdout
        assert stranger.poll() is None
    finally:
        stranger.kill()
        stranger.wait()


def test_state_outside_a_repo_never_matches_another(tmp_path):
    assert longrun("state", cwd=tmp_path).stdout != longrun("state", cwd=tmp_path).stdout


def test_state_leaves_the_object_store_alone(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run([*GIT, "-C", str(repo), "init", "-q"], check=True)
    (repo / "new.txt").write_text("never added\n")
    blob = subprocess.run([*GIT, "-C", str(repo), "hash-object", "new.txt"], capture_output=True, text=True).stdout

    longrun("state", cwd=repo)

    assert subprocess.run([*GIT, "-C", str(repo), "cat-file", "-e", blob.strip()]).returncode != 0


def test_status_skips_an_unreadable_pid_file(jobs, tmp_path):
    logs = tmp_path / "logs"
    release = tmp_path / "release"
    log, _ = jobs("held", HOLD, logs, RELEASE=str(release))
    (logs / "aaa-20260101-000000.log.pid").write_text("")

    s = longrun("status", "--dir", str(logs))

    assert s.returncode == 0 and log in s.stdout, s.stdout + s.stderr
    release.touch()


def test_the_next_hint_runs_as_printed_from_a_dir_with_spaces(jobs, tmp_path):
    r = longrun("start", "spaced", "--dir", str(tmp_path / "with space"), "--", "true", cwd=tmp_path)
    assert r.returncode == 0, r.stderr

    hint = shlex.split(r.stdout.split("next: ", 1)[1])

    assert hint[1] == "wait" and Path(hint[2]).exists(), hint
    assert subprocess.run(hint, capture_output=True, timeout=30).returncode == 0


def test_a_relative_dir_ignores_cdpath(jobs, tmp_path):
    (tmp_path / "elsewhere" / "logs").mkdir(parents=True)
    here = tmp_path / "here"
    here.mkdir()
    env = {**os.environ, "CDPATH": str(tmp_path / "elsewhere")}

    r = longrun("start", "rel", "--dir", "logs", "--", "true", env=env, cwd=here)

    assert r.returncode == 0, r.stderr
    assert list((here / "logs").glob("rel-*.log")) and not list((tmp_path / "elsewhere" / "logs").iterdir())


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


def test_serial_jobs_of_one_class_run_one_at_a_time_and_say_whom_they_wait_for(jobs, tmp_path, queue_class):
    rel_a, rel_b = tmp_path / "release-a", tmp_path / "release-b"
    log_a, out_a = jobs("strict", HOLD, tmp_path / "logs", "--serial", queue_class, RELEASE=str(rel_a))
    assert "in the " + queue_class + " queue" in out_a
    assert wait_until(lambda: ran(log_a))
    log_b, _ = jobs("strict", HOLD, tmp_path / "logs", "--serial", queue_class, RELEASE=str(rel_b))

    # The second job waits for the first and names it by its log, so a waiter can go and read it.
    assert wait_until(lambda: "waiting for the " + queue_class + " queue (held by strict in " in Path(log_b).read_text())
    assert f"log {log_a})" in Path(log_b).read_text()
    time.sleep(0.3)
    assert not ran(log_b), "the second job ran while the first held the queue"
    status = longrun("status", "--dir", str(tmp_path / "logs")).stdout
    assert f"queue {queue_class} slot 1: held by strict in " in status, status
    assert re.search(r"strict queued \S+ for the " + queue_class + " queue: strict in ", status), status

    rel_a.touch()
    assert longrun("wait", log_a, "--max", "0").returncode == 0
    assert wait_until(lambda: ran(log_b))
    rel_b.touch()
    w = longrun("wait", log_b, "--max", "0")
    assert w.returncode == 0
    assert re.search(r"^waited \d+s for the " + queue_class + " queue$", Path(log_b).read_text(), re.M)
    assert re.search(r"longrun: exit=0 after \S+ \(\S+ of it queued\)", Path(log_b).read_text())
    assert f"queue {queue_class} slot 1: free" in longrun("status", "--dir", str(tmp_path / "logs")).stdout


def test_one_slot_serves_waiters_in_arrival_order(jobs, tmp_path, queue_class) -> None:
    logdir = tmp_path / "logs"
    release = tmp_path / "release"
    arrivals = tmp_path / "arrivals"
    holder, _ = jobs("holder", HOLD, logdir, "--serial", f"{queue_class}:1", RELEASE=str(release))
    assert wait_until(lambda: ran(holder))

    waiters = []
    for number in ("one", "two", "three"):
        command = ["sh", "-c", 'printf "%s\n" "$1" >> "$2"', "sh", number, str(arrivals)]
        log, _ = jobs(number, command, logdir, "--serial", f"{queue_class}:1")
        assert wait_until(lambda log=log: f"waiting for the {queue_class} queue" in Path(log).read_text())
        waiters.append(log)
    assert not arrivals.exists()
    release.touch()
    for log in [holder, *waiters]:
        assert longrun("wait", log, "--max", "10").returncode == 0
    assert arrivals.read_text().splitlines() == ["one", "two", "three"]


def test_cancelled_waiter_never_runs_and_next_job_acquires_slot(jobs, tmp_path, queue_class) -> None:
    logdir = tmp_path / "logs"
    release = tmp_path / "release"
    holder, _ = jobs("holder", HOLD, logdir, "--serial", f"{queue_class}:1", RELEASE=str(release))
    assert wait_until(lambda: ran(holder))

    cancelled_output = tmp_path / "cancelled-ran"
    cancelled, _ = jobs("cancelled", ["touch", str(cancelled_output)], logdir, "--serial", f"{queue_class}:1")
    assert wait_until(lambda: f"waiting for the {queue_class} queue" in Path(cancelled).read_text())
    next_job, _ = jobs("next", ["true"], logdir, "--serial", f"{queue_class}:1")
    assert wait_until(lambda: f"waiting for the {queue_class} queue" in Path(next_job).read_text())

    assert longrun("stop", cancelled).returncode == 0
    release.touch()
    assert longrun("wait", holder, "--max", "10").returncode == 0
    assert longrun("wait", next_job, "--max", "10").returncode == 0
    assert not cancelled_output.exists()
    assert f"queue {queue_class} slot 1: free" in longrun("status", "--dir", str(logdir)).stdout


def test_job_keeps_slot_when_its_child_closes_descriptors(jobs, tmp_path, queue_class) -> None:
    logdir = tmp_path / "logs"
    release = tmp_path / "release"
    # Like sudo, the parent waits for a child launched without its inherited descriptors.
    wrapper = ["python3", "-c", "import subprocess, sys; subprocess.run(sys.argv[1:], close_fds=True, check=True)", *HOLD]
    holder, _ = jobs("holder", wrapper, logdir, "--serial", f"{queue_class}:1", RELEASE=str(release))
    assert wait_until(lambda: ran(holder))

    next_job, _ = jobs("next", ["true"], logdir, "--serial", f"{queue_class}:1")
    assert wait_until(lambda: f"waiting for the {queue_class} queue" in Path(next_job).read_text())
    release.touch()
    assert longrun("wait", holder, "--max", "10").returncode == 0
    assert longrun("wait", next_job, "--max", "10").returncode == 0


def test_a_class_two_wide_runs_two_jobs_and_queues_the_third(jobs, tmp_path, queue_class):
    rels = [tmp_path / f"release-{i}" for i in range(3)]
    logs = [jobs("strict", HOLD, tmp_path / "logs", "--serial", f"{queue_class}:2", RELEASE=str(rel))[0] for rel in rels]
    assert wait_until(lambda: ran(logs[0]) and ran(logs[1]))
    assert wait_until(lambda: "waiting for the " + queue_class + " queue (held by " in Path(logs[2]).read_text())
    time.sleep(0.3)
    assert not ran(logs[2])
    status = longrun("status", "--dir", str(tmp_path / "logs")).stdout
    assert status.count(f"queue {queue_class} slot ") == 2 and f"queue {queue_class} slot 2: held by" in status, status
    # Both holders are named, so the waiter knows what it is behind.
    assert Path(logs[2]).read_text().count(f"log {tmp_path}") == 2
    rels[1].touch()
    assert longrun("wait", logs[1], "--max", "0").returncode == 0
    assert wait_until(lambda: ran(logs[2]))
    for rel in (rels[0], rels[2]):
        rel.touch()
    assert all(longrun("wait", log, "--max", "0").returncode == 0 for log in logs)


def test_the_eta_history_counts_the_run_and_not_the_queue_wait(jobs, tmp_path, queue_class):
    rel_a = tmp_path / "release-a"
    log_a, _ = jobs("gated", HOLD, tmp_path / "logs", "--serial", queue_class, RELEASE=str(rel_a))
    assert wait_until(lambda: ran(log_a))
    started = time.monotonic()
    log_b, _ = jobs("gated", ["sh", "-c", "sleep 0.2"], tmp_path / "logs", "--serial", queue_class)
    assert wait_until(lambda: "waiting for the" in Path(log_b).read_text())
    time.sleep(3.5)
    rel_a.touch()
    assert longrun("wait", log_a, "--max", "0").returncode == 0
    assert longrun("wait", log_b, "--max", "0").returncode == 0
    total = time.monotonic() - started
    history = (tmp_path / "state/longrun/gated.tsv").read_text().splitlines()
    # Relative, not "<= 1 s": host load stretches the run itself. The queue wait must be missing.
    assert total - [int(line.split("\t")[1]) for line in history][-1] >= 2, history


def test_a_leaked_git_dir_does_not_steer_the_job(tmp_path):
    leaked = tmp_path / "g"
    leaked.mkdir()
    target = tmp_path / "x"
    target.mkdir()
    env = {**os.environ, **{name: str(leaked) for name in (
        "GIT_DIR", "GIT_WORK_TREE", "GIT_NAMESPACE", "GIT_INDEX_FILE",
        "GIT_OBJECT_DIRECTORY", "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR")}}
    r = longrun("start", "bareflip", "--dir", str(tmp_path / "logs"), "--",
                *GIT, "init", "-q", str(target), env=env, cwd=tmp_path)
    assert r.returncode == 0, r.stderr
    found = re.search(r"log=(\S+)", r.stdout)
    assert found, r.stdout
    log = found.group(1)
    assert longrun("wait", log, "--max", "0", env=env).returncode == 0
    assert (target / ".git" / "config").is_file()
    assert list(leaked.iterdir()) == []

