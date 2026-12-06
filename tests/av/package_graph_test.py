"""avlib's packages and top-level modules import one another without a loop: each subpackage or module
of avlib is a node, each absolute `avlib.X` import an edge, and no set of nodes reaches one another.
The nodes are packages: a loop between modules inside one package is the coupling pre-commit hook's job.
Pure: the tree is read as text, and the loops are found by lib/tools/coupling.py's `cycles`."""  # link-ok: base package owns the repository tooling

import ast
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "lib/tools"))
import coupling  # noqa: E402  # link-ok: base package owns the repository tooling

pytestmark = pytest.mark.pure

AVLIB = REPO / "av" / "avlib"


def _node(path: Path) -> str:
    return path.relative_to(AVLIB).with_suffix("").parts[0]


def _reads(tree: ast.AST) -> set[str]:
    """The avlib nodes an absolute import in `tree` names."""
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names |= {alias.name.split(".")[1] for alias in node.names if alias.name.startswith("avlib.")}
        elif isinstance(node, ast.ImportFrom) and not node.level and node.module:
            if node.module == "avlib":
                names |= {alias.name for alias in node.names}
            elif node.module.startswith("avlib."):
                names.add(node.module.split(".")[1])
    return names


def _graph() -> dict[str, set[str]]:
    links: dict[str, set[str]] = {}
    for path in AVLIB.rglob("*.py"):
        if path.parent == AVLIB and path.name == "__init__.py":
            continue
        node = _node(path)
        links.setdefault(node, set()).update(_reads(ast.parse(path.read_text())) - {node})
    return links


def test_no_avlib_packages_import_one_another_in_a_loop():
    links = _graph()
    assert {"act", "board", "routes", "views"} <= set(links), "the reader found avlib's packages"
    assert coupling.cycles(links, sorted(links)) == []
