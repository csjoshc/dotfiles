import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).with_name("complexity_ratchet.py")
sys.path.insert(0, str(HOOK.parent))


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


def hook(root, *options):
    """Run the hook once with its entry's options and every staged path that still exists.

    With `require_serial: true` on its pre-commit entry, pre-commit hands all staged Python files
    to one run.
    """
    staged = git(root, "diff", "--cached", "--name-only", "--diff-filter=d").stdout.split()
    return subprocess.run(["python3", str(HOOK), *options, *staged], cwd=root, capture_output=True, text=True)


LINE_LIMIT = ("--max-lines", "5", "--lines-path", "pkg/*.py")


def module(lines):
    return "".join(f"x{n} = {n}\n" for n in range(lines))


def stage(root, path, lines):
    (root / path).write_text(module(lines))
    git(root, "add", path)
    (root / path).write_text("")  # The hook must count the index, not the working tree.


def staged_module(root, path, lines, at_head=None):
    """A repository where `path` is staged with `lines` lines; HEAD has it with `at_head`, or not at all."""
    git(root, "init", "-q")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / path).parent.mkdir(parents=True)
    if at_head is not None:
        stage(root, path, at_head)
    git(root, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "base", "--allow-empty")
    stage(root, path, lines)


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






























def js_function(branches, name="run"):
    body = "".join(f"  if (v === {n}) return {n};\n" for n in range(branches))
    return f"export function {name}(v) {{\n{body}  return 0;\n}}\n"




















