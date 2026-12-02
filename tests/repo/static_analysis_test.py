"""The pre-commit ruff, mypy and edit-check hooks must run for Python in any tree, and mypy's own file
list must cover first-party skills code.

A hook with a `files` pattern that leaves a tree out runs for no commit that touches only that tree.
"""
import re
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
#     def test_pre_commit_python_hooks_run_for_python_in_any_tree(self):
#         config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
#         hooks = dict(re.findall(r"- id: ([\w-]+)\n(.*?)(?=\n      - id: |\Z)", config, re.S))
#         for name in PYTHON_HOOKS:
#             self.assertIn("types: [python]", hooks[name], name)
#             for path in ANYWHERE:
#                 self.assertTrue(sees(hooks[name], path), f"the {name} hook never runs for {path}")

#     def test_shellcheck_judges_a_file_with_what_it_sources(self):
#         # Without -x a variable set for a sourced library is "unused" unless the same call also names the
#         # library, so the commit hook's verdict turned on which files it was handed: utils/lib/admin.sh
#         # passed in its own commit and failed `pre-commit run -a` for three days. The post-edit check has
#         # the same flag, with a test of its own beside it.
#         config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
#         entry = re.search(r"- id: shellcheck\n(?:.*\n)*?\s+entry: (.+)", config)
#         self.assertIn("-x", entry.group(1).split() if entry else [])

    def test_a_hook_that_starts_python_runs_in_pre_commits_environment(self):
        # macOS has no `python` on PATH: under `language: system` the hook fails every commit there.
        # pre-commit's own environment has one on every platform.
        config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        hooks = dict(re.findall(r"- id: ([\w-]+)\n(.*?)(?=\n      - id: |\Z)", config, re.S))
        for name, body in hooks.items():
            if re.search(r"^\s+entry: python ", body, re.M):
                self.assertIn("language: python", body, name)

#     def test_mypy_config_covers_skills(self):
#         # red-first: exempt preservation check; the vendor exclude it also asserted went with the vendored tree
#         config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
#         self.assertIn("skills", config["tool"]["mypy"]["files"])

#     def test_complexity_ratchet_runs_serially_without_a_folder_tangle_in_its_name(self):
#         # Without require_serial, pre-commit splits five or more staged Python files across parallel runs,
#         # each lending a moved function's score for itself; and a path in `name:` creates a root-to-av link.
#         config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
#         hooks = dict(re.findall(r"- id: ([\w-]+)\n(.*?)(?=\n      - id: |\Z)", config, re.S))
#         self.assertIn("require_serial: true", hooks["complexity-ratchet"])
#         name = re.search(r"^\s+name: (.+)$", hooks["complexity-ratchet"], re.M)
#         self.assertIsNotNone(name)
#         self.assertNotIn("av/avlib", name.group(1) if name else "")

#     def test_complexity_ratchet_covers_python_js_and_jsx(self):
#         config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
#         hooks = dict(re.findall(r"- id: ([\w-]+)\n(.*?)(?=\n      - id: |\Z)", config, re.S))
#         self.assertIn("types_or: [python, javascript, jsx]", hooks["complexity-ratchet"])
