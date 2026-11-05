import re
import subprocess
import sys
from pathlib import Path

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import spawn_profile  # noqa: E402

SUITE = "import subprocess\n\n\ndef test_starts_three():\n    for cmd in (['true'], ['true'], ['git', '--version']):\n        subprocess.run(cmd, capture_output=True)\n\n\ndef test_starts_none():\n    pass\n"


def profile(tmp_path: Path) -> str:
    (tmp_path / "sample_test.py").write_text(SUITE)
    proc = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "spawn_profile",
                           "-p", "no:xdist", "-p", "no:randomly", "--rootdir", str(tmp_path), str(tmp_path / "sample_test.py")],
                          cwd=tmp_path, env={"PATH": "/usr/bin:/bin:/opt/homebrew/bin", "PYTHONPATH": str(HERE), "HOME": str(tmp_path)},
                          capture_output=True, text=True, timeout=60, check=False)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


# The two tests below run pytest itself, so they are slow tests.
@pytest.mark.slow
def test_it_counts_each_process_and_names_the_command_and_the_test(tmp_path: Path):
    out = profile(tmp_path)
    assert "spawn profile: 3 processes" in out, out
    assert re.search(r"\s2x\s+[\d.]+ ms\s+true$", out, re.M), out
    assert re.search(r"\s1x\s+[\d.]+ ms\s+git$", out, re.M), out
    assert re.search(r"\s3x\s+[\d.]+ ms\s+sample_test\.py::test_starts_three$", out, re.M), out


@pytest.mark.slow
def test_a_test_that_starts_nothing_is_not_listed(tmp_path: Path):
    assert "test_starts_none" not in profile(tmp_path)


def test_git_is_named_by_its_subcommand_not_by_the_directory_after_dash_c():
    assert spawn_profile._label(["git", "-C", "/tmp/pytest-0/test_x0/repo", "status"]) == "git status"
    assert spawn_profile._label(["git", "-c", "core.hooksPath=/dev/null", "-C", "repo", "commit", "-qm", "x"]) == "git commit"
