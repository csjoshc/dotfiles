import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("complexity_ratchet.py")


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def function(branches):
    return "def run(value):\n" + "".join(f"    if value == {n}: return {n}\n" for n in range(branches)) + "    return 0\n"


@pytest.mark.slow
def test_staged_complexity_may_not_increase_above_the_limit(tmp_path):
    git(tmp_path, "init", "-q")
    git(tmp_path, "config", "user.name", "Test")
    git(tmp_path, "config", "user.email", "test@example.invalid")
    source = tmp_path / "sample.py"
    source.write_text(function(11))
    git(tmp_path, "add", "sample.py")
    git(tmp_path, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")
    source.write_text(function(12))
    git(tmp_path, "add", "sample.py")
    source.write_text(function(2))  # The hook must inspect the index, not the working tree.
    result = subprocess.run(["python3", str(HOOK), "sample.py"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "run" in result.stdout and "12" in result.stdout

    source.write_text(function(10))
    git(tmp_path, "add", "sample.py")
    result = subprocess.run(["python3", str(HOOK), "sample.py"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_new_complex_function_is_blocked(tmp_path):
    git(tmp_path, "init", "-q")
    source = tmp_path / "new.py"
    source.write_text(function(10))
    git(tmp_path, "add", "new.py")
    result = subprocess.run(["python3", str(HOOK), "new.py"], cwd=tmp_path, capture_output=True, text=True)
    assert result.returncode == 1
    assert "complexity increased from 10 to 11" in result.stdout
