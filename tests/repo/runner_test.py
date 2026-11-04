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
    # Only what run.sh needs before its uv check.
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
    assert run("--changed", "--wsl").returncode == 2  # the plan would replace the suite list


@pytest.fixture
def scoped(tmp_path):
    """A repo holding run.sh and scope.py with a three-group map and a fake uv that logs its arguments.
    Returns the repo and a function that runs run.sh there."""
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    for name in ("run.sh", "scope.py"):
        shutil.copy2(RUN.parent / name, repo / "tests" / name)
    (repo / "tests/suites.toml").write_text(
        'untested = ["docs/*"]\n\n'
        '[repo]\ntests = ["tests/repo"]\nalways = true\n\n'
        '[bootstrap]\ntests = ["tests/bootstrap"]\nshell = true\ncovers = ["lib/*"]\n\n'
        '[bootstrap.files]\n"tests/bootstrap/a_test.py" = ["tools/a.py"]\n\n'
        '[skills]\nsuite = "skills"\ncovers = ["lib/*"]\n\n'
        '[skills.files]\n"skills/a/test_a.py" = ["skills/a/*"]\n"skills/b/test_b.py" = ["skills/b/*"]\n')
    (repo / "tools").mkdir()
    (repo / "tools/dt.py").write_text("")  # dt lint runs first in run_bootstrap
    for name in ("a", "b"):
        (repo / "skills" / name).mkdir(parents=True)
        (repo / "skills" / name / f"test_{name}.py").write_text("")
    # The e2e suite leaves a mark outside the repo, where it is no change for --changed to see.
    for name, body in (("tidy_test.sh", ""), ("slow_test.sh", f'touch "{tmp_path}/slow-ran"\n')):
        (repo / "tests" / name).write_text(f'#!/bin/sh\n{body}echo "{name}: 1 passed, 0 failed"\n')
        (repo / "tests" / name).chmod(0o755)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    log = tmp_path / "uv.log"
    (bin_dir / "uv").write_text(f'#!/bin/sh\necho "$*" >> "{log}"\necho "1 passed"\n')
    (bin_dir / "uv").chmod(0o755)
    for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false",
                                                 "commit", "-qm", "base"]):
        subprocess.run(["git", "-C", str(repo), *args], capture_output=True, timeout=30, check=True)

    def run_sh(*args: str) -> tuple[subprocess.CompletedProcess[str], dict[str, str]]:
        """run.sh's output and its uv calls, keyed by the suite that made each."""
        log.unlink(missing_ok=True)
        result = subprocess.run([str(repo / "tests/run.sh"), *args],
                                env={**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"},
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=120, check=False)
        calls = log.read_text().splitlines() if log.exists() else []
        return result, {("skills" if "--import-mode=importlib" in c else "bootstrap"): c for c in calls}

    return repo, run_sh


def test_changed_with_nothing_changed_runs_nothing(scoped):
    _, run_sh = scoped
    result, uv_calls = run_sh("--changed=HEAD")
    assert (result.returncode, uv_calls) == (0, {})
    assert "changed: nothing differs from HEAD; nothing to run" in result.stdout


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


def test_changed_leaves_out_e2e_and_a_plain_run_keeps_it(scoped):
    repo, run_sh = scoped
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert sorted(uv_calls) == ["bootstrap", "skills"], result.stdout
    assert all(" -m not e2e " in call for call in uv_calls.values()), uv_calls
    assert has_line(r"^changed: left out e2e: tests marked e2e \(bootstrap, skills\)$", result.stdout), result.stdout
    for suite in ("bootstrap", "skills"):
        result, uv_calls = run_sh(f"--{suite}")
        assert "e2e" not in uv_calls[suite] and "left out" not in result.stdout, result.stdout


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
    (repo / "tools/a.py").write_text("x\n")
    result, uv_calls = run_sh("--changed=HEAD")
    assert uv_calls["bootstrap"].split()[-2:] == ["tests/bootstrap/a_test.py", "tests/repo"], result.stdout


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


def test_changed_runs_only_the_unmarked_shell_suites(scoped):
    repo, run_sh = scoped
    slow_ran = repo.parent / "slow-ran"
    (repo / "lib").mkdir()
    (repo / "lib/a.sh").write_text("x\n")
    result, _ = run_sh("--changed=HEAD")
    assert "== tidy_test.sh" in result.stdout and "== slow_test.sh" not in result.stdout, result.stdout
    assert not slow_ran.exists(), "--changed started the e2e suite"
    assert has_line(r"^changed: left out e2e: .*slow_test\.sh$", result.stdout), result.stdout
    result, _ = run_sh("--bootstrap")
    assert "== slow_test.sh" in result.stdout and slow_ran.exists(), result.stdout
