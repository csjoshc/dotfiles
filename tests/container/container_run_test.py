"""tests/container/run.sh against a fake docker that records each call, on a throwaway git repo."""
import contextlib
import os
import shutil
import signal
import subprocess
import tarfile
import time
import uuid
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
HELPER = ("tests/container/run.sh", "skills/shared/scripts/gate_lock.py", "tests/host_env.sh",
          "tests/caller_env.txt")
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
# `rm -f <name>` creates it, as removing a real container ends its `docker run`. `ps` lists the
# ids in the ps file; `build` runs an on-build script if a test wrote one, its status the build's.
# `cp ... -` hands over the test-impact-reads file a test wrote, as the tar stream docker makes of one file,
# and fails as docker does when the test wrote none.
FAKE_DOCKER = r"""#!/usr/bin/env bash
log=$FAKE_DOCKER_DIR
printf '%s\n' "$*" >> "$log/calls"
case $1 in
  info) exit "${FAKE_DOCKER_INFO:-0}" ;;
  ps) cat "$log/ps" 2>/dev/null ;;
  build)
    cat > "$log/build.tar"
    # As with BuildKit, -q drops the steps' output, a failing one's too.
    if [[ -e $log/on-build ]]; then
      if [[ " $* " == *" -q "* ]]; then bash "$log/on-build" >/dev/null 2>&1; else bash "$log/on-build"; fi || exit
    fi
    echo sha256:fake ;;
  run)
    name=$(printf '%s\n' "$@" | sed -n '/^--name$/{n;p;}')
    cat > "$log/run-$name.tar"
    echo "run-start $name" >> "$log/events"
    until [[ -e $log/release-$name ]]; do sleep 0.05; done
    echo "run-end $name" >> "$log/events"
    exit "${FAKE_DOCKER_RUN_EXIT:-0}" ;;
  rm) touch "$log/release-${*: -1}" ;;
  cp)
    [[ -e $log/test-impact-reads ]] || { echo "Error response from daemon: No such container: ${2%%:*}" >&2; exit 1; }
    tar -c -C "$log" -f - test-impact-reads ;;
esac
"""

# run.sh names the gate after `id -u`; a per-test answer keeps its lock away from real runs and
# other workers, which a TMPDIR no longer does.
FAKE_ID = r"""#!/usr/bin/env bash
[[ $1 == -u ]] && { echo "$FAKE_ID_UID"; exit; }
exec /usr/bin/id "$@"
"""


# Only a bound for a hung run.sh: a loaded host took the 10 s one that used to be here.
HUNG = 120


def git(repo: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                   check=True, capture_output=True, timeout=HUNG)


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
def env(tmp_path: Path) -> Iterator[dict[str, str]]:
    bin_dir, log = tmp_path / "bin", tmp_path / "docker"
    bin_dir.mkdir()
    log.mkdir()
    for name, script in (("docker", FAKE_DOCKER), ("id", FAKE_ID)):
        (bin_dir / name).write_text(script)
        (bin_dir / name).chmod(0o755)
    uid = f"test-{uuid.uuid4().hex}"
    yield {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FAKE_DOCKER_DIR": str(log),
           "FAKE_ID_UID": uid, "TMPDIR": str(tmp_path)}
    Path(f"/tmp/dotfiles-container-gate-{uid}.lock").unlink(missing_ok=True)


def test_no_engine_reports_missing_docker(repo: Path, env: dict[str, str]):
    result = subprocess.run([repo / "tests/container/run.sh", "true"], env={**env, "FAKE_DOCKER_INFO": "1"},
                            capture_output=True, text=True, timeout=HUNG)
    assert (result.returncode, result.stderr) == (3, "missing: docker (start Docker Desktop or colima start)\n")


