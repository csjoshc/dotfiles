#!/usr/bin/env python3
"""test_smell.py: flag tests that cannot fail, and tests that repeat another test.

Three rules, all decidable from the source alone. Anything needing judgement about whether the
expectation is *correct* is red_first.py's job, not this one.

  no-assert       a test function with no assertion in its body
  vacuous-assert  an assertion whose operands make it tautological: `assert True`,
                  `assert total == total`, `self.assertEqual(total, total)`
  duplicate-body  two test functions with identical bodies once the name and docstring go

A test that asserts through a helper gets `# test-smell: exempt <reason>` inside its body.

Exit 0 clean, 1 findings, 2 could not run. JSON on stdout; a summary line on stderr.
"""
from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
from pathlib import Path

SKIP_DIRS = {
    ".git", ".venv", "venv", "env", "node_modules", "__pycache__", ".worktrees", ".vendor",
    ".agent-local", "build", "dist", "htmlcov", ".mypy_cache", ".pytest_cache", ".ruff_cache",
}
EXEMPT = re.compile(r"#\s*test-smell:\s*exempt\b\s*(.*)$")
# Calls that assert through a name instead of the `assert` statement.
ASSERT_CALLS = {"fail", "raises", "warns"}
# Assertions that are true by construction when both operands are the same expression.
SAME_OPERAND_CALLS = {"assertEqual", "assertIs"}
CONTRADICTION_CALLS = {"assertNotEqual", "assertIsNot"}


def dump(node: ast.AST) -> str:
    return ast.dump(node, include_attributes=False)


def is_test_name(name: str) -> bool:
    return name.startswith("test_")


def call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Attribute):
        return func.attr
    if isinstance(func, ast.Name):
        return func.id
    return ""


def const_truth(node: ast.AST) -> bool | None:
    """True or False when the expression's truthiness is already decided, else None."""
    if isinstance(node, ast.Constant):
        return bool(node.value)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        inner = const_truth(node.operand)
        return None if inner is None else not inner
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return bool(node.elts)
    if isinstance(node, ast.Dict):
        return bool(node.keys)
    return None


def vacuous_assert(node: ast.AST) -> bool:
    """An `assert` statement that holds whatever the code does."""
    if not isinstance(node, ast.Assert):
        return False
    if const_truth(node.test) is True:
        return True
    subject = node.test
    if isinstance(subject, ast.Compare) and len(subject.ops) == 1:
        # Eq over the same expression is a tautology on everything except NaN.
        if isinstance(subject.ops[0], (ast.Eq, ast.Is)):
            return dump(subject.left) == dump(subject.comparators[0])
    return False


def vacuous_call(node: ast.AST) -> bool:
    """`self.assertEqual(x, x)` and friends, or a constant passed to assertTrue/assertFalse."""
    if not isinstance(node, ast.Call):
        return False
    name = call_name(node)
    if name in SAME_OPERAND_CALLS | CONTRADICTION_CALLS and len(node.args) == 2:
        return dump(node.args[0]) == dump(node.args[1])
    if name in ("assertTrue", "assertFalse") and len(node.args) == 1:
        truth = const_truth(node.args[0])
        return truth is not None and truth == (name == "assertTrue")
    return False


def has_assertion(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            return True
        if isinstance(child, ast.Call):
            name = call_name(child)
            if name.startswith("assert") or name in ASSERT_CALLS:
                return True
    return False


def iter_tests(module: ast.Module):
    """Module-level and class-level test functions; nested helpers are not tests."""
    for node in module.body:
        children = node.body if isinstance(node, ast.ClassDef) else [node]
        for child in children:
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)) and is_test_name(child.name):
                yield child


def body_key(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    body = list(fn.body)
    first = body[0] if body else None
    if (
        isinstance(first, ast.Expr)
        and isinstance(first.value, ast.Constant)
        and isinstance(first.value.value, str)
    ):
        body = body[1:]
    return ast.dump(ast.Module(body=body, type_ignores=[]), include_attributes=False)


def exempt_reason(lines: list[str], fn: ast.AST) -> str | None:
    end = getattr(fn, "end_lineno", fn.lineno)
    for line in lines[fn.lineno - 1:end]:
        found = EXEMPT.search(line)
        if found:
            return found.group(1).strip() or "no reason given"
    return None


def python_files(root: Path) -> list[Path]:
    """Test files under root, pruned while walking.

    `rglob` walks `.venv` and `node_modules` before SKIP_DIRS can filter them, and the default
    `.` invocation has no upper bound on how many files that is.
    """
    if root.is_file():
        return [root] if root.suffix == ".py" else []
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        here = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames
                             if d not in SKIP_DIRS and not (here / d).is_symlink())
        found.extend(here / name for name in sorted(filenames)
                     if name.endswith(".py")
                     and (name.startswith("test_") or name.endswith("_test.py"))
                     and not (here / name).is_symlink())
    return found


