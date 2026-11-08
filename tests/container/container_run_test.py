"""tests/container/run.sh against a fake docker that records each call, on a throwaway git repo."""
import contextlib
import os
import shutil
import signal
import subprocess
import tarfile
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HELPER = ("tests/container/run.sh", "tests/container/gate_lock.py", "tests/host_env.sh")
DOCKERFILE = "tests/container/Dockerfile"


def copied() -> list[str]:
    """The context files the Dockerfile's COPY lines read; run.sh must ship exactly these to `docker build`."""
    sources = []
    for line in (REPO / DOCKERFILE).read_text().splitlines():
        words = line.split()
        if words[:1] == ["COPY"] and not any(w.startswith("--from=") for w in words):
            sources += [w for w in words[1:-1] if not w.startswith("--")]
    return sources


BUILD_CONTEXT = sorted([DOCKERFILE, *copied()])

# Records argv per call, and stdin for build and run. `run` blocks until release-<name> exists;
# `rm -f <name>` creates it, as removing a real container ends its `docker run`.
FAKE_DOCKER = r"""#!/usr/bin/env bash
log=$FAKE_DOCKER_DIR
printf '%s\n' "$*" >> "$log/calls"
case $1 in
  info) exit "${FAKE_DOCKER_INFO:-0}" ;;
  build) cat > "$log/build.tar"; echo sha256:fake ;;
  run)
    name=$(printf '%s\n' "$@" | sed -n '/^--name$/{n;p;}')
    cat > "$log/run-$name.tar"
    echo "run-start $name" >> "$log/events"
    until [[ -e $log/release-$name ]]; do sleep 0.05; done
    echo "run-end $name" >> "$log/events" ;;
  rm) touch "$log/release-${*: -1}" ;;
esac
"""


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True, timeout=10)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    for rel in HELPER:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / rel, root / rel)
    for rel in BUILD_CONTEXT:
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("stub\n")
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "fixture")
    return root


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    bin_dir, log = tmp_path / "bin", tmp_path / "docker"
    bin_dir.mkdir()
    log.mkdir()
    (bin_dir / "docker").write_text(FAKE_DOCKER)
    (bin_dir / "docker").chmod(0o755)
    # A TMPDIR per test keeps its gate lock away from real runs and other workers.
    return {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_DOCKER_DIR": str(log),
            "TMPDIR": str(tmp_path)}


def test_no_engine_reports_missing_docker(repo: Path, env: dict[str, str]):
    result = subprocess.run([repo / "tests/container/run.sh", "true"], env={**env, "FAKE_DOCKER_INFO": "1"},
                            capture_output=True, text=True, timeout=10)
    assert (result.returncode, result.stderr) == (3, "missing: docker (start Docker Desktop or colima start)\n")


