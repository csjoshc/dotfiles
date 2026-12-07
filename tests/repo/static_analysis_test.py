"""The pre-commit ruff, mypy and edit-check hooks must run for Python in any tree, and mypy's own file
list must cover first-party skills code.

A hook with a `files` pattern that leaves a tree out runs for no commit that touches only that tree.
"""
import re
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PYTHON_HOOKS = ("ruff", "mypy", "edit-check")
# av/ was the tree a pattern left out, conftest.py sits in no tree, and the last is in no list yet.
ANYWHERE = ("av/av.py", "conftest.py", "a_tree_added_later/module.py")


def sees(hook: str, path: str) -> bool:
    """Whether pre-commit hands `path` to a hook with this body: its `files` and `exclude` patterns."""
    files, exclude = (re.search(rf"^\s+{key}: (\S+)$", hook, re.M) for key in ("files", "exclude"))
    return not (files and not re.search(files.group(1), path)) and not (exclude and re.search(exclude.group(1), path))


@pytest.fixture(scope="module")
def hooks():
    config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    return dict(re.findall(r"- id: ([\w-]+)\n(.*?)(?=\n      - id: |\Z)", config, re.S))


@pytest.mark.pure
def test_pre_commit_python_hooks_run_for_python_in_any_tree(hooks):
    for name in PYTHON_HOOKS:
        assert "types: [python]" in hooks[name], name
        for path in ANYWHERE:
            assert sees(hooks[name], path), f"the {name} hook never runs for {path}"


@pytest.mark.pure
def test_shellcheck_judges_a_file_with_what_it_sources(hooks):
    # Without -x the verdict depended on which files pre-commit batched together.
    entry = re.search(r"^\s+entry: (.+)$", hooks["shellcheck"], re.M)
    assert entry and "-x" in entry[1].split()


@pytest.mark.pure
def test_a_hook_that_starts_python_runs_in_pre_commits_environment(hooks):
    # macOS has no python on PATH, but pre-commit's environment provides one.
    for name, body in hooks.items():
        if re.search(r"^\s+entry: python ", body, re.M):
            assert "language: python" in body, name


@pytest.mark.pure
def test_mypy_config_covers_skills():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "skills" in config["tool"]["mypy"]["files"]


@pytest.mark.pure
def test_complexity_ratchet_compares_python_and_javascript_in_one_batch(hooks):
    ratchet = hooks["complexity-ratchet"]
    assert "require_serial: true" in ratchet
    assert "types_or: [python, javascript, jsx]" in ratchet
    name = re.search(r"^\s+name: (.+)$", ratchet, re.M)
    assert name and "av/avlib" not in name[1]
