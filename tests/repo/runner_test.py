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
from pathlib import Path

import pytest

RUN = Path(__file__).resolve().parents[1] / "run.sh"
ROOT = RUN.parents[1]


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


def stub(path: Path, body: str) -> None:
    path.write_text("#!/bin/sh\n" + body)
    path.chmod(0o755)


def select_suites(repo: Path, *names: str) -> None:
    runner = repo / "tests/run.sh"
    text, replaced = re.subn(r"^suites=\(.*\)$", f"suites=({' '.join(names)})",
                             runner.read_text(), count=1, flags=re.M)
    assert replaced == 1, "run.sh no longer has a single suite list"
    runner.write_text(text)


def install_container_runner(repo: Path) -> None:
    helper = repo / "tests/container/run.sh"
    helper.parent.mkdir()
    shutil.copy2(RUN.parent / "container/run.sh", helper)


def test_container_suites_report_one_missing_engine_skip_and_strict_fails(scoped):
    repo, run_sh = scoped
    select_suites(repo, "wsl", "windows")
    install_container_runner(repo)
    tools = repo.parent / "bin"
    stub(tools / "uname", "echo Darwin")
    log = tools / "docker.log"
    stub(tools / "docker", f'echo "$*" >> "{log}"\nexit 1')

    for flags, exit_code in (((), 0), (("--strict",), 1)):
        result, _ = run_sh(*flags)
        assert result.returncode == exit_code, result.stdout
        for suite in ("wsl", "windows"):
            assert has_line(rf"^skip {suite}: missing: docker \(.+\) [0-9]+s$", result.stdout), result.stdout
            assert (f"strict: {suite} skipped (missing: docker" in result.stdout) == bool(flags), result.stdout
        assert result.stdout.count("missing: docker") == (4 if flags else 2), result.stdout
    assert log.read_text().splitlines() == ["info"] * 4


@pytest.mark.slow
def test_terminating_the_runner_stops_container_suites(scoped):
    repo, _ = scoped
    install_container_runner(repo)
    tools = repo.parent / "bin"
    log = tools / "docker.log"
    stub(tools / "uname", "echo Darwin")
    stub(tools / "git", '[ "$3" != rev-parse ] || echo test-tree')
    stub(tools / "docker", f"""
case $1 in
    build) cat >/dev/null ;;
    run) cat >/dev/null; echo "$*" >> "{log}"; exec sleep 20 ;;
    rm) echo "$*" >> "{log}" ;;
esac
""")
    env = {**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}", "TESTS_SCOPE": "0",
           "_DOTFILES_CONTAINER_GATE": "1"}
    output = tools / "runner.log"
    with output.open("w") as stream, subprocess.Popen(
        [repo / "tests/run.sh", "--windows"], env=env, stdout=stream, stderr=subprocess.STDOUT,
        start_new_session=True,
    ) as proc:
        try:
            deadline = time.monotonic() + 5
            while not (log.exists() and has_line(r"^run .*--name dotfiles-test-", log.read_text())):
                assert time.monotonic() < deadline and proc.poll() is None, output.read_text()
                time.sleep(0.02)
            name = re.search(r"--name (dotfiles-test-\d+)", log.read_text())
            assert name is not None
            proc.terminate()
            assert proc.wait(timeout=5) == 130
            deadline = time.monotonic() + 5
            while f"rm -f {name[1]}" not in log.read_text().splitlines():
                assert time.monotonic() < deadline, "SIGTERM left the container running"
                time.sleep(0.02)
        finally:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(proc.pid, signal.SIGKILL)


# @off_linux
# @pytest.mark.e2e  # about 12 s: the wezterm suite drives the real WezTerm app
# def test_fast_starts_no_container(tmp_path):
#     # Every suite, the wezterm one's WSL bridge section included: --fast must stay off the container.
#     log = fake_tools(tmp_path / "bin", "exit 0")
#     result = run("--fast", env={"PATH": f"{tmp_path / 'bin'}{os.pathsep}{os.environ['PATH']}", "TMPDIR": str(tmp_path)})
#     calls = log.read_text().splitlines() if log.exists() else []
#     assert not [c for c in calls if c.startswith("run ")], result.stdout
#     if not has_line(r"^skip wezterm:", result.stdout):  # no WezTerm app: the suite never reaches the section
#         assert "WSL bridge and zsh hook: left out under --fast" in result.stdout, result.stdout


