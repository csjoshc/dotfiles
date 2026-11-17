#!/usr/bin/env python3
"""Reject staged functions whose Ruff cyclomatic complexity exceeds their prior score."""
from __future__ import annotations

import ast
import json
import re
import subprocess
import sys


def names(source: str) -> dict[int, tuple[str, int]]:
    result: dict[int, tuple[str, int]] = {}
    counts: dict[str, int] = {}

    def visit(node: ast.AST, parent: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            parent = f"{parent}.{node.name}" if parent else node.name
            if not isinstance(node, ast.ClassDef):
                counts[parent] = counts.get(parent, 0) + 1
                result[node.lineno] = (parent, counts[parent])
        for child in ast.iter_child_nodes(node):
            visit(child, parent)

    visit(ast.parse(source), "")
    return result


def scores(path: str, source: str) -> dict[tuple[str, int], int]:
    functions = names(source)
    command = ["ruff", "check", "--isolated", "--select", "C901", "--output-format", "json",
               "--stdin-filename", path, "-"]
    run = subprocess.run(command, input=source, capture_output=True, text=True, check=False)
    if run.returncode not in (0, 1):
        raise RuntimeError(f"ruff failed for {path}: {run.stderr.strip()}")
    result = {}
    for item in json.loads(run.stdout):
        match = re.search(r"\((\d+) > \d+\)", item["message"])
        if not match or item["location"]["row"] not in functions:
            raise RuntimeError(f"cannot interpret Ruff complexity result for {path}")
        result[functions[item["location"]["row"]]] = int(match.group(1))
    return result


def source(revision: str) -> str | None:
    run = subprocess.run(["git", "show", revision], capture_output=True, text=True, check=False)
    return run.stdout if run.returncode == 0 else None


def main(paths: list[str]) -> int:
    failed = False
    for path in paths:
        staged = source(f":{path}")
        if staged is None:
            raise RuntimeError(f"cannot read staged file: {path}")
        previous = source(f"HEAD:{path}")
        before = scores(path, previous) if previous is not None else {}
        for (name, ordinal), score in scores(path, staged).items():
            old = before.get((name, ordinal), 10)
            if score > old:
                print(f"{path}: {name} complexity increased from {old} to {score} (limit 10)")
                failed = True
    return int(failed)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, SyntaxError, ValueError, RuntimeError) as exc:
        print(f"complexity ratchet: {exc}", file=sys.stderr)
        sys.exit(2)
