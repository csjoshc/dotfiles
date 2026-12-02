import ast
import importlib
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
todo = importlib.import_module("todo")
SKILLS = Path(__file__).resolve().parents[2]
pytestmark = pytest.mark.pure


def test_manual_mode_uses_the_same_bookkeeping_commands_as_auto():
    text = (SKILLS / "todo/SKILL.md").read_text()
    manual = text.split("## Manual\n", 1)[1].split("\n## ", 1)[0]
    for command in ("status", "dispatch", "record", "brief", "land"):
        assert f"todo.py {command}" in manual
    assert "write the dispatch fields" not in manual
    assert "set the gate's Stage" not in manual


def test_ticket_field_contract_matches_the_helpers_owned_fields():
    text = (SKILLS / "shared/TICKET_CONTRACT.md").read_text()
    contract = text.split("## Fields the orchestrator writes\n", 1)[1].split("\n## Body", 1)[0]
    fields = set(re.findall(r"^- `([A-Za-z-]+):", contract, re.M))
    assert fields == todo.OWNED_KEYS




































def _sibling_imports(path: Path, modules: set[str]) -> set[str]:
    edges: set[str] = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            edges.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            edges.add(node.module.split(".")[0])
    return (edges & modules) - {path.stem}




