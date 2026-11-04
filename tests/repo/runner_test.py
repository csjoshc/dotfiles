"""tests/run.sh's result reporting: every suite ends as pass, fail or skip with a reason, then its
duration, and --strict turns a missing-prerequisite skip into a failure so CI cannot pass by not running.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

RUN = Path(__file__).resolve().parents[1] / "run.sh"


def run(*args: str, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run([str(RUN), *args], env={**os.environ, **(env or {})}, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, timeout=120, check=False)


def has_line(pattern: str, out: str) -> bool:
    return re.search(pattern, out, re.MULTILINE) is not None


@pytest.mark.skipif(sys.platform == "linux", reason="the wsl suite runs for real on Linux")
def test_the_wsl_suite_off_linux_is_an_unsupported_skip_even_under_strict():
    result = run("--wsl")
    assert has_line(r"^skip wsl: unsupported \(.+\) [0-9]+s$", result.stdout), "the reason, then the duration"
    assert result.returncode == 0
    assert run("--strict", "--wsl").returncode == 0


def test_a_missing_app_is_a_skip_that_only_strict_fails():
    env = {"WEZTERM_BIN": "/nonexistent/wezterm"}
    result = run("--wezterm", env=env)
    assert has_line(r"^skip wezterm: missing: .+\) [0-9]+s$", result.stdout), "the reason, then the duration"
    assert result.returncode == 0
    assert "0 passed, 0 failed, 1 skipped" in result.stdout
    strict = run("--strict", "--wezterm", env=env)
    assert strict.returncode == 1
    assert "strict: wezterm skipped" in strict.stdout


def test_bootstrap_without_uv_is_a_missing_skip(tmp_path):
    # Only what run.sh needs before its uv check. If the check regresses, the shell suites still find no
    # mktemp or rm: tidy_test.sh with a failed mktemp takes the cwd as its temp dir and rm -rf's it.
    for tool in ("bash", "dirname"):
        found = shutil.which(tool)
        assert found, f"no {tool} on PATH"
        (tmp_path / tool).symlink_to(found)
    env = {"PATH": str(tmp_path)}
    result = run("--bootstrap", env=env)
    assert has_line(r"^skip bootstrap: missing: uv", result.stdout), result.stdout
    assert result.returncode == 0
    assert run("--strict", "--bootstrap", env=env).returncode == 1


def test_a_pass_and_a_fail_end_with_the_seconds_they_ran(tmp_path):
    # A fake uv stands in for the skills suite's pytest run, so pass and fail cost no real tests.
    uv = tmp_path / "uv"
    env = {"PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"}
    uv.write_text("#!/bin/sh\nexit 0\n")
    uv.chmod(0o755)
    assert has_line(r"^pass skills [0-9]+s$", run("--skills", env=env).stdout)
    uv.write_text("#!/bin/sh\nsleep 1\nexit 1\n")
    assert has_line(r"^fail skills [1-9][0-9]*s$", run("--skills", env=env).stdout)


def test_an_unknown_flag_exits_2():
    assert run("--bogus").returncode == 2
    assert run("--changed=").returncode == 2


@pytest.fixture
def scoped(tmp_path):
    """A repo holding run.sh and scope.py with a two-group map, and a fake uv that logs its arguments."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    for name in ("run.sh", "scope.py"):
        shutil.copy2(RUN.parent / name, repo / "tests" / name)
    (repo / "tests/suites.toml").write_text('untested = ["docs/*"]\n\n[repo]\ntests = ["tests/repo"]\nalways = true\n\n'
                                            '[bootstrap]\ntests = ["tests/bootstrap"]\nshell = true\ncovers = ["lib/*"]\n')
    (repo / "tools").mkdir()
    (repo / "tools/dt.py").write_text("")  # dt lint runs first in run_bootstrap
    (repo / "tests/tidy_test.sh").write_text('#!/bin/sh\necho "TIDY TEST: 1 passed, 0 failed"\n')  # one shell suite
    (repo / "tests/tidy_test.sh").chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "uv").write_text(f'#!/bin/sh\necho "$*" >> "{tmp_path}/uv.log"\necho "1 passed"\n')
    (bin_dir / "uv").chmod(0o755)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                                                 "commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=30, check=True)

    def run_changed() -> tuple[subprocess.CompletedProcess[str], list[str]]:
        result = subprocess.run([str(repo / "tests/run.sh"), "--changed=HEAD"],
                                env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False)
        log = tmp_path / "uv.log"
        return result, log.read_text().splitlines() if log.exists() else []

    return repo, run_changed


def test_changed_with_nothing_changed_runs_nothing(scoped):
    _, run_changed = scoped
    result, uv_calls = run_changed()
    assert (result.returncode, uv_calls) == (0, [])
    assert "changed: nothing differs from HEAD; nothing to run" in result.stdout


def test_changed_runs_only_the_mapped_pytest_paths_and_shell_suites_only_when_mapped(scoped):
    repo, run_changed = scoped
    (repo / "docs").mkdir()
    (repo / "docs/a.md").write_text("x\n")
    result, uv_calls = run_changed()
    assert [c.split()[-1] for c in uv_calls] == ["tests/repo"], result.stdout
    assert "== tidy_test.sh" not in result.stdout and has_line(r"^pass bootstrap", result.stdout), result.stdout
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, uv_calls = run_changed()
    assert uv_calls[-1].split()[-2:] == ["tests/bootstrap", "tests/repo"], result.stdout
    assert "== tidy_test.sh" in result.stdout, "the bootstrap group brings the shell suites"
