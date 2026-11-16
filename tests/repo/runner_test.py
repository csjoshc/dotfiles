"""tests/run.sh's result reporting: every suite ends as pass, fail or skip with a reason, then its
duration, and --strict turns a missing-prerequisite skip into a failure so a run cannot pass by not running.
"""

import contextlib
import fnmatch
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import time
import tomllib
import uuid
from pathlib import Path

import pytest

RUN = Path(__file__).resolve().parents[1] / "run.sh"


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(RUN), *args], env={**os.environ, **(env or {})}, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, timeout=120, check=False)


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


off_linux = pytest.mark.skipif(sys.platform == "linux", reason="the wsl and windows suites run natively on Linux")


@pytest.fixture
def no_engine(tmp_path):
    """PATH with a docker whose every call fails, as with the engine stopped; the log records its calls."""
    log = tmp_path / "docker.log"
    (tmp_path / "docker").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\nexit 1\n')
    (tmp_path / "docker").chmod(0o755)
    return {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}, log


@off_linux
def test_the_wsl_suite_off_linux_without_an_engine_is_a_missing_skip(no_engine):
    env, log = no_engine
    result = run("--wsl", env=env)
    assert has_line(r"^skip wsl: missing: docker \(.+\) [0-9]+s$", result.stdout), result.stdout
    assert result.stdout.count("missing: docker") == 1, "the skip line only, not the helper's own line too"
    assert result.returncode == 0
    assert "info" in log.read_text()  # the engine probe ran, not a bypass of the container path


@off_linux
def test_strict_fails_the_wsl_suite_without_an_engine(no_engine):
    env, _ = no_engine
    result = run("--strict", "--wsl", env=env)
    assert result.returncode == 1, result.stdout
    assert "strict: wsl skipped (missing: docker" in result.stdout


def test_fast_leaves_the_wsl_suite_out_on_every_os(no_engine):
    # On Linux too: wsl/tests/run.sh has no fast tier, so a native run would put --fast past its 30 s.
    env, log = no_engine
    result = run("--fast", "--wsl", env=env)
    assert has_line(r"^skip wsl: .*--fast.* [0-9]+s$", result.stdout), result.stdout
    assert result.returncode == 0
    assert not log.exists(), "--fast must not touch docker"


@off_linux
def test_the_windows_suite_off_linux_without_an_engine_is_a_missing_skip(no_engine):
    env, log = no_engine
    result = run("--windows", env=env)
    assert has_line(r"^skip windows: missing: docker \(.+\) [0-9]+s$", result.stdout), result.stdout
    assert result.stdout.count("missing: docker") == 1, "the skip line only, not the helper's own line too"
    assert result.returncode == 0
    assert "info" in log.read_text()


@off_linux
def test_strict_fails_the_windows_suite_without_an_engine(no_engine):
    env, _ = no_engine
    result = run("--strict", "--windows", env=env)
    assert result.returncode == 1, result.stdout
    assert "strict: windows skipped (missing: docker" in result.stdout


def test_fast_leaves_the_windows_suite_out_on_every_os(no_engine):
    # On Linux too: the native pwsh run is the container's 86 s of work without the container.
    env, log = no_engine
    result = run("--fast", "--windows", env=env)
    assert has_line(r"^skip windows: .*--fast.* [0-9]+s$", result.stdout), result.stdout
    assert result.returncode == 0
    assert not log.exists(), "--fast must not touch docker"
    assert "pwsh" not in result.stdout, "no native run either"


def fake_tools(bin_dir: Path, docker_run: str) -> Path:
    """A docker that logs each call and runs `docker_run` for `run`, and a uv whose pytest runs pass."""
    bin_dir.mkdir()
    log = bin_dir / "docker.log"
    (bin_dir / "docker").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\n'
                                    f'case $1 in run) cat >/dev/null; {docker_run} ;; build) cat >/dev/null ;; esac\n')
    (bin_dir / "uv").write_text("#!/bin/sh\necho '1 passed, 0 failed'\n")
    for tool in ("docker", "uv"):
        (bin_dir / tool).chmod(0o755)
    return log


