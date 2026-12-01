"""The board's and routes' modules (`avlib/act/`, `avlib/board/`, `avlib/routes/`) read each other, and the modules beside them, only
through public names, and so do the modules that call them: a change inside one cannot break another with
nothing in its public face saying so. A module may read its own underscore names, and a package's
`__init__` counts as one more module. Pure: the tree is read as text."""

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

AV = Path(__file__).resolve().parents[2] / "av"
BOARD = ("avlib.act", "avlib.board", "avlib.routes")  # the packages whose reads, and whose names, are checked


def _module(path: Path) -> str:
    parts = list(path.relative_to(AV).with_suffix("").parts)
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


MODULES = {_module(p) for p in (AV / "avlib").rglob("*.py")}


def _private(name: str) -> bool:
    return name.startswith("_") and not name.startswith("__")


def _in_board(module: str) -> bool:
    return any(module == p or module.startswith(p + ".") for p in BOARD)


def _imports(tree: ast.AST, own: str):
    """(the modules each local name is, the underscore names imported by name from another module)."""
    bound: dict[str, str] = {}
    named: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.startswith("avlib"):
                    bound[alias.asname or "avlib"] = alias.name if alias.asname else "avlib"
        elif isinstance(node, ast.ImportFrom) and (node.module or "").startswith("avlib"):
            for alias in node.names:
                if f"{node.module}.{alias.name}" in MODULES:
                    bound[alias.asname or alias.name] = f"{node.module}.{alias.name}"
                elif _private(alias.name) and node.module != own:
                    named.append((node.lineno, str(node.module), alias.name))
    return bound, named


def _attribute(node: ast.Attribute, bound: dict[str, str]) -> tuple[str, str] | None:
    """(the module, the name past it) an attribute chain reads, when it starts at a module."""
    chain: list[str] = []
    base: ast.expr = node
    while isinstance(base, ast.Attribute):
        chain.append(base.attr)
        base = base.value
    if not isinstance(base, ast.Name) or base.id not in bound:
        return None
    chain.reverse()
    module, i = bound[base.id], 0
    while i < len(chain) and f"{module}.{chain[i]}" in MODULES:
        module, i = f"{module}.{chain[i]}", i + 1
    # Read once, from the chain's outermost node: the one whose last name is the first past the modules.
    return (module, chain[i]) if i == len(chain) - 1 else None


def _reads(path: Path):
    """(line, owning module, name) of each underscore name of another module that `path` reads."""
    own, tree = _module(path), ast.parse(path.read_text())
    bound, named = _imports(tree, own)
    yield from named
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and (read := _attribute(node, bound)):
            module, name = read
            if _private(name) and module != own:
                yield node.lineno, module, name


def test_the_board_and_its_callers_read_no_private_name_of_another_module():
    files = sorted((AV / "avlib").rglob("*.py")) + sorted(AV.glob("*.py"))
    assert any(_module(p).startswith("avlib.act.") for p in files), "the act modules moved: no file was checked"
    found = [
        f"{p.relative_to(AV)}:{line} reads {owner}.{name}"
        for p in files
        for line, owner, name in _reads(p)
        if _in_board(_module(p)) or _in_board(owner)
    ]
    assert found == []
