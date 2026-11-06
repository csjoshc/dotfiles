"""The pre-commit ruff/mypy hooks and mypy config must cover first-party skills code.

Vendored skills stay out: those are upstream copies, not ours to lint or type.
A new first-party tree belongs in the same two places.
"""
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class StaticAnalysisCoverageTest(unittest.TestCase):
    def test_pre_commit_ruff_and_mypy_cover_skills(self):
        config = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
        hooks = re.findall(r"- id: (ruff|mypy)\n(.*?)(?=\n      - id: |\Z)", config, re.S)
        self.assertEqual([name for name, _ in hooks], ["ruff", "mypy"])
        for name, body in hooks:
            files = re.search(r"files: (\S+)", body)
            self.assertIsNotNone(files, name)
            assert files is not None
            self.assertIn("skills", files.group(1), name)
            self.assertIn(r"exclude: ^skills/\.vendor/", body, name)

    def test_mypy_config_covers_skills_and_skips_vendor(self):
        config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        mypy = config["tool"]["mypy"]
        self.assertIn("skills", mypy["files"])
        self.assertEqual(mypy["exclude"], r"^skills/\.vendor/")