def scan(paths: list[Path]) -> dict:
    findings: list[dict] = []
    errors: list[dict] = []
    seen: list[tuple[str, str, str, str]] = []  # (body_key, file, test, line)
    scanned = 0
    for path in paths:
        try:
            source = path.read_text(encoding="utf-8")
            module = ast.parse(source, filename=str(path))
        except (OSError, SyntaxError, UnicodeDecodeError) as exc:
            errors.append({"file": str(path), "error": f"{type(exc).__name__}: {exc}"})
            continue
        scanned += 1
        lines = source.splitlines()
        for fn in iter_tests(module):
            where = {"file": str(path), "line": fn.lineno, "test": fn.name}
            if exempt_reason(lines, fn):
                continue
            reasons = [n for n in ast.walk(fn) if vacuous_assert(n) or vacuous_call(n)]
            if reasons:
                findings.append({**where, "rule": "vacuous-assert",
                                 "detail": "outcome is fixed by the operands, not the code"})
            elif not has_assertion(fn):
                findings.append({**where, "rule": "no-assert",
                                 "detail": "no assertion: it passes unless the call raises"})
            seen.append((body_key(fn), str(path), fn.name, str(fn.lineno)))
    by_body: dict[str, list[tuple[str, str, str]]] = {}
    for key, file, name, line in seen:
        by_body.setdefault(key, []).append((file, name, line))
    for members in by_body.values():
        if len(members) < 2:
            continue
        for file, name, line in members:
            others = [f"{f}:{ln} {n}" for f, n, ln in members if (f, n) != (file, name)]
            findings.append({"rule": "duplicate-body", "file": file, "line": int(line),
                             "test": name, "detail": "same body as " + ", ".join(others)})
    findings.sort(key=lambda f: (f["file"], f["line"], f["rule"]))
    counts = {"no-assert": 0, "vacuous-assert": 0, "duplicate-body": 0}
    for finding in findings:
        counts[finding["rule"]] += 1
    return {
        "verdict": "FLAGGED" if findings else "CLEAN",
        "counts": counts,
        "files_scanned": scanned,
        "findings": findings,
        "errors": errors,
    }


EPILOG = """\
  python3 test_smell.py skills/tdd/scripts/test_test_smell.py   one file
  python3 test_smell.py tests                                    a tree, skipping .venv and friends
  python3 test_smell.py                                         ./tests if present, else this tree

A finding means the test cannot do its job, so delete it or make it assert something:
red_first.py answers the next question, whether the expectation is the right one.
A test that asserts through a helper keeps `# test-smell: exempt <reason>` in its body.
unittest's assertX methods, pytest.raises, pytest.fail and any name starting with `assert`
count as assertions. Only exact duplicates count: same body, different name.
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0], epilog=EPILOG,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("paths", nargs="*", help="files or directories (default: ./tests, else .)")
    args = parser.parse_args(argv)

    roots = [Path(p) for p in args.paths] or [Path("tests") if Path("tests").is_dir() else Path(".")]
    missing = [str(p) for p in roots if not p.exists()]
    if missing:
        print(json.dumps({"verdict": "ERROR", "error": f"no such path: {', '.join(missing)}"}, indent=2))
        print(f"test-smell: ERROR: no such path: {', '.join(missing)}", file=sys.stderr)
        return 2

    files = [f for root in roots for f in python_files(root)]
    report = scan(files)
    print(json.dumps(report, indent=2))
    for finding in report["findings"]:
        print(f"test-smell: {finding['file']}:{finding['line']} {finding['test']}: "
              f"{finding['rule']}: {finding['detail']}", file=sys.stderr)
    for error in report["errors"]:
        print(f"test-smell: could not parse {error['file']}: {error['error']}", file=sys.stderr)
    summary = ", ".join(f"{v} {k}" for k, v in report["counts"].items() if v) or "no findings"
    print(f"test-smell: {report['verdict']}: {summary} across {report['files_scanned']} files",
          file=sys.stderr)
    if report["errors"]:
        return 2
    return 1 if report["findings"] else 0


if __name__ == "__main__":
    sys.exit(main())
