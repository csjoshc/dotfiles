"""The program_clone_lease boundary: folders outside wsl/ import only its __all__, and __all__ is
exactly what outside folders use. tests/repo because the scan reads every Python file; as a wsl
suite check those reads sent every Python change through the container.
"""

import ast
import importlib.util
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'wsl'))
SPEC = importlib.util.spec_from_file_location('program_clone_lease', REPO / 'wsl/program_clone_lease.py')
assert SPEC and SPEC.loader
LEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LEASE)


def importers_outside_wsl():
    """{non-test module outside wsl/: names it takes from program_clone_lease}."""
    found = {}
    for directory, subdirectories, files in os.walk(REPO):
        here = Path(directory)
        subdirectories[:] = [d for d in subdirectories if not d.startswith(('.', '__'))
                             and d != 'tests' and (here, d) != (REPO, 'wsl')]
        for name in files:
            if not name.endswith('.py') or name.startswith('test_') or name.endswith('_test.py'):
                continue
            # A file that never spells program_clone_lease cannot import it; only namers get parsed.
            text = (here / name).read_text()
            if 'program_clone_lease' not in text:
                continue
            tree = ast.parse(text)
            aliases = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                       for alias in node.names if alias.name == 'program_clone_lease'}
            names = {alias.name for node in ast.walk(tree)
                     if isinstance(node, ast.ImportFrom) and node.module == 'program_clone_lease'
                     for alias in node.names}
            names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
                      and isinstance(node.value, ast.Name) and node.value.id in aliases}
            if names or aliases:
                found[(here / name).relative_to(REPO).as_posix()] = names
    return found


def test_other_folders_import_only_public_names():
    found = importers_outside_wsl()
    assert set(found) >= {'iterm2/agent.py', 'wezterm/codex_hook.py', 'wezterm/wsl_bridge.py'}, found
    private = {path: names - set(LEASE.__all__) for path, names in found.items() if names - set(LEASE.__all__)}
    assert private == {}, f'add these to __all__ in wsl/program_clone_lease.py, or import them in wsl/ only: {private}'
    assert sorted(LEASE.__all__) == sorted(set().union(*found.values())), 'an __all__ name no other folder imports'
