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
