"""In the board package and the agent client each name means one thing: `runs` is the run-record
module (`avlib.runs`) and the run records under `data["runs"]`, never a function or parameter of
`avlib.board` — its views are `tabs` — and in `avlib.acp` a request from the agent is the method
`Agent._asked` while the statuses asked of the server's API are `_from_server`. A cleanup audit of
the board work found each of `runs` and `_asked` standing for two things at once, so this check
keeps it so. Pure."""

import ast
from pathlib import Path

import pytest

pytestmark = pytest.mark.pure

PACKAGES = Path(__file__).resolve().parents[2] / "av" / "avlib"


def _params(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    """Every name one of the node's parameters binds, *args and **kwargs included."""
    args = node.args
    names = [a.arg for a in (*args.posonlyargs, *args.args, *args.kwonlyargs)]
    return names + [a.arg for a in (args.vararg, args.kwarg) if a is not None]


def test_runs_and_asked_each_mean_one_thing():
    board = sorted(PACKAGES.joinpath("board").glob("*.py"))
    acp = sorted(PACKAGES.joinpath("acp").glob("*.py"))
    assert board and acp, "a package of avlib went away: the check must be pointed at its files"
    found = []
    for path in board:
        # In board, `runs` is the avlib module and the data key alone: no function, no parameter.
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                node.name == "runs" or "runs" in _params(node)
            ):
                found.append(f"board/{path.name}:{node.lineno}")
    for path in acp:
        # In acp, `_asked` is the method of one agent's request; asking the server is `_from_server`.
        tree = ast.parse(path.read_text())
        found += [
            f"acp/{path.name}:{node.lineno}"
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_asked"
        ]
    assert not found, f"a name with two meanings is back: {', '.join(found)}"