def run_once(repo: Path, env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """One run whose container exits at once; returns it and the docker calls it made."""
    proc = subprocess.Popen([repo / "tests/container/run.sh", "true"], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{proc.pid}").touch()
    out, err = proc.communicate(timeout=10)
    calls = (Path(env["FAKE_DOCKER_DIR"]) / "calls").read_text().splitlines()
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err), calls


def members(tar: Path) -> dict[str, bytes]:
    with tarfile.open(tar) as archive:
        return {m.name: archive.extractfile(m).read() for m in archive if m.isfile()}  # type: ignore[union-attr]


def test_tree_has_tracked_edits_but_no_untracked_or_ignored_files(repo: Path, env: dict[str, str]):
    (repo / ".gitignore").write_text("ignored.txt\n")
    (repo / "tracked.txt").write_text("committed\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "more")
    (repo / "tracked.txt").write_text("edited\n")
    (repo / "untracked.txt").write_text("untracked\n")
    (repo / "ignored.txt").write_text("ignored\n")
    result, _ = run_once(repo, env)
    assert result.returncode == 0, result.stderr
    [tar] = Path(env["FAKE_DOCKER_DIR"]).glob("run-*.tar")
    files = members(tar)
    assert files["tracked.txt"] == b"edited\n"
    assert {"untracked.txt", "ignored.txt"} & set(files) == set()
    assert sorted(members(Path(env["FAKE_DOCKER_DIR"]) / "build.tar")) == BUILD_CONTEXT


def test_budget_mode_reaches_container(repo: Path, env: dict[str, str]):
    result, calls = run_once(repo, {**env, "TEST_BUDGETS": "enforce"})
    assert result.returncode == 0, result.stderr
    [run] = [c.split() for c in calls if c.startswith("run ")]
    assert ["-e", "TEST_BUDGETS"] in [run[i:i + 2] for i in range(len(run))]


def start(repo: Path, env: dict[str, str], tmp_path: Path, tag: str,
          sigint: signal.Handlers = signal.SIG_DFL) -> subprocess.Popen[bytes]:
    # Its own session, so a test can kill the whole run as a closed terminal does.
    with open(tmp_path / f"{tag}.err", "wb") as err:
        return subprocess.Popen([repo / "tests/container/run.sh", "true"], env=env, start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=err,
                                preexec_fn=lambda: signal.signal(signal.SIGINT, sigint))


def wait_for(check: Callable[[], bool], what: str, timeout: float = 5) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(0.02)


def events(env: dict[str, str]) -> list[str]:
    path = Path(env["FAKE_DOCKER_DIR"]) / "events"
    return path.read_text().splitlines() if path.exists() else []


@pytest.fixture
def runs() -> Iterator[list[subprocess.Popen[bytes]]]:
    started: list[subprocess.Popen[bytes]] = []
    yield started
    for proc in started:  # a failed test must not leave a fake container waiting
        # macOS answers EPERM, not ESRCH, for a group whose members have all exited.
        with contextlib.suppress(ProcessLookupError, PermissionError):
            os.killpg(proc.pid, signal.SIGKILL)
        proc.wait(timeout=5)


@pytest.mark.slow
def test_second_run_waits_and_names_holder(repo: Path, env: dict[str, str], tmp_path: Path, runs: list):
    first = start(repo, env, tmp_path, "first")
    runs.append(first)
    wait_for(lambda: f"run-start dotfiles-test-{first.pid}" in events(env), "the first run's container")
    second = start(repo, env, tmp_path, "second")
    runs.append(second)
    line = f"waiting for the container gate (held by {repo} pid {first.pid})\n"
    wait_for(lambda: (tmp_path / "second.err").read_text() == line, "the waiting line")
    (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{second.pid}").touch()
    time.sleep(0.3)  # long enough for a second run that ignored the gate to reach docker run
    assert events(env) == [f"run-start dotfiles-test-{first.pid}"]
    (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{first.pid}").touch()
    assert (first.wait(timeout=5), second.wait(timeout=5)) == (0, 0)
    assert events(env) == [f"run-{e} dotfiles-test-{p}" for p in (first.pid, second.pid) for e in ("start", "end")]
    assert (tmp_path / "second.err").read_text() == line


@pytest.mark.slow
def test_killed_holder_releases_gate(repo: Path, env: dict[str, str], tmp_path: Path, runs: list):
    first = start(repo, env, tmp_path, "first")
    runs.append(first)
    wait_for(lambda: f"run-start dotfiles-test-{first.pid}" in events(env), "the first run's container")
    second = start(repo, env, tmp_path, "second")
    runs.append(second)
    (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{second.pid}").touch()
    wait_for(lambda: "waiting for the container gate" in (tmp_path / "second.err").read_text(), "the waiting line")
    os.killpg(first.pid, signal.SIGKILL)
    assert second.wait(timeout=5) == 0
    assert f"run-end dotfiles-test-{second.pid}" in events(env)


# SIG_IGN: how a `&` job of a non-interactive shell starts, as each suite of tests/run.sh does.
@pytest.mark.slow
@pytest.mark.parametrize("sigint", [signal.SIG_DFL, signal.SIG_IGN], ids=["foreground", "background-job"])
def test_interrupt_removes_container(repo: Path, env: dict[str, str], tmp_path: Path, runs: list,
                                     sigint: signal.Handlers):
    run = start(repo, env, tmp_path, "run", sigint)
    runs.append(run)
    wait_for(lambda: f"run-start dotfiles-test-{run.pid}" in events(env), "the container")
    os.kill(run.pid, signal.SIGINT)
    assert run.wait(timeout=5) == 130
    calls = (Path(env["FAKE_DOCKER_DIR"]) / "calls").read_text().splitlines()
    assert f"rm -f dotfiles-test-{run.pid}" in calls