@off_linux
@pytest.mark.slow
def test_terminating_the_runner_stops_container_suites(tmp_path):
    # The fake container runs until killed; only the helper's own trap removes it (`docker rm -f`).
    log = fake_tools(tmp_path / "bin", f'echo $$ > "{tmp_path}/run.pid"; exec sleep 60')
    # The helper names its host-wide gate after `id -u`; a per-test answer keeps this run off a real
    # container run's gate, which TMPDIR does not.
    uid = f"test-{uuid.uuid4().hex}"
    (tmp_path / "bin" / "id").write_text(f'#!/bin/sh\n[ "$1" = -u ] && {{ echo {uid}; exit; }}\nexec /usr/bin/id "$@"\n')
    (tmp_path / "bin" / "id").chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "TMPDIR": str(tmp_path)}
    proc = subprocess.Popen([str(RUN), "--windows"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            start_new_session=True)
    try:
        deadline = time.monotonic() + 60
        while not (log.exists() and has_line(r"^run ", log.read_text())):
            assert time.monotonic() < deadline and proc.poll() is None, "the container never started"
            time.sleep(0.1)
        proc.terminate()
        deadline = time.monotonic() + 10
        while not has_line(r"^rm -f dotfiles-test-", log.read_text()):
            assert time.monotonic() < deadline, "SIGTERM to run.sh left the container running"
            time.sleep(0.1)
        proc.wait(timeout=10)
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(proc.pid, signal.SIGKILL)  # a red run leaves the helper and its fake container behind
        Path(f"/tmp/dotfiles-container-gate-{uid}.lock").unlink(missing_ok=True)


@off_linux
@pytest.mark.e2e  # about 12 s: the wezterm suite drives the real WezTerm app
def test_fast_starts_no_container(tmp_path):
    # Every suite, the wezterm one's WSL bridge section included: --fast must stay off the container.
    log = fake_tools(tmp_path / "bin", "exit 0")
    result = run("--fast", env={"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "TMPDIR": str(tmp_path)})
    calls = log.read_text().splitlines() if log.exists() else []
    assert not [c for c in calls if c.startswith("run ")], result.stdout
    if not has_line(r"^skip wezterm:", result.stdout):  # no WezTerm app: the suite never reaches the section
        assert "WSL bridge and zsh hook: left out under --fast" in result.stdout, result.stdout


@pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has the app sections to skip")
def test_a_missing_app_is_a_skip_that_only_strict_fails():
    env = {"WEZTERM_BIN": "/nonexistent/wezterm"}
    result = run("--fast", "--wezterm", env=env)
    assert has_line(r"^skip wezterm: missing: .+\) [0-9]+s$", result.stdout), "the reason, then the duration"
    assert result.returncode == 0
    assert "0 passed, 0 failed, 1 skipped" in result.stdout
    strict = run("--strict", "--fast", "--wezterm", env=env)
    assert strict.returncode == 1
    assert "strict: wezterm skipped" in strict.stdout


BRIDGE = RUN.parents[1] / "wezterm/tests/wsl_bridge.sh"


def test_the_wsl_bridge_check_without_an_engine_is_a_note_that_only_strict_fails(no_engine):
    path, log = no_engine
    # Both flags set explicitly: this test itself runs under tests/run.sh --fast, which exports TESTS_FAST=1.
    env = {**os.environ, **path, "TESTS_FAST": "0", "WEZTERM_TEST_STRICT": "0"}
    plain = subprocess.run([BRIDGE], env=env, capture_output=True, text=True, timeout=30)
    assert (plain.returncode, plain.stdout.count("missing: docker")) == (0, 1), plain.stdout + plain.stderr
    assert has_line(r"^WSL BRIDGE: missing: docker \(", plain.stdout), plain.stdout
    assert "info" in log.read_text()  # the engine probe ran, not a bypass of the container path
    strict = subprocess.run([BRIDGE], env={**env, "WEZTERM_TEST_STRICT": "1"}, capture_output=True, text=True, timeout=30)
    assert (strict.returncode, "WSL BRIDGE: missing: docker" in strict.stdout) == (1, True), strict.stdout
    log.unlink()
    fast = subprocess.run([BRIDGE], env={**env, "TESTS_FAST": "1"}, capture_output=True, text=True, timeout=30)
    assert (fast.returncode, log.exists()) == (0, False), fast.stdout
    assert "WSL bridge and zsh hook: left out under --fast" in fast.stdout


ITERM2, WEZTERM = (RUN.parents[1] / name / "tests/run.sh" for name in ("iterm2", "wezterm"))


def one_file(runner: Path, file: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([runner, file], env={**os.environ, "TESTS_FAST": "0", **env}, capture_output=True, text=True,
                          timeout=120, check=False)


def test_a_suite_runner_given_one_test_file_runs_that_section_alone():
    # What makes each test file a test-impact unit (test-impact.toml).
    result = one_file(ITERM2, "iterm2/tests/logic_test.py")
    assert result.returncode == 0, result.stdout + result.stderr
    assert [line for line in result.stdout.splitlines() if line.startswith("== ")] == ["== iTerm2 mapping"]


@pytest.mark.parametrize("runner, file", [(ITERM2, "iterm2/tests/added_test.py"), (WEZTERM, "wezterm/tests/added_test.lua")],
                         ids=["iterm2", "wezterm"])
def test_a_suite_runner_refuses_a_test_file_no_section_runs(runner, file):
    # A new test file is a unit at once; it fails until the runner has a section for it.
    result = one_file(runner, file)
    assert (result.returncode, result.stdout) == (2, ""), result.stdout
    assert f"no section runs {file}" in result.stderr


@pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac is missing the app; another OS never has it")
def test_one_app_test_file_without_the_app_is_a_note_that_only_strict_fails():
    plain = one_file(WEZTERM, "wezterm/tests/links_test.lua", WEZTERM_BIN="/nonexistent/wezterm", WEZTERM_TEST_STRICT="0")
    assert (plain.returncode, "== links: skipped (no WezTerm app" in plain.stdout) == (0, True), plain.stdout
    strict = one_file(WEZTERM, "wezterm/tests/links_test.lua", WEZTERM_BIN="/nonexistent/wezterm", WEZTERM_TEST_STRICT="1")
    assert (strict.returncode, "== links: skipped (no WezTerm app" in strict.stdout) == (1, True), strict.stdout


def test_every_check_of_the_wsl_suite_is_a_unit_inside_the_wsl_unit():
    # test-impact.toml names them by glob; wsl/tests/run.sh says which files the suite runs. The other way
    # round needs no test: a unit the runner has no check for fails when it runs.
    repo = RUN.parents[1]
    listed = subprocess.run([repo / "wsl/tests/run.sh", "--list"], capture_output=True, text=True, timeout=30, check=True)
    inside = [unit for unit in tomllib.loads((repo / "test-impact.toml").read_text())["unit"] if unit.get("inside") == "wsl"]
    globs = [glob for unit in inside for glob in unit.get("files", ())]
    assert [path for path in listed.stdout.split() if not any(fnmatch.fnmatchcase(path, glob) for glob in globs)] == []
    assert len(listed.stdout.split()) > 40 and [unit["name"] for unit in inside if "name" in unit] == ["shell syntax"]


def test_strict_reaches_the_wezterm_suite_as_wezterm_test_strict(scoped, tmp_path):
    # tests/suites/wezterm.sh hands --strict on; the bridge check reads it to fail on a missing engine.
    repo, run_sh = scoped
    (repo / "wezterm/tests").mkdir(parents=True)
    suite = repo / "wezterm/tests/run.sh"
    suite.write_text('#!/bin/sh\necho "bridge strict=${WEZTERM_TEST_STRICT-unset}"\n')
    suite.chmod(0o755)
    (repo / "tests/terminal_bindings_test.py").write_text("")  # run_wezterm runs it first
    app = tmp_path / "wezterm"
    app.write_text("#!/bin/sh\n")
    app.chmod(0o755)
    result, _ = run_sh("--strict", "--wezterm", WEZTERM_BIN=str(app))
    assert "bridge strict=1" in result.stdout, result.stdout
    result, _ = run_sh("--wezterm", WEZTERM_BIN=str(app))
    assert "bridge strict=0" in result.stdout, result.stdout
@pytest.mark.skipif(sys.platform == "darwin", reason="macOS runs the app sections")
@pytest.mark.slow
def test_wezterm_off_macos_runs_its_app_free_sections():
    # No app here, so the suite runs the tmux, Herdr, notify and node checks instead of skipping.
    result = run("--fast", "--wezterm", env={"WEZTERM_BIN": "/nonexistent/wezterm"})
    assert not has_line(r"^skip wezterm:", result.stdout), result.stdout
    assert has_line(r"^(pass|fail) wezterm [0-9]+s$", result.stdout), result.stdout
    assert "no WezTerm app" in result.stdout, result.stdout


def test_bootstrap_without_uv_is_a_missing_skip(tmp_path):
    # Only what run.sh needs before its uv check.
    for tool in ("bash", "dirname", "mktemp", "cat", "rm"):
        found = shutil.which(tool)
        assert found, f"no {tool} on PATH"
        (tmp_path / tool).symlink_to(found)
    env = {"PATH": str(tmp_path)}
    result = run("--bootstrap", env=env)
    assert has_line(r"^skip bootstrap: missing: uv", result.stdout), result.stdout
    assert result.returncode == 0
    assert run("--strict", "--bootstrap", env=env).returncode == 1


def test_suites_do_not_inherit_the_calling_pane(tmp_path):
    # A fake uv stands in for the skills suite's pytest run and records the environment it got.
    (tmp_path / "uv").write_text(f'#!/bin/sh\nenv > "{tmp_path}/env"\n')
    (tmp_path / "uv").chmod(0o755)
    pane = {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1", "DOTFILES_HERDR_HOST": "wezterm",
            "TERM_PROGRAM": "herdr", "TMUX": "/tmp/t,1,0", "TMUX_PANE": "%1", "WEZTERM_PANE": "7"}
    run("--skills", env={**pane, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"})
    names = {line.split("=", 1)[0] for line in (tmp_path / "env").read_text().splitlines()}
    assert names.isdisjoint(pane), sorted(names & pane.keys())


@pytest.mark.slow
def test_a_pass_and_a_fail_end_with_the_seconds_they_ran(tmp_path):
    # A fake uv stands in for the skills suite's pytest run, so pass and fail cost no real tests.
    uv = tmp_path / "uv"
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    uv.write_text("#!/bin/sh\nexit 0\n")
    uv.chmod(0o755)
    assert has_line(r"^pass skills [0-9]+s$", run("--skills", env=env).stdout)
    uv.write_text("#!/bin/sh\nsleep 1\nexit 1\n")
    assert has_line(r"^fail skills [1-9][0-9]*s$", run("--skills", env=env).stdout)


@pytest.mark.slow
def test_a_failing_pytest_suite_prints_its_whole_summary(tmp_path):
    # The push gate reads every FAILED/ERROR id from the log; `tail -3` kept two of three and the count.
    uv = tmp_path / "uv"
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    summary = ("=========================== short test summary info ============================\n"
               "FAILED skills/a/test_a.py::test_one - boom\nFAILED skills/a/test_a.py::test_two - boom\n"
               "ERROR skills/b/test_b.py::test_three - setup\n2 failed, 9 passed, 1 error in 4.2s\n")
    uv.write_text("#!/bin/sh\n" + "".join(f"echo 'traceback line {n}'\n" for n in range(30)) + f"printf '%s' '{summary}'\nexit 1\n")
    uv.chmod(0o755)
    out = run("--skills", env=env).stdout
    for line in summary.splitlines():
        assert has_line("^" + re.escape(line) + "$", out), out
    assert "traceback line 29" not in out
    # A run with no summary (a crash) still shows its last lines.
    uv.write_text("#!/bin/sh\n" + "".join(f"echo 'crash line {n}'\n" for n in range(5)) + "exit 2\n")
    out = run("--skills", env=env).stdout
    assert "crash line 4" in out and "crash line 2" in out


def test_an_unknown_flag_exits_2():
    assert run("--bogus").returncode == 2
    assert run("--changed=").returncode == 2
    assert run("--changed", "--wsl").returncode == 2  # the plan would replace the suite list


@pytest.mark.skipif(sys.platform != "linux", reason="the WSL runner requires Linux and its Bash")
def test_wsl_runner_rejects_invalid_shared_library_before_tests(tmp_path):
    repo = tmp_path / "repo"
    tests = repo / "wsl/tests"
    tests.mkdir(parents=True)
    shutil.copy2(RUN.parents[1] / "wsl/tests/run.sh", tests / "run.sh")
    (repo / "tests").mkdir()
    shutil.copy2(RUN.parent / "host_env.sh", repo / "tests/host_env.sh")
    shutil.copy2(RUN.parent / "caller_env.txt", repo / "tests/caller_env.txt")
    library = repo / "utils/lib/broken.sh"
    library.parent.mkdir(parents=True)
    library.write_text("if then\n")
    tools = tmp_path / "bin"
    tools.mkdir()
    for name in ("uv", "python3", "git", "jq", "zsh", "tmux", "node"):
        (tools / name).symlink_to(shutil.which("true"))
    result = subprocess.run(
        ["bash", str(tests / "run.sh"), "--strict", "--no-shared"],
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"syntax error: {library}" in result.stderr


@pytest.mark.skipif(sys.platform != "linux", reason="the WSL runner requires Linux and its Bash")
@pytest.mark.parametrize("check_status", [0, 1], ids=["all-pass", "all-fail"])
@pytest.mark.parametrize("shared", [True, False], ids=["shared", "no-shared"])
def test_wsl_runner_runs_parallel_pytest_then_every_ubuntu_check(tmp_path, check_status, shared):
    repo = tmp_path / "repo"
    tests = repo / "wsl/tests"
    tests.mkdir(parents=True)
    shutil.copy2(RUN.parents[1] / "wsl/tests/run.sh", tests / "run.sh")
    (repo / "tests").mkdir()
    shutil.copy2(RUN.parent / "host_env.sh", repo / "tests/host_env.sh")  # run.sh sources it
    shutil.copy2(RUN.parent / "caller_env.txt", repo / "tests/caller_env.txt")
    for name in ("test_first.py", "test_second.py", "agent_live.py", "other_test.py"):
        (tests / name).touch()
    tools = tmp_path / "bin"
    tools.mkdir()
    log = tmp_path / "calls"
    recorder = (
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        f"with open({str(log)!r}, 'a') as out:\n"
        " out.write(json.dumps([os.path.basename(sys.argv[0]), sys.argv[1:], "
        "os.getcwd(), os.environ.get('WSL_TEST_STRICT')]) + '\\n')\n"
        f"sys.exit({check_status})\n"
    )
    for name in ("uv", "python3"):
        tool = tools / name
        tool.write_text(recorder)
        tool.chmod(0o755)
    for name in ("git", "jq", "zsh", "tmux", "node"):
        (tools / name).symlink_to(shutil.which("true"))
    result = subprocess.run(
        ["bash", str(tests / "run.sh"), "--strict", *([] if shared else ["--no-shared"])], cwd=tmp_path,
        env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True, text=True, timeout=10,
    )
    assert result.returncode == check_status, result.stdout + result.stderr
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    # After the wsl tests, the Ubuntu-only checks the retired hosted linux job ran, even past a failure.
    # --no-shared (tests/run.sh on native Linux, whose bootstrap suite runs those files) keeps only the
    # wezterm suite's tmux overlay test, which never runs on Linux otherwise.
    ubuntu_checks = [
        ["python3", ["-B", "-I", "tests/terminal/tmux_conf_test.py"]],
        ["uv", ["run", "-q", "--", "python", "-B", "tests/dt/dt_platform_test.py", "-v"]],
        ["uv", ["run", "-q", "--", "python", "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider",
                "tests/bootstrap/commit_msg_guard_test.py", "tests/bootstrap/link_helpers_test.py", "tests/git"]],
        ["python3", ["-B", "-I", "tests/bootstrap/notes_store_test.py"]],
    ] if shared else []
    assert [[c[0], c[1]] for c in calls[1:]] == [
        ["python3", ["-B", "-I", "wezterm/tests/tmux_wsl_test.py"]], *ubuntu_checks], calls
    command, args, cwd, strict = calls[0]
    assert command == "uv", calls
    assert args[:11] == ["run", "-q", "--", "python", "-B", "-m", "pytest", "-q",
                         "-p", "no:cacheprovider", "-n"], calls
    assert args[11:14] == ["auto", "--maxprocesses", "8"], calls
    assert {Path(cwd, arg).resolve() for arg in args[14:]} == {
        tests / "test_first.py", tests / "test_second.py",
    }
    assert (cwd, strict) == (str(repo), "1")


@pytest.fixture(scope="session")
def scoped_template(tmp_path_factory):
    """The committed repo scoped copies: built once per worker, since its three git starts ran for every test."""
    repo = tmp_path_factory.mktemp("scoped") / "repo"
    (repo / "tests").mkdir(parents=True)
    for name in ("run.sh", "scope.py"):
        shutil.copy2(RUN.parent / name, repo / "tests" / name)
    shutil.copytree(RUN.parent / "suites", repo / "tests/suites")
    (repo / "tests/suites.toml").write_text(
        'untested = ["docs/*"]\ne2e_only = ["nvim/init.lua"]\n\n'
        '[repo]\ntests = ["tests/repo"]\nalways = true\n\n'
        '[bootstrap]\ntests = ["tests/bootstrap"]\ncovers = ["lib/*"]\n\n'
        '[bootstrap.files]\n"tests/bootstrap/a_test.py" = ["bootstrap.sh", "utils/tools/a.py"]\n\n'
        '[skills]\nsuite = "skills"\ncovers = ["lib/*"]\n\n'
        '[skills.files]\n"skills/a/test_a.py" = ["skills/a/*"]\n"skills/b/test_b.py" = ["skills/b/*"]\n')
    (repo / "utils/tools").mkdir(parents=True)
    (repo / "utils/tools/dt.py").write_text("")  # dt lint runs first in run_bootstrap
    for name in ("a", "b"):
        (repo / "skills" / name).mkdir(parents=True)
        (repo / "skills" / name / f"test_{name}.py").write_text("")
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                                                 "commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=30, check=True)
    return repo


@pytest.fixture
def scoped(scoped_template, tmp_path):
    """A repo holding run.sh, scope.py and the suite files with a three-group map and a fake uv that logs its arguments.
    Returns the repo and a function that runs run.sh there."""
    repo = tmp_path / "repo"
    # *.lock: background git maintenance may hold one in the template.
    shutil.copytree(scoped_template, repo, symlinks=True, ignore=shutil.ignore_patterns("*.lock"))
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "uv.log"
    (bin_dir / "uv").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\necho "1 passed"\n')
    (bin_dir / "uv").chmod(0o755)

    def run_sh(*args: str, **extra_env: str) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        """run.sh's output and its uv calls, keyed by the suite that made each."""
        log.unlink(missing_ok=True)
        result = subprocess.run([str(repo / "tests/run.sh"), *args],
                                env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}", **extra_env},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False)
        calls = log.read_text().splitlines() if log.exists() else []
        return result, {("skills" if "--import-mode=importlib" in c else "bootstrap"): c for c in calls}

    return repo, run_sh


def test_changed_with_nothing_changed_runs_nothing(scoped):
    _, run_sh = scoped
    result, uv_calls = run_sh("--changed=HEAD")
    assert (result.returncode, uv_calls) == (0, {})
    assert "changed: nothing differs from HEAD; nothing to run" in result.stdout


@pytest.mark.slow
def test_changed_runs_only_the_mapped_pytest_paths(scoped):
    repo, run_sh = scoped
    (repo / "docs").mkdir()
    (repo / "docs/a.md").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert list(uv_calls) == ["bootstrap"] and uv_calls["bootstrap"].split()[-1] == "tests/repo", result.stdout
    assert has_line(r"^pass bootstrap", result.stdout), result.stdout
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert uv_calls["bootstrap"].split()[-2:] == ["tests/bootstrap", "tests/repo"], result.stdout


@pytest.mark.slow
def test_changed_leaves_out_e2e_and_a_plain_run_keeps_it(scoped):
    repo, run_sh = scoped
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
    assert all(" -m not e2e and not timing " in call for call in uv_calls.values()), uv_calls
    assert has_line(r"^changed: left out e2e: tests marked e2e \(bootstrap, skills\)$", result.stdout), result.stdout
    for suite in ("bootstrap", "skills"):
        result, uv_calls = run_sh(f"--{suite}")
        assert "e2e" not in uv_calls[suite] and "left out" not in result.stdout, result.stdout


def test_changed_e2e_keeps_the_e2e_tests_of_the_files_it_selects(scoped):
    repo, run_sh = scoped
    (repo / "skills/a/SKILL.md").write_text("x\n")
    (repo / "nvim").mkdir()
    (repo / "nvim/init.lua").write_text("x\n")  # e2e only: only scope's --e2e runs a_test.py, which reads bootstrap.sh
    result, uv_calls = run_sh("--e2e", "--changed=HEAD")
    assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
    assert uv_calls["bootstrap"].split()[-2:] == ["tests/bootstrap/a_test.py", "tests/repo"], result.stdout
    assert uv_calls["skills"].split()[-1] == "skills/a/test_a.py", result.stdout
    assert all(" -m not timing " in call and "e2e" not in call.split(" -m ")[1] and "slow" not in call
               for call in uv_calls.values()), uv_calls  # only timing is left out: e2e and slow run
    assert has_line(r"^changed: included e2e: tests marked e2e in the selected files \(bootstrap, skills\)$",
                    result.stdout), result.stdout
    assert "left out" not in result.stdout, result.stdout


def test_e2e_without_changed_or_with_fast_is_a_usage_error_in_any_order(scoped):
    _, run_sh = scoped
    for args in (["--e2e"], ["--fast", "--changed=HEAD", "--e2e"], ["--e2e", "--changed=HEAD", "--fast"]):
        result, uv_calls = run_sh(*args)
        assert (result.returncode, uv_calls) == (2, {}), args
        assert has_line(r"^usage: tests/run\.sh .*--e2e", result.stdout), result.stdout


@pytest.mark.slow
def test_changed_runs_only_the_skills_files_scope_names(scoped):
    repo, run_sh = scoped
    (repo / "skills/a/SKILL.md").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert uv_calls["skills"].split()[-1] == "skills/a/test_a.py" and "test_b" not in uv_calls["skills"], result.stdout
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert uv_calls["skills"].split()[-2:] == ["skills/a/test_a.py", "skills/b/test_b.py"], result.stdout


def test_changed_runs_only_the_bootstrap_files_scope_names(scoped):
    repo, run_sh = scoped
    (repo / "utils/tools/a.py").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert uv_calls["bootstrap"].split()[-2:] == ["tests/bootstrap/a_test.py", "tests/repo"], result.stdout


@pytest.mark.slow
def test_changed_runs_a_fixed_worker_count_and_a_plain_run_runs_auto(scoped):
    repo, run_sh = scoped
    workers = re.search(r"^\s*changed_workers=(\S+)$", RUN.read_text(), re.MULTILINE)
    assert workers and workers[1] != "auto"
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
    assert all(f" -n {workers[1]} " in call and " -n auto " not in call for call in uv_calls.values()), uv_calls
    for suite in ("bootstrap", "skills"):
        result, uv_calls = run_sh(f"--{suite}")
        assert " -n auto " in uv_calls[suite], result.stdout



@pytest.mark.slow
def test_fast_runs_every_suite_without_the_slow_tier_and_says_so(scoped):
    _, run_sh = scoped
    result, uv_calls = run_sh("--fast")
    assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
    assert all(' -m not e2e and not slow ' in call for call in uv_calls.values()), uv_calls
    assert has_line(r"^left out: e2e and slow tests \(--fast\)", result.stdout), result.stdout
    result, uv_calls = run_sh("--bootstrap")
    assert "slow" not in uv_calls["bootstrap"] and "left out" not in result.stdout, "a plain suite run keeps every tier"


@pytest.mark.slow
def test_changed_keeps_the_slow_tier_even_for_a_change_no_group_covers(scoped):
    # Skipping slow tests for an unmapped path or the runner would skip the tests that cover them.
    repo, run_sh = scoped
    (repo / "other").mkdir()
    (repo / "other/x.txt").write_text("x\n")  # no group covers it, so scope runs everything
    result, uv_calls = run_sh("--changed=HEAD")
    assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
    assert all(" -m not e2e and not timing " in call and "slow" not in call for call in uv_calls.values()), uv_calls
    assert "left out: e2e and slow" not in result.stdout, result.stdout


@pytest.mark.parametrize("args", [(), ("--strict",)], ids=["plain", "strict"])
def test_suites_run_at_once_and_print_in_order(scoped, args):
    # Each fake suite waits for the other's marker, so both only pass when they overlap.
    repo, run_sh = scoped
    marks = repo.parent / "marks"
    marks.mkdir()
    for me, other in (("a1", "b1"), ("b1", "a1")):
        (repo / f"tests/suites/{me}.sh").write_text(
            f'run_{me}() {{ touch "{marks}/{me}"; for _ in $(seq 100); do [[ -e "{marks}/{other}" ]] && break; sleep 0.1; done\n'
            f'  echo {me}-out; [[ -e "{marks}/{other}" ]] || status=1; }}\n')
    runner = repo / "tests/run.sh"
    runner.write_text(runner.read_text().replace("suites=(bootstrap ", "suites=(a1 b1 bootstrap ", 1))
    result, _ = run_sh(*args)
    assert result.stdout.index("a1-out") < result.stdout.index("b1-out"), "output keeps the suite order"
    assert has_line(r"^pass a1 [0-9]+s$", result.stdout) and has_line(r"^pass b1 [0-9]+s$", result.stdout), result.stdout


def test_a_suite_with_no_run_function_fails_instead_of_passing(scoped):
    # A suite named with no tests/suites/<name>.sh runs nothing, so "pass" would be a green run of no tests.
    repo, run_sh = scoped
    runner = repo / "tests/run.sh"
    text, n = re.subn(r"^suites=\(.*\)$", "suites=(bootstrap gone)", runner.read_text(), count=1, flags=re.M)
    assert n == 1, "run.sh no longer lists its suites in one suites=(...) line"
    runner.write_text(text)
    result, uv_calls = run_sh()
    assert list(uv_calls) == ["bootstrap"], result.stdout
    assert has_line(r"^fail gone [0-9]+s$", result.stdout), result.stdout
    assert "tests/suites/gone.sh defines no run_gone" in result.stdout, result.stdout
    assert result.returncode == 1, result.stdout


@pytest.mark.slow
def test_nothing_collected_passes_under_fast_and_fails_otherwise(scoped):
    # A skills file that is all slow tests collects nothing once --fast filters it: pytest exits 5.
    repo, run_sh = scoped
    (repo.parent / "bin/uv").write_text('#!/bin/sh\necho "no tests ran"\nexit 5\n')
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, _ = run_sh("--fast", "--changed=HEAD")
    assert has_line(r"^pass skills [0-9]+s$", result.stdout) and has_line(r"^pass bootstrap [0-9]+s$", result.stdout), result.stdout
    result, _ = run_sh("--skills")
    assert has_line(r"^fail skills [0-9]+s$", result.stdout), result.stdout