# @pytest.mark.skipif(sys.platform != "darwin", reason="only macOS has the app sections to skip")
# def test_a_missing_app_is_a_skip_that_only_strict_fails():
#     env = {"WEZTERM_BIN": "/nonexistent/wezterm"}
#     result = run("--fast", "--wezterm", env=env)
#     assert has_line(r"^skip wezterm: missing: .+\) [0-9]+s$", result.stdout), "the reason, then the duration"
#     assert result.returncode == 0
#     assert "0 passed, 0 failed, 1 skipped" in result.stdout
#     strict = run("--strict", "--fast", "--wezterm", env=env)
#     assert strict.returncode == 1
#     assert "strict: wezterm skipped" in strict.stdout


BRIDGE = RUN.parents[1] / "wezterm/tests/wsl_bridge.sh"


def test_the_wsl_bridge_check_without_an_engine_is_a_note_that_only_strict_fails(tmp_path):
    log = tmp_path / "docker.log"
    stub(tmp_path / "docker", f'echo "$*" >> "{log}"\nexit 1')
    env = {**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    for strict in ("0", "1"):
        result = subprocess.run([BRIDGE], env={**env, "TESTS_FAST": "0", "WEZTERM_TEST_STRICT": strict},
                                capture_output=True, text=True, timeout=60, check=False)
        assert result.returncode == int(strict), result.stdout + result.stderr
        assert result.stdout.count("missing: docker") == 1, result.stdout
        assert has_line(r"^WSL BRIDGE: missing: docker \(", result.stdout), result.stdout
    assert log.read_text().splitlines() == ["info", "info"]


ITERM2, WEZTERM = (RUN.parents[1] / name / "tests/run.sh" for name in ("iterm2", "wezterm"))
ADAPTERS = RUN.parents[1] / "skills/hooks/adapters/test.sh"


# A Pi 400 starts pwsh and these runners far slower than a Mac; 10 s cut real runs short there.
def one_file(runner: Path, file: str, **env: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([runner, file], env={**os.environ, "TESTS_FAST": "0", **env}, capture_output=True, text=True,
                          timeout=60, check=False)


@pytest.mark.parametrize(("runner", "file", "status", "section"), [
    (ITERM2, "iterm2/tests/logic_test.py", 0, "== iTerm2 mapping"),
    (ITERM2, "iterm2/tests/added_test.py", 2, None),
    (WEZTERM, "wezterm/tests/added_test.lua", 2, None),
], ids=["known-section", "unknown-iterm2", "unknown-wezterm"])
def test_terminal_runner_dispatches_one_file(scoped, runner, file, status, section):
    repo, _ = scoped
    if runner == WEZTERM:
        copy_wezterm_runner(repo)
    else:
        target = repo / runner.relative_to(ROOT)
        target.parent.mkdir(parents=True)
        shutil.copy2(runner, target)
    tools = repo.parent / "bin"
    log = tools / "python.log"
    stub(tools / "python3", f'echo "$*" >> "{log}"')
    result = one_file(repo / runner.relative_to(ROOT), file, PATH=f"{tools}{os.pathsep}{os.environ['PATH']}")
    assert result.returncode == status, result.stdout + result.stderr
    assert [line for line in result.stdout.splitlines() if line.startswith("== ")] == ([section] if section else [])
    if section is None:
        assert f"no section runs {file}" in result.stderr
        assert not log.exists()
    else:
        assert log.read_text().splitlines() == [f"-B -I {repo / file}"]


# @pytest.mark.skipif(sys.platform != "darwin", reason="only a Mac is missing the app; another OS never has it")
# def test_one_app_test_file_without_the_app_is_a_note_that_only_strict_fails():
#     plain = one_file(WEZTERM, "wezterm/tests/links_test.lua", WEZTERM_BIN="/nonexistent/wezterm", WEZTERM_TEST_STRICT="0")
#     assert (plain.returncode, "== links: skipped (no WezTerm app" in plain.stdout) == (0, True), plain.stdout
#     strict = one_file(WEZTERM, "wezterm/tests/links_test.lua", WEZTERM_BIN="/nonexistent/wezterm", WEZTERM_TEST_STRICT="1")
#     assert (strict.returncode, "== links: skipped (no WezTerm app" in strict.stdout) == (1, True), strict.stdout


@pytest.mark.parametrize(("suite", "syntax", "floor"), [
    ("wsl", "shell syntax", 41),
    pytest.param("windows", "powershell syntax", 13, marks=pytest.mark.slow),
])
def test_container_suite_checks_are_units_inside_their_suite(suite, syntax, floor):
    if suite == "wsl":
        command = [str(ROOT / "wsl/tests/run.sh"), "--list"]
    elif pwsh := shutil.which("pwsh"):
        command = [pwsh, "-NoProfile", "-File", str(ROOT / "windows/tests/run.ps1"), "-List"]
    else:
        pytest.skip("pwsh is needed to verify the Windows runner's actual -List output")
    # boundary reason: read the suite runner's actual platform-specific listing
    listed = subprocess.run(command, capture_output=True, text=True, timeout=60, check=True).stdout.split()
    units = [unit for unit in tomllib.loads((ROOT / "test-impact.toml").read_text())["unit"]
             if unit.get("inside") == suite]
    globs = [glob for unit in units for glob in unit.get("files", ())]
    assert [file for file in listed if not any(fnmatch.fnmatchcase(file, glob) for glob in globs)] == []
    assert len(listed) >= floor
    assert [unit["name"] for unit in units if "name" in unit] == [syntax]


def test_strict_reaches_the_wezterm_suite_as_wezterm_test_strict(scoped):
    repo, run_sh = scoped
    suite = repo / "wezterm/tests/run.sh"
    suite.parent.mkdir(parents=True)
    stub(suite, 'echo "bridge strict=${WEZTERM_TEST_STRICT-unset}"')
    app = repo.parent / "wezterm"
    stub(app, "")
    for flags, strict in (((), 0), (("--strict",), 1)):
        result, _ = run_sh(*flags, "--wezterm", WEZTERM_BIN=str(app))
        assert result.returncode == 0 and f"bridge strict={strict}" in result.stdout, result.stdout


def test_bootstrap_without_uv_is_a_missing_skip(scoped):
    repo, run_sh = scoped
    tools = repo.parent / "bin"
    (tools / "uv").unlink()
    for name in ("bash", "dirname", "mktemp", "cat", "rm"):
        found = shutil.which(name)
        assert found is not None
        (tools / name).symlink_to(found)
    for flags, status in (((), 0), (("--strict",), 1)):
        result, _ = run_sh(*flags, "--bootstrap", PATH=str(tools))
        assert result.returncode == status, result.stdout
        assert has_line(r"^skip bootstrap: missing: uv \(Brewfile\) [0-9]+s$", result.stdout), result.stdout


def test_runner_keeps_the_pytest_summary_and_clears_calling_pane(scoped):
    repo, run_sh = scoped
    tools = repo.parent / "bin"
    pane = {"HERDR_ENV": "1", "HERDR_PANE_ID": "w1:p1", "DOTFILES_HERDR_HOST": "wezterm",
            "TERM_PROGRAM": "herdr", "TMUX": "/tmp/t,1,0", "TMUX_PANE": "%1", "WEZTERM_PANE": "7"}
    summary = [
        "=========================== short test summary info ============================",
        "FAILED skills/a/test_a.py::test_one - boom",
        "FAILED skills/a/test_a.py::test_two - boom",
        "ERROR skills/b/test_b.py::test_three - setup",
        "2 failed, 9 passed, 1 error in 4.2s",
    ]
    reported = tools / "pytest-summary"
    reported.write_text("\n".join(["traceback line 29", *summary]) + "\n")
    stub(tools / "uv", f'env > "{tools / "env"}"\ncat "{reported}"\nexit 1')
    result, _ = run_sh("--skills", **pane)
    assert result.returncode == 1, result.stdout
    assert has_line(r"^fail skills [0-9]+s$", result.stdout), result.stdout
    assert all(line in result.stdout.splitlines() for line in summary), result.stdout
    assert "traceback line 29" not in result.stdout
    names = {line.partition("=")[0] for line in (tools / "env").read_text().splitlines()}
    assert names.isdisjoint(pane), sorted(names & pane.keys())

    reported.write_text("crash line 0\ncrash line 1\ncrash line 2\ncrash line 3\ncrash line 4\n")
    result, _ = run_sh("--skills")
    assert result.returncode == 1, result.stdout
    assert "crash line 0" not in result.stdout and "crash line 1" not in result.stdout, result.stdout
    assert all(f"crash line {n}" in result.stdout for n in (2, 3, 4)), result.stdout


@pytest.fixture
def wsl_runner(scoped):
    repo, _ = scoped
    tests = repo / "wsl/tests"
    tests.mkdir(parents=True)
    shutil.copy2(ROOT / "wsl/tests/run.sh", tests / "run.sh")
    for name in ("test_first.py", "test_second.py", "agent_live.py", "other_test.py"):
        (tests / name).touch()
    tools = repo.parent / "bin"
    for name in ("jq", "zsh", "tmux", "node"):
        stub(tools / name, "exit 0")
    stub(tools / "uname", "echo Linux")

    def invoke(*args):
        return subprocess.run(["bash", str(tests / "run.sh"), "--strict", *args], cwd=repo.parent,
                              env={**os.environ, "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}"},
                              capture_output=True, text=True, timeout=60, check=False)

    return repo, tools, invoke


def test_wsl_runner_rejects_invalid_shared_library_before_tests(wsl_runner):
    repo, tools, invoke = wsl_runner
    library = repo / "utils/lib/broken.sh"
    library.parent.mkdir(parents=True)
    library.write_text("if then\n")
    result = invoke("--no-shared")
    assert result.returncode == 1, result.stdout + result.stderr
    assert f"syntax error: {library}" in result.stderr
    assert not (tools.parent / "uv.log").exists(), result.stdout


@pytest.mark.parametrize(("check_status", "shared"), [(0, False), (1, True)], ids=["native", "shared-failure"])
def test_wsl_runner_runs_parallel_pytest_then_every_ubuntu_check(wsl_runner, check_status, shared):
    repo, tools, invoke = wsl_runner
    tests = repo / "wsl/tests"
    log = tools / "calls"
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
    result = invoke(*([] if shared else ["--no-shared"]))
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
        ["python3", ["-B", "-I", "tests/terminal/tmux_wsl_test.py"]], *ubuntu_checks], calls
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
    for filename in ("run.sh", "host_env.sh", "caller_env.txt", "failure_names.sh"):
        shutil.copy2(RUN.parent / filename, repo / "tests" / filename)
    (repo / "tests/terminal_bindings_test.py").touch()
    shutil.copytree(RUN.parent / "suites", repo / "tests/suites")
    (repo / "skills/hooks/adapters").mkdir(parents=True)
    shutil.copy2(ADAPTERS, repo / "skills/hooks/adapters/test.sh")
    for host in ("omp", "opencode"):
        adapter = repo / "skills/hooks/adapters" / host
        adapter.mkdir()
        (adapter / "merge-gate.test.ts").touch()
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
    """A repo holding run.sh and the suite files, with a fake uv that logs its arguments.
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
                                env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                                     "TESTS_SCOPE": "0", **extra_env},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False)
        calls = log.read_text().splitlines() if log.exists() else []
        # A suite may run pytest more than once (bootstrap keeps the e2e tier in its own pass); keep every
        # call, one per line, so a test of the plain run can see that nothing was filtered out.
        grouped: dict[str, list[str]] = {}
        for call in calls:
            grouped.setdefault("skills" if "--import-mode=importlib" in call else "bootstrap", []).append(call)
        return result, {suite: "\n".join(rows) for suite, rows in grouped.items()}

    return repo, run_sh


def test_fast_all_runs_only_fast_tiers_without_starting_container_or_adapter_hosts(scoped):
    repo, run_sh = scoped
    select_suites(repo, "bootstrap", "wezterm", "wsl", "windows", "skills", "adapters")
    tools = repo.parent / "bin"
    calls = tools / "unexpected"
    for tool in ("docker", "pwsh", "omp", "opencode"):
        stub(tools / tool, f'echo {tool} >> "{calls}"\nexit 1')
    install_container_runner(repo)
    setup_wezterm(repo, tools)
    for host in ("Linux", "Darwin"):
        stub(tools / "uname", f"echo {host}")
        result, uv_calls = run_sh("--fast", "--all", WEZTERM_BIN=str(repo / "missing-app"))
        assert result.returncode == 0, result.stdout
        assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
        assert all(" -m not e2e and not slow " in call for call in uv_calls.values()), uv_calls
        assert has_line(r"^left out: e2e and slow tests \(--fast\)", result.stdout), result.stdout
        for suite in ("wsl", "windows", "adapters"):
            assert has_line(rf"^skip {suite}: left out under --fast .* [0-9]+s$", result.stdout), result.stdout
        assert "WSL bridge and zsh hook: left out under --fast" in result.stdout, result.stdout
        assert not calls.exists(), result.stdout
        if host == "Linux":
            assert has_line(r"^pass wezterm [0-9]+s$", result.stdout), result.stdout
            assert "links: skipped (no WezTerm app" in result.stdout, result.stdout
            for section in ("Herdr frontend and generated config", "codex notify", "opencode plugin"):
                assert f"== {section}" in result.stdout, result.stdout

    for suite in ("bootstrap", "skills"):
        result, uv_calls = run_sh(f"--{suite}")
        assert result.returncode == 0, result.stdout
        calls = uv_calls[suite].splitlines()
        # A plain run keeps every tier: the fast filter names neither marker, and bootstrap's two passes
        # cover everything (not e2e, then e2e).
        assert all("not e2e and not slow" not in call for call in calls), uv_calls
        assert all(" -n auto " in call for call in calls), result.stdout
        assert "left out" not in result.stdout, result.stdout
        if suite == "bootstrap":
            assert any(" -m not e2e " in call for call in calls), uv_calls
            assert any(" -m e2e " in call for call in calls), uv_calls
        else:
            assert "e2e" not in uv_calls[suite] and "slow" not in uv_calls[suite], uv_calls


def copy_wezterm_runner(repo: Path) -> Path:
    suite = repo / "wezterm/tests"
    suite.mkdir(parents=True)
    for filename in ("run.sh", "run_dispatch.sh", "wsl_bridge.sh"):
        shutil.copy2(ROOT / "wezterm/tests" / filename, suite / filename)
    stub(suite / "reap.sh", "")
    return suite


def setup_wezterm(repo: Path, tools: Path) -> None:
    suite = copy_wezterm_runner(repo)
    stub(suite / "codex_notify_test.sh", "echo '1 passed, 0 failed'")
    stub(tools / "node", "echo 'PLUGIN TEST: ok'; echo 'OMP NOTIFY TEST: ok'")
    # Keep the shared fake uv log for bootstrap/skills assertions free of headless WezTerm calls.
    uv = tools / "uv"
    uv.rename(tools / "record-uv")
    stub(uv, f'[ "$2" != --frozen ] || exit 0\nexec "{tools / "record-uv"}" "$@"')


def test_invalid_runner_modes_stop_before_any_suite(scoped):
    _, run_sh = scoped
    invalid = [
        ("--changed",), ("--changed=HEAD",), ("--fast", "--e2e"), ("--bogus",),
        ("--fast", "--wsl"), ("--fast", "--windows"), ("--fast", "--adapters"), ("--all",),
    ]
    for args in invalid:
        result, uv_calls = run_sh(*args)
        assert (result.returncode, uv_calls) == (2, {}), (args, result.stdout)
        assert has_line(r"^usage: tests/run\.sh ", result.stdout), (args, result.stdout)
        assert "--changed" not in result.stdout, result.stdout


def fs_answer(repo: Path, fs: str) -> None:
    """What run.sh reads for the repo root: `stat -f -c %T`, answered as fs."""
    stat = repo.parent / "bin" / "stat"
    stat.write_text(f"#!/bin/sh\necho {fs}\n")
    stat.chmod(0o755)


@pytest.mark.parametrize("fs", ["v9fs", "drvfs"], ids=["wsl2", "wsl1"])
def test_a_checkout_on_a_windows_drive_is_refused_before_any_suite(scoped, fs):
    # drvfs crosses the VM boundary per file: the same fast tier took 62.7 s there and 20.2 s on ext4, so a time
    # measured there is the mount's, not the suite's.
    repo, run_sh = scoped
    fs_answer(repo, fs)
    result, uv_calls = run_sh("--bootstrap")
    assert result.returncode == 2, result.stdout
    assert uv_calls == {}, "a refused run started a suite"
    assert f"refused: {repo} is on a Windows drive ({fs})" in result.stdout, result.stdout
    assert "~/dotfiles" in result.stdout


def test_a_checkout_on_the_linux_filesystem_runs(scoped):
    repo, run_sh = scoped
    fs_answer(repo, "ext2/ext3")
    result, uv_calls = run_sh("--bootstrap")
    assert has_line(r"^pass bootstrap [0-9]+s$", result.stdout), result.stdout
    assert list(uv_calls) == ["bootstrap"], result.stdout


def suites_run_serial() -> bool:
    """What tests/run.sh decides from /proc/meminfo: under 6 GiB the suites run in turn."""
    try:
        total = next(line.split()[1] for line in Path("/proc/meminfo").read_text().splitlines()
                     if line.startswith("MemTotal:"))
    except (OSError, StopIteration):
        return False
    return int(total) < 6_000_000


@pytest.mark.parametrize("args", [(), ("--strict",)], ids=["plain", "strict"])
def test_suites_print_in_order_and_overlap_only_on_a_big_host(scoped, args):
    # Each fake suite looks for the other's running marker; on a host under 6 GiB it starts only
    # after the other finished, so the marker is gone and the run is in turn, as the Pi needs.
    repo, run_sh = scoped
    marks = repo.parent / "marks"
    marks.mkdir()
    for me, other in (("a1", "b1"), ("b1", "a1")):
        (repo / f"tests/suites/{me}.sh").write_text(
            f'run_{me}() {{ touch "{marks}/{me}-running"\n'
            f'  for _ in $(seq 10); do [[ -e "{marks}/{other}-running" ]] && {{ touch "{marks}/overlap"; break; }}; sleep 0.1; done\n'
            f'  rm -f "{marks}/{me}-running"; echo {me}-out; }}\n')
    select_suites(repo, "a1", "b1")
    result, _ = run_sh(*args)
    assert result.returncode == 0, result.stdout
    assert result.stdout.index("a1-out") < result.stdout.index("b1-out"), "output keeps the suite order"
    assert has_line(r"^pass a1 [0-9]+s$", result.stdout) and has_line(r"^pass b1 [0-9]+s$", result.stdout), result.stdout
    assert (marks / "overlap").exists() != suites_run_serial(), result.stdout


def test_a_suite_with_no_run_function_fails_instead_of_passing(scoped):
    # A suite named with no tests/suites/<name>.sh runs nothing, so "pass" would be a green run of no tests.
    repo, run_sh = scoped
    select_suites(repo, "bootstrap", "gone")
    result, uv_calls = run_sh()
    assert list(uv_calls) == ["bootstrap"], result.stdout
    assert has_line(r"^fail gone [0-9]+s$", result.stdout), result.stdout
    assert "tests/suites/gone.sh defines no run_gone" in result.stdout, result.stdout
    assert result.returncode == 1, result.stdout


def test_nothing_collected_passes_under_fast_and_fails_otherwise(scoped):
    # red-first: exempt pytest exit 5 under --fast is kept; only the invocation lost --changed
    # A skills file that is all slow tests collects nothing once --fast filters it: pytest exits 5.
    repo, run_sh = scoped
    (repo.parent / "bin/uv").write_text('#!/bin/sh\necho "no tests ran"\nexit 5\n')
    select_suites(repo, "bootstrap", "skills")
    result, _ = run_sh("--fast", "--all")
    assert result.returncode == 0, result.stdout
    assert has_line(r"^pass skills [0-9]+s$", result.stdout) and has_line(r"^pass bootstrap [0-9]+s$", result.stdout), result.stdout
    result, _ = run_sh("--skills")
    assert result.returncode == 1, result.stdout
    assert has_line(r"^fail skills [0-9]+s$", result.stdout), result.stdout



def fake_hosts(bin_dir: Path, *hosts: str) -> str:
    """PATH holding only the system tools and a fake <host> per name, each recording its env, argv and cwd."""
    bin_dir.mkdir(exist_ok=True)
    for host in hosts:
        (bin_dir / host).write_text(f'#!/bin/sh\necho "{host} BUN_BE_BUN=$BUN_BE_BUN $* in $PWD" >> "{bin_dir}/calls"\n')
        (bin_dir / host).chmod(0o755)
    return f"{bin_dir}{os.pathsep}/usr/bin{os.pathsep}/bin"


def test_the_adapter_runner_runs_each_file_on_its_host_and_skips_a_missing_one(tmp_path):
    path = fake_hosts(tmp_path, "omp")
    files = ["skills/hooks/adapters/omp/merge-gate.test.ts", "skills/hooks/adapters/opencode/merge-gate.test.ts"]
    result = subprocess.run([ADAPTERS, *files], env={**os.environ, "PATH": path}, capture_output=True, text=True,
                            timeout=30, check=False)
    assert result.returncode == 3, result.stdout + result.stderr
    assert "skip skills/hooks/adapters/opencode/merge-gate.test.ts: missing: opencode" in result.stdout
    skills = ADAPTERS.parents[2]
    assert (tmp_path / "calls").read_text() == f"omp BUN_BE_BUN=1 test hooks/adapters/omp/merge-gate.test.ts in {skills}\n"


def test_the_adapter_runner_refuses_a_file_no_host_runs():
    result = subprocess.run([ADAPTERS, "skills/hooks/adapters/codex/test_merge_gate.py"], capture_output=True, text=True,
                            timeout=30, check=False)
    assert (result.returncode, "no host runs skills/hooks/adapters/codex/test_merge_gate.py" in result.stderr) == (2, True)


def test_the_adapters_suite_runs_outside_fast_and_strict_fails_a_missing_host(scoped, tmp_path):
    _, run_sh = scoped
    bin_dir = tmp_path / "bin"
    path = fake_hosts(bin_dir, "omp")
    result, _ = run_sh("--adapters", PATH=path)
    assert has_line(r"^skip adapters: missing: opencode [0-9]+s$", result.stdout) and result.returncode == 0, result.stdout
    assert [line.split(" in ")[0] for line in (bin_dir / "calls").read_text().splitlines()] == [
        "omp BUN_BE_BUN=1 test hooks/adapters/omp/merge-gate.test.ts"]
    result, _ = run_sh("--strict", "--adapters", PATH=path)
    assert result.returncode == 1 and "strict: adapters skipped (missing: opencode)" in result.stdout, result.stdout
    fake_hosts(bin_dir, "opencode")
    result, _ = run_sh("--adapters", PATH=path)
    assert has_line(r"^pass adapters [0-9]+s$", result.stdout), result.stdout
