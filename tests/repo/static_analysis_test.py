"""The pre-commit ruff, mypy and edit-check hooks must run for Python in any tree, and mypy's own file
list must cover first-party skills code.

A hook with a `files` pattern that leaves a tree out runs for no commit that touches only that tree.
"""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PYTHON_HOOKS = ("ruff", "mypy", "edit-check")
# av/ was the tree a pattern left out, conftest.py sits in no tree, and the last is in no list yet.
ANYWHERE = ("av/av.py", "conftest.py", "a_tree_added_later/module.py")


def sees(hook: str, path: str) -> bool:
    """Whether pre-commit hands `path` to a hook with this body: its `files` and `exclude` patterns."""
    files, exclude = (re.search(rf"^\s+{key}: (\S+)$", hook, re.M) for key in ("files", "exclude"))
    return not (files and not re.search(files.group(1), path)) and not (exclude and re.search(exclude.group(1), path))


class StaticAnalysisCoverageTest(unittest.TestCase):
    def test_pre_commit_python_hooks_run_for_python_in_any_tree(self):
        config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        hooks = dict(re.findall(r"- id: ([\w-]+)\n(.*?)(?=\n      - id: |\Z)", config, re.S))
        for name in PYTHON_HOOKS:
            self.assertIn("types: [python]", hooks[name], name)
            for path in ANYWHERE:
                self.assertTrue(sees(hooks[name], path), f"the {name} hook never runs for {path}")

    def test_mypy_config_covers_skills(self):
        # red-first: exempt preservation check; the vendor exclude it also asserted went with the vendored tree
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn("skills", config["tool"]["mypy"]["files"])
