"""The portable reviewer must import without a desktop or worker runtime."""
import ast
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LayoutTests(unittest.TestCase):
    def test_assertions_do_not_import_platform_drivers_or_worker_fixtures(self):
        path = ROOT / 'assertions/review.py'
        tree = ast.parse(path.read_text(encoding='utf-8'))
        imports = {node.module or '' for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
        imports.update(alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names)
        self.assertFalse(any(name.split('.')[0] in {'platforms', 'subprocess', 'termios', 'ctypes'}
                             for name in imports))
        spec = importlib.util.spec_from_file_location('portable_review', path)
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.assertTrue(callable(module.evaluate))
