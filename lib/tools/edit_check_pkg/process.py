from __future__ import annotations

import ast
import io
import re
import tokenize
from collections.abc import Iterator
from pathlib import Path

from .header import Finding

PROCESS_CALLS = {
    "subprocess.run", "subprocess.Popen", "subprocess.call", "subprocess.check_call",
    "subprocess.check_output", "os.system", "os.popen", "asyncio.create_subprocess_exec",
    "asyncio.create_subprocess_shell",
}
SUBPROCESS_ATTRS = {"run", "Popen", "call", "check_call", "check_output"}
OS_PROCESS_ATTRS = {"system", "popen"}
ASYNCIO_ATTRS = {"create_subprocess_exec", "create_subprocess_shell"}
PROCESS_TIERS = {"pytest.mark.slow", "pytest.mark.timing", "pytest.mark.e2e"}
BOUNDARY_REASON = re.compile(r"# boundary reason:\s*\S")


def pytest_file(rel: Path) -> bool:
    return rel.suffix == ".py" and (rel.stem.startswith("test_") or rel.stem.endswith("_test"))


def direct_process_calls(test: ast.FunctionDef | ast.AsyncFunctionDef) -> Iterator[int]:
    for node in ast.walk(test):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Attribute):
            continue
        if not isinstance(node.func.value, ast.Name):
            continue
        if f"{node.func.value.id}.{node.func.attr}" in PROCESS_CALLS:
            yield node.lineno


def process_findings(rel: Path, source: str) -> list[Finding]:
    """Flag direct process launches in pytest cases. Helpers need review at their call sites."""
    if not pytest_file(rel):
        return []
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []  # The Python syntax check owns parse errors.
    explained = {
        token.start[0] for token in tokenize.generate_tokens(io.StringIO(source).readline)
        if token.type == tokenize.COMMENT and BOUNDARY_REASON.match(token.string)
    }
    found = []
    for test in ast.walk(tree):
        if not isinstance(test, (ast.FunctionDef, ast.AsyncFunctionDef)) or not test.name.startswith("test_"):
            continue
        marks = (mark.func if isinstance(mark, ast.Call) else mark for mark in test.decorator_list)
        if any(ast.unparse(mark) in PROCESS_TIERS for mark in marks):
            continue
        for line in direct_process_calls(test):
            if explained.isdisjoint({line - 1, line}):
                found.append(Finding(rel.as_posix(), line, "TESTPROC",
                                     "mark the test slow, timing or e2e, or add a boundary reason"))
    return found


def edited_process_findings(root: Path, rel: Path) -> list[Finding]:
    return process_findings(rel, (root / rel).read_text(encoding="utf-8")) if pytest_file(rel) else []
