"""The program_clone_lease boundary: folders outside herdr/ and wsl/ import only its __all__, and __all__ is
exactly what outside folders use. tests/repo because the scan reads every Python file; as a wsl
suite check those reads sent every Python change through the container.
"""

import ast
import importlib.util
import sys
from pathlib import Path

import repo_scan

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'herdr'))
SPEC = importlib.util.spec_from_file_location('program_clone_lease', REPO / 'herdr/program_clone_lease.py')
assert SPEC and SPEC.loader
LEASE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(LEASE)


def importers_outside_herdr_and_wsl():
    """{non-test module outside herdr/ and wsl/: names it takes from program_clone_lease}."""
    found = {}
    # Only a .py file spelling program_clone_lease can import it, so git grep names the candidates;
    # the pathspecs mirror the walk's pruning (top-level tests/, herdr/ and wsl/, test files), and the
    # directory and name checks below keep the walk's any-level tests/ and dot or __ dirs out too.
    specs = ["*.py", ":(exclude)tests/**", ":(exclude)herdr/**", ":(exclude)wsl/**",
             ":(exclude)**/*_test.py", ":(exclude)**/test_*.py"]
    for rel in repo_scan.candidates("program_clone_lease", untracked=False, pathspecs=specs):
        parts = Path(rel).parts
        name, folders = parts[-1], parts[:-1]
        if name.startswith('test_') or name.endswith('_test.py'):
            continue
        if folders and folders[0] in ('herdr', 'wsl'):
            continue
        if 'tests' in folders or any(folder.startswith(('.', '__')) for folder in folders):
            continue
        text = (REPO / rel).read_text()
        tree = ast.parse(text)
        aliases = {alias.asname or alias.name for node in ast.walk(tree) if isinstance(node, ast.Import)
                   for alias in node.names if alias.name == 'program_clone_lease'}
        names = {alias.name for node in ast.walk(tree)
                 if isinstance(node, ast.ImportFrom) and node.module == 'program_clone_lease'
                 for alias in node.names}
        names |= {node.attr for node in ast.walk(tree) if isinstance(node, ast.Attribute)
                  and isinstance(node.value, ast.Name) and node.value.id in aliases}
        if names or aliases:
            found[rel] = names
    return found


def test_other_folders_import_only_public_names():
    found = importers_outside_herdr_and_wsl()
    assert set(found) >= {'iterm2/agent.py', 'wezterm/codex_hook.py', 'wezterm/wsl_bridge.py'}, found
    private = {path: names - set(LEASE.__all__) for path, names in found.items() if names - set(LEASE.__all__)}
    assert private == {}, f'add these to __all__ in herdr/program_clone_lease.py, or import them in herdr/ or wsl/ only: {private}'
    assert sorted(LEASE.__all__) == sorted(set().union(*found.values())), 'an __all__ name no other folder imports'