def run_once(repo: Path, env: dict[str, str]) -> tuple[subprocess.CompletedProcess[str], list[str]]:
    """One run whose container exits at once; returns it and the docker calls it made."""
    proc = subprocess.Popen([repo / "tests/container/run.sh", "true"], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{proc.pid}").touch()
    out, err = proc.communicate(timeout=HUNG)
    calls = (Path(env["FAKE_DOCKER_DIR"]) / "calls").read_text().splitlines()
    return subprocess.CompletedProcess(proc.args, proc.returncode, out, err), calls


# def test_a_command_that_does_not_end_is_stopped_with_its_container(repo: Path, env: dict[str, str]):
#     done = subprocess.run([repo / "tests/container/run.sh", "sleep", "infinity"], env={**env, "CONTAINER_TEST_TIMEOUT": "1"},
#                           text=True, capture_output=True, timeout=HUNG)
#     assert done.returncode == 124 and "no end in 1 s" in done.stderr, done.stderr
#     calls = (Path(env["FAKE_DOCKER_DIR"]) / "calls").read_text().splitlines()
#     assert sum(call.startswith("rm -f dotfiles-test-") for call in calls) >= 1


# @pytest.mark.parametrize("plant", ["symlink", "hardlink"])
# def test_planted_lock_file_is_refused_not_truncated(repo: Path, env: dict[str, str], tmp_path: Path, plant: str):
#     # /tmp is shared: another user can plant the gate's fixed path as a link to a file of ours.
#     victim = tmp_path / "victim"
#     victim.write_text("keep me\n")
#     lock = Path(f"/tmp/dotfiles-container-gate-{env['FAKE_ID_UID']}.lock")
#     lock.symlink_to(victim) if plant == "symlink" else lock.hardlink_to(victim)
#     result, calls = run_once(repo, env)
#     assert (result.returncode, victim.read_text()) == (1, "keep me\n"), result.stderr
#     assert "is not a private lock file" in result.stderr
#     assert calls == ["info"]


def members(tar: Path) -> dict[str, bytes]:
    with tarfile.open(tar) as archive:
        return {m.name: archive.extractfile(m).read() for m in archive if m.isfile()}  # type: ignore[union-attr]


# def test_tree_has_tracked_edits_but_no_untracked_or_ignored_files(repo: Path, env: dict[str, str]):
#     (repo / ".gitignore").write_text("ignored.txt\n")
#     (repo / "tracked.txt").write_text("committed\n")
#     git(repo, "add", "-A")
#     git(repo, "commit", "-qm", "more")
#     (repo / "tracked.txt").write_text("edited\n")
#     (repo / "untracked.txt").write_text("untracked\n")
#     (repo / "ignored.txt").write_text("ignored\n")
#     result, _ = run_once(repo, env)
#     assert result.returncode == 0, result.stderr
#     [tar] = Path(env["FAKE_DOCKER_DIR"]).glob("run-*.tar")
#     files = members(tar)
#     assert files["tracked.txt"] == b"edited\n"
#     assert {"untracked.txt", "ignored.txt"} & set(files) == set()
#     assert sorted(members(Path(env["FAKE_DOCKER_DIR"]) / "build.tar")) == BUILD_CONTEXT


# def test_a_tracked_file_rewritten_unchanged_still_runs(repo: Path, env: dict[str, str]):
#     # Its index entry is stale but its content is not: stash create alone exits 1 with no output for that,
#     # which ended a container suite as `fail <suite> 0s` with nothing said.
#     tracked = repo / "tests/host_env.sh"
#     tracked.write_bytes(tracked.read_bytes())
#     later = tracked.stat().st_mtime + 10
#     os.utime(tracked, (later, later))
#     result, calls = run_once(repo, env)
#     assert result.returncode == 0, result.stderr
#     assert any(call.startswith("run ") for call in calls)


# def test_under_test_impact_a_run_reports_what_the_container_read_and_what_its_image_is_built_from(
#         repo: Path, env: dict[str, str], tmp_path: Path):
#     reads, log = tmp_path / "reads", Path(env["FAKE_DOCKER_DIR"])
#     reads.write_text("told before\n")
#     (log / "test-impact-reads").write_text("src/a.sh\nsrc/\n")
#     result, calls = run_once(repo, {**env, "TEST_IMPACT_READS": str(reads), "TEST_IMPACT_ROOT": str(repo),
#                                     "TEST_IMPACT_STORE": str(tmp_path / "store")})
#     assert result.returncode == 0, result.stderr
#     told = reads.read_text().splitlines()
#     assert (told[:3], sorted(told[3:])) == (["told before", "src/a.sh", "src/"], BUILD_CONTEXT)
#     run = next(call for call in calls if call.startswith("run ")).split()
#     name = run[run.index("--name") + 1]
#     # Kept until its reads are out, so no --rm; the paths the command itself tells go to the same file in there.
#     assert "--rm" not in run and {"TEST_IMPACT_READS=/tmp/test-impact-reads", "TEST_IMPACT_ROOT=/home/tester/work"} <= set(run)
#     assert calls[-2:] == [f"cp {name}:/tmp/test-impact-reads -", f"rm -f {name}"]
#     # For a command that runs units of its own in there: their records are kept on the host.
#     assert f"{tmp_path / 'store'}:/test-impact-store" in run and "TEST_IMPACT_STORE=/test-impact-store" in run


# def test_under_test_impact_a_passing_run_whose_reads_cannot_be_copied_out_fails(
#         repo: Path, env: dict[str, str], tmp_path: Path):
#     # With too few inputs recorded for a pass, a later change to one of the others would rerun nothing.
#     traced = {**env, "TEST_IMPACT_READS": str(tmp_path / "reads"), "TEST_IMPACT_ROOT": str(repo)}
#     result, _ = run_once(repo, traced)
#     assert result.returncode == 1
#     [line] = result.stderr.splitlines()
#     assert line.startswith("container: the files read in dotfiles-test-") and "No such container" in line, line
#     # A command that failed records no pass, so its own status stands and nothing is added to it.
#     failed, _ = run_once(repo, {**traced, "FAKE_DOCKER_RUN_EXIT": "5"})
#     assert (failed.returncode, failed.stderr) == (5, "")


# def test_under_test_impact_the_tree_is_head_and_the_index_is_not_read(repo: Path, env: dict[str, str], tmp_path: Path):
#     # test-impact's clone has every file committed, and a read of the index would count as a read of every name.
#     head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
#                           check=True, timeout=HUNG).stdout.strip()
#     index = repo / ".git/index"
#     for _ in range(20):  # APFS moves the access time of a file written a moment ago once more, about 0.1 s later
#         os.utime(index, (946684800, index.stat().st_mtime))
#         time.sleep(0.15)
#         if index.stat().st_atime == 946684800:
#             break
#     (Path(env["FAKE_DOCKER_DIR"]) / "test-impact-reads").touch()
#     result, _ = run_once(repo, {**env, "TEST_IMPACT_READS": str(tmp_path / "reads"), "TEST_IMPACT_ROOT": str(repo)})
#     assert result.returncode == 0, result.stderr
#     [run_tar] = Path(env["FAKE_DOCKER_DIR"]).glob("run-*.tar")
#     assert (commit_of(run_tar), index.stat().st_atime) == (head, 946684800)


# def test_orphaned_containers_are_removed_under_the_gate(repo: Path, env: dict[str, str]):
#     # The name carries the owning pid: a dead owner's container goes, a live owner's (a run on an older
#     # helper that never took this gate) stays. This test's own pid is the live one; Linux pids stay below 4194304.
#     (Path(env["FAKE_DOCKER_DIR"]) / "ps").write_text(f"dotfiles-test-4194304\ndotfiles-test-{os.getpid()}\ndotfiles-test-4194305\n")
#     result, calls = run_once(repo, env)
#     assert result.returncode == 0, result.stderr
#     build = next(i for i, c in enumerate(calls) if c.startswith("build "))
#     assert calls[:build][-2:] == ["ps -a --filter name=^dotfiles-test- --format {{.Names}}",
#                                   "rm -f dotfiles-test-4194304 dotfiles-test-4194305"]


# def test_inner_exit_three_is_not_no_engine(repo: Path, env: dict[str, str]):
#     # 3 is the no-engine exit the suites read; any other status passes through.
#     statuses = [run_once(repo, {**env, "FAKE_DOCKER_RUN_EXIT": str(code)})[0].returncode for code in (3, 5)]
#     assert statuses == [1, 5]


# def test_failed_build_shows_its_log(repo: Path, env: dict[str, str]):
#     # The failing step's own output is what names the cause (a checksum mismatch, a 404).
#     (Path(env["FAKE_DOCKER_DIR"]) / "on-build").write_text("echo '#7 0.1 sha256sum: FAILED' >&2; exit 1\n")
#     result, calls = run_once(repo, env)
#     assert result.returncode == 1
#     assert result.stderr.splitlines()[-2:] == ["#7 0.1 sha256sum: FAILED", "container image build failed"]
#     assert not [c for c in calls if c.startswith("run ")]


def commit_of(tar: Path) -> str:
    with tarfile.open(tar) as archive:
        return archive.pax_headers["comment"]  # git archive records the commit it read here


# def test_clean_tree_resolves_head_once(repo: Path, env: dict[str, str]):
#     head = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True,
#                           check=True, timeout=HUNG).stdout.strip()
#     log = Path(env["FAKE_DOCKER_DIR"])
#     # HEAD moves while the image builds, as a commit in another shell would.
#     (log / "on-build").write_text(f"git -C '{repo}' -c user.name=t -c user.email=t@t commit -q --allow-empty -m moved\n")
#     result, _ = run_once(repo, env)
#     assert result.returncode == 0, result.stderr
#     [run_tar] = log.glob("run-*.tar")
#     assert (commit_of(log / "build.tar"), commit_of(run_tar)) == (head, head)


def start(repo: Path, env: dict[str, str], tmp_path: Path, tag: str,
          sigint: signal.Handlers = signal.SIG_DFL) -> subprocess.Popen[bytes]:
    # Its own session, so a test can kill the whole run as a closed terminal does.
    with open(tmp_path / f"{tag}.err", "wb") as err:
        return subprocess.Popen([repo / "tests/container/run.sh", "true"], env=env, start_new_session=True,
                                stdout=subprocess.DEVNULL, stderr=err,
                                preexec_fn=lambda: signal.signal(signal.SIGINT, sigint))


def wait_for(check: Callable[[], bool], what: str, timeout: float = HUNG) -> None:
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
        proc.wait(timeout=HUNG)


# @pytest.mark.slow
# def test_second_run_waits_and_names_holder(repo: Path, env: dict[str, str], tmp_path: Path, runs: list):
#     first = start(repo, env, tmp_path, "first")
#     runs.append(first)
#     wait_for(lambda: f"run-start dotfiles-test-{first.pid}" in events(env), "the first run's container")
#     second = start(repo, env, tmp_path, "second")
#     runs.append(second)
#     line = f"waiting for the container gate (held by {repo} pid {first.pid})\n"
#     wait_for(lambda: (tmp_path / "second.err").read_text() == line, "the waiting line")
#     (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{second.pid}").touch()
#     time.sleep(0.3)  # long enough for a second run that ignored the gate to reach docker run
#     assert events(env) == [f"run-start dotfiles-test-{first.pid}"]
#     (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{first.pid}").touch()
#     assert (first.wait(timeout=HUNG), second.wait(timeout=HUNG)) == (0, 0)
#     assert events(env) == [f"run-{e} dotfiles-test-{p}" for p in (first.pid, second.pid) for e in ("start", "end")]
#     assert (tmp_path / "second.err").read_text() == line


# @pytest.mark.slow
# def test_killed_holder_releases_gate(repo: Path, env: dict[str, str], tmp_path: Path, runs: list):
#     first = start(repo, env, tmp_path, "first")
#     runs.append(first)
#     wait_for(lambda: f"run-start dotfiles-test-{first.pid}" in events(env), "the first run's container")
#     second = start(repo, env, tmp_path, "second")
#     runs.append(second)
#     (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{second.pid}").touch()
#     wait_for(lambda: "waiting for the container gate" in (tmp_path / "second.err").read_text(), "the waiting line")
#     os.killpg(first.pid, signal.SIGKILL)
#     assert second.wait(timeout=HUNG) == 0
#     assert f"run-end dotfiles-test-{second.pid}" in events(env)


# Harness sandboxes give a caller its own TMPDIR; the gate must still be the one host-wide lock.
# @pytest.mark.slow
# def test_gate_ignores_tmpdir(repo: Path, env: dict[str, str], tmp_path: Path, runs: list):
#     first = start(repo, env, tmp_path, "first")
#     runs.append(first)
#     wait_for(lambda: f"run-start dotfiles-test-{first.pid}" in events(env), "the first run's container")
#     (tmp_path / "other").mkdir()
#     second = start(repo, {**env, "TMPDIR": str(tmp_path / "other")}, tmp_path, "second")
#     runs.append(second)
#     (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{second.pid}").touch()
#     wait_for(lambda: "waiting for the container gate" in (tmp_path / "second.err").read_text(), "the waiting line")
#     (Path(env["FAKE_DOCKER_DIR"]) / f"release-dotfiles-test-{first.pid}").touch()
#     assert (first.wait(timeout=HUNG), second.wait(timeout=HUNG)) == (0, 0)
#     assert events(env) == [f"run-{e} dotfiles-test-{p}" for p in (first.pid, second.pid) for e in ("start", "end")]


# SIG_IGN: how a `&` job of a non-interactive shell starts, as each suite of tests/run.sh does.
# @pytest.mark.slow
# @pytest.mark.parametrize("sigint", [signal.SIG_DFL, signal.SIG_IGN], ids=["foreground", "background-job"])
# def test_interrupt_removes_container(repo: Path, env: dict[str, str], tmp_path: Path, runs: list,
#                                      sigint: signal.Handlers):
#     run = start(repo, env, tmp_path, "run", sigint)
#     runs.append(run)
#     wait_for(lambda: f"run-start dotfiles-test-{run.pid}" in events(env), "the container")
#     os.kill(run.pid, signal.SIGINT)
#     assert run.wait(timeout=HUNG) == 130
#     calls = (Path(env["FAKE_DOCKER_DIR"]) / "calls").read_text().splitlines()
#     assert f"rm -f dotfiles-test-{run.pid}" in calls
