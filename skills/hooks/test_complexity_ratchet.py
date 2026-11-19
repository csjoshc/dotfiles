import subprocess
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("complexity_ratchet.py")


def git(root, *args):
    return subprocess.run(["git", *args], cwd=root, check=True, capture_output=True, text=True)


def function(branches):
    return "def run(value):\n" + "".join(f"    if value == {n}: return {n}\n" for n in range(branches)) + "    return 0\n"


KEPT = "\n\ndef kept():\n    return 1\n"


def moved_from(root):
    """A repository whose one commit is a.py: run() at complexity 11, and kept()."""
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "a.py").write_text(function(10) + KEPT)
    git(root, "add", "a.py")
    git(root, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base")


def hook(root):
    """Run the hook as pre-commit does: on the staged paths that still exist."""
    staged = git(root, "diff", "--cached", "--name-only", "--diff-filter=d").stdout.split()
    return subprocess.run(["python3", str(HOOK), *staged], cwd=root, capture_output=True, text=True)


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


@pytest.mark.slow
@pytest.mark.parametrize("left", [None, KEPT], ids=["deleted", "changed"])
def test_a_function_moved_unchanged_keeps_its_score(tmp_path, left):
    moved_from(tmp_path)
    (tmp_path / "b.py").write_text(function(10))
    if left is None:
        (tmp_path / "a.py").unlink()
    else:
        (tmp_path / "a.py").write_text(left)
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_a_function_changed_in_its_move_is_held_to_the_limit(tmp_path):
    # red-first: exempt preservation; a new path was already held to 10, and a changed body still is
    moved_from(tmp_path)
    (tmp_path / "a.py").unlink()
    (tmp_path / "b.py").write_text(function(11))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "b.py: run complexity increased from 10 to 12 (limit 10)" in result.stdout


@pytest.mark.slow
def test_a_copy_takes_no_score_from_a_file_the_commit_leaves_alone(tmp_path):
    # red-first: exempt preservation; a new path was already held to 10, and a copy still is
    moved_from(tmp_path)
    (tmp_path / "b.py").write_text(function(10))
    git(tmp_path, "add", "-A")
    result = hook(tmp_path)
    assert result.returncode == 1
    assert "b.py: run complexity increased from 10 to 11 (limit 10)" in result.stdout
