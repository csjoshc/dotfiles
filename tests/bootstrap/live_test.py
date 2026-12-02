"""tests/live.sh gates each *_live.py module on the tools it names, not on the OS.

The modules are synthetic. The agent CLIs and tmux are absent from PATH on purpose.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
LIVE = REPO / "tests/live.sh"
TOOLS = ("python3", "bash", "grep", "basename", "dirname", "mktemp", "sed", "head", "uname")

MODULES = {
    "codex_probe_live.py": "import unittest\nclass T(unittest.TestCase):\n    def test_runs(self): pass\n",
    "plain_probe_live.py": "import unittest\nclass T(unittest.TestCase):\n    def test_runs(self): pass\n",
    "git_hooks_probe_live.py": (
        "import subprocess, unittest  # noqa: E401\n"
        "class T(unittest.TestCase):\n    def test_runs(self): subprocess.run(['tmux', '-V'])\n"
    ),
    "broken_probe_live.py": (
        "import unittest\nclass T(unittest.TestCase):\n    def test_runs(self): self.fail('no')\n"
    ),
    "helper_support.py": "import subprocess\ndef mux(): subprocess.run(['tmux', '-V'])\n",
    "indirect_probe_live.py": (
        "import unittest\nfrom helper_support import mux\n"
        "class T(unittest.TestCase):\n    def test_runs(self): mux()\n"
    ),
    "proc_probe_live.py": (
        "# live: linux-only (reads /proc)\nimport unittest\n"
        "class T(unittest.TestCase):\n    def test_runs(self): pass\n"
    ),
    "login_probe_live.py": (
        "import unittest\nclass T(unittest.TestCase):\n"
        "    def setUp(self): self.skipTest('no login')\n    def test_runs(self): pass\n"
    ),
    "adapter_probe_live.py": (
        "import unittest\nclass T(unittest.TestCase):\n"
        "    @classmethod\n    def setUpClass(cls): raise unittest.SkipTest('no adapter')\n"
        "    def test_runs(self): pass\n"
    ),
    "partial_probe_live.py": (
        "import unittest\nclass T(unittest.TestCase):\n"
        "    def test_runs(self): pass\n    def test_skips(self): self.skipTest('no login')\n"
    ),
}


@pytest.fixture
def bin_dir(tmp_path: Path) -> Path:
    path = tmp_path / "bin"
    path.mkdir()
    for name in TOOLS:
        found = shutil.which(name)
        assert found, name
        (path / name).symlink_to(found)
    return path


def write_suite(tmp_path: Path, *names: str) -> Path:
    suite = tmp_path / "suite"
    suite.mkdir()
    for name in names:
        (suite / name).write_text(MODULES[name])
    return suite


def run_live(bin_dir: Path, suite: Path, *args: str, **env_extra: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "PATH": str(bin_dir), **env_extra}
    return subprocess.run(["bash", str(LIVE), *args, str(suite)], env=env, capture_output=True, text=True, timeout=60)


def test_a_linux_only_module_follows_live_os(tmp_path: Path, bin_dir: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    suite = write_suite(tmp_path, "proc_probe_live.py")
    darwin = run_live(bin_dir, suite, LIVE_OS="Darwin")
    assert "skip proc_probe_live: linux-only (reads /proc)" in darwin.stdout.splitlines(), darwin.stdout
    linux = run_live(bin_dir, suite, LIVE_OS="Linux")
    assert any(line.startswith("pass proc_probe_live") for line in linux.stdout.splitlines()), linux.stdout


@pytest.mark.slow
def test_missing_tools_skip_a_plain_module_passes_and_a_failure_fails_the_run(tmp_path: Path, bin_dir: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    suite = write_suite(
        tmp_path, "codex_probe_live.py", "plain_probe_live.py", "git_hooks_probe_live.py",
        "broken_probe_live.py", "helper_support.py", "indirect_probe_live.py",
    )
    result = run_live(bin_dir, suite)
    out = result.stdout.splitlines()
    assert "skip codex_probe_live: missing: codex" in out, result.stdout
    assert "skip git_hooks_probe_live: missing: tmux" in out, result.stdout
    assert "skip indirect_probe_live: missing: tmux" in out, result.stdout
    assert any(line.startswith("pass plain_probe_live") for line in out), result.stdout
    assert any(line.startswith("fail broken_probe_live") for line in out), result.stdout
    assert "1 passed, 1 failed, 3 skipped" in out, result.stdout
    assert result.returncode == 1


@pytest.mark.slow
@pytest.mark.slow
def test_skips_alone_exit_0_and_strict_fails_them(tmp_path: Path, bin_dir: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    suite = write_suite(
        tmp_path, "codex_probe_live.py", "plain_probe_live.py", "git_hooks_probe_live.py",
        "helper_support.py", "indirect_probe_live.py",
    )
    plain = run_live(bin_dir, suite)
    assert plain.returncode == 0, plain.stdout
    strict = run_live(bin_dir, suite, "--strict")
    assert strict.returncode == 1, strict.stdout


@pytest.mark.slow
def test_a_module_whose_tests_all_skip_is_reported_skip(tmp_path: Path, bin_dir: Path):
    # adapter_probe skips in setUpClass, so unittest exits 0 with no test counted as run.
    suite = write_suite(tmp_path, "login_probe_live.py", "adapter_probe_live.py")
    result = run_live(bin_dir, suite)
    out = result.stdout.splitlines()
    assert "skip login_probe_live: all 1 tests skipped: no login" in out, result.stdout
    assert "skip adapter_probe_live: no test ran" in out, result.stdout
    assert "0 passed, 0 failed, 2 skipped" in out, result.stdout
    assert result.returncode == 0


@pytest.mark.slow
def test_strict_fails_a_module_whose_tests_all_skip(tmp_path: Path, bin_dir: Path):
    suite = write_suite(tmp_path, "login_probe_live.py")
    result = run_live(bin_dir, suite, "--strict")
    assert "skip login_probe_live: all 1 tests skipped: no login" in result.stdout.splitlines(), result.stdout
    assert result.returncode == 1


@pytest.mark.slow
def test_a_module_with_some_tests_run_passes(tmp_path: Path, bin_dir: Path):
    # red-first: exempt preservation: a module that ran a test passed before the log was read
    suite = write_suite(tmp_path, "partial_probe_live.py")
    result = run_live(bin_dir, suite)
    out = result.stdout.splitlines()
    assert "pass partial_probe_live" in out, result.stdout
    assert "1 passed, 0 failed, 0 skipped" in out, result.stdout
    assert result.returncode == 0


@pytest.mark.slow
def test_an_empty_suite_cannot_report_success(tmp_path: Path, bin_dir: Path):
    # red-first: exempt characterization of the shell suite this file replaced
    empty = tmp_path / "empty"
    empty.mkdir()
    result = run_live(bin_dir, empty)
    assert result.returncode != 0, result.stdout

