#!/usr/bin/env python3
"""Reject staged functions whose cyclomatic complexity exceeds their prior score.

Python files are scored by Ruff C901; JS/JSX/MJS/CJS files are scored by a stdlib tokenizer.
With --max-lines N and --lines-path GLOB, also reject a staged file matching a glob that has more than
N lines and more than at HEAD: a file already over N may shrink or keep its length, never grow.
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import subprocess
import sys
from fnmatch import fnmatchcase
from pathlib import Path

from js_complexity import JS_EXTENSIONS
from js_complexity import analyze as _js_analyze

COMPLEXITY_LIMIT = 10


def _is_js(path: str) -> bool:
    return path.endswith(JS_EXTENSIONS)


def _supported(path: str) -> bool:
    return path.endswith(".py") or _is_js(path)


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


def scores(path: str, source: str, *, audit: bool = False) -> dict[tuple[str, int], int]:
    """The audit measures every function, including those exempted from the hook."""
    limit = 0 if audit else COMPLEXITY_LIMIT
    if _is_js(path):
        return _js_analyze(path, source, limit)[0]
    command = ["ruff", "check", "--isolated", "--select", "C901", "--output-format", "json",
               "--config", f"lint.mccabe.max-complexity={limit}", "--stdin-filename", path, "-"]
    if audit:
        command.insert(2, "--ignore-noqa")
    return _ruff_scores(path, source, command)


def _ruff_scores(path: str, source: str, command: list[str]) -> dict[tuple[str, int], int]:
    functions = names(source)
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
    import impact  # here: a top-level import would grow the import-closure test trees reach
    run = subprocess.run(["git", "show", revision], capture_output=True, text=True, check=False,
                         env=impact.cleaned_env())
    return run.stdout if run.returncode == 0 else None


def asts(source: str) -> dict[tuple[str, int], str]:
    """Each function's AST without positions, under the key names() gives it."""
    keys = names(source)
    return {keys[node.lineno]: ast.dump(node) for node in ast.walk(ast.parse(source))
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))}


def fingerprints(path: str, text: str) -> dict[tuple[str, int], str]:
    """Each function's position-free fingerprint, under the key scores() gives it."""
    if _is_js(path):
        return _js_analyze(path, text)[1]
    return asts(text)


def touched_scores(base: str = "HEAD") -> dict[tuple[tuple[str, int], str], list[int]]:
    """Lendable scores of functions that left a supported file the commit touches.

    Pre-commit names only the staged paths that still exist, so the deleted ones are listed here.
    Without rename detection a rename is its source deleted, which is the path `base` has.
    A function at `base` lends its score only when it left its file: the staged version of that path
    holds neither a complex function under that key nor the same fingerprint, and a deleted file has no
    staged version, so each of its functions has left.
    The dict answered holds a list of scores for each function key and fingerprint, so two files that
    lose identical functions lend two scores, and each run of main() takes scores out of its own
    copy of those lists.
    """
    command = ["git", "diff", "--cached", "--name-only", "--no-renames", "--diff-filter=DM", "-z"]
    if base != "HEAD":
        command.append(base)  # a bare diff already means HEAD, and works in a repo with no commit yet
    run = subprocess.run(command, capture_output=True, text=True, check=False)
    if run.returncode != 0:
        raise RuntimeError(f"cannot list staged changes: {run.stderr.strip()}")
    result: dict[tuple[tuple[str, int], str], list[int]] = {}
    for path in run.stdout.split("\0"):
        if not _supported(path):
            continue
        previous = source(f"{base}:{path}")
        if previous is None:
            raise RuntimeError(f"cannot read {base} file: {path}")
        print_of = fingerprints(path, previous)
        staged = source(f":{path}")
        held = fingerprints(path, staged) if staged is not None else {}
        kept = scores(path, staged) if staged is not None else {}
        for key, score in scores(path, previous).items():
            if key not in kept and held.get(key) != print_of[key]:
                result.setdefault((key, print_of[key]), []).append(score)
    return result


def too_long(path: str, staged: str, previous: str | None, limit: int | None, globs: list[str]) -> bool:
    """Whether a file matching a glob has more than `limit` lines and more than at HEAD; prints the failure.

    A path new in this commit has no length at HEAD, so `limit` alone holds it.
    """
    if limit is None or not any(fnmatchcase(path, glob) for glob in globs):
        return False
    lines = len(staged.splitlines())
    if lines <= max(limit, len((previous or "").splitlines())):
        return False
    print(f"{path}: {lines} lines, over the limit of {limit}")
    return True


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-lines", type=int, metavar="N", help="the line limit of a --lines-path file")
    parser.add_argument("--lines-path", action="append", default=[], metavar="GLOB",
                        help="a path --max-lines holds; `*` crosses `/`; repeatable")
    parser.add_argument("paths", nargs="*", help="the staged files, as pre-commit names them")
    args = parser.parse_args(argv)
    # A merge of main in carries main's own complexity; judge it against main's side, not the branch.
    # Imported here, so a test that imports this module to check a score reaches no git helper
    # and the import-closure ratchet does not grow by testing it.
    import merge_base

    base = merge_base.staged_main_parent(Path.cwd()) or "HEAD"
    failed = False
    pool: dict[tuple[tuple[str, int], str], list[int]] | None = None
    for path in dict.fromkeys(args.paths):
        staged = source(f":{path}")
        if staged is None:
            raise RuntimeError(f"cannot read staged file: {path}")
        previous = source(f"{base}:{path}")
        failed |= too_long(path, staged, previous, args.max_lines, args.lines_path)
        if not _supported(path):
            continue
        before = scores(path, previous) if previous is not None else {}
        staged_prints: dict[tuple[str, int], str] | None = None
        for (name, ordinal), score in scores(path, staged).items():
            old = before.get((name, ordinal))
            if old is None:
                # No score here at the base: take what a function that left its file lends, once.
                # The pop spends it, so a second staged copy in this run is held to 10.
                if pool is None:
                    pool = touched_scores(base)
                if staged_prints is None:
                    staged_prints = fingerprints(path, staged)
                lent = pool.get(((name, ordinal), staged_prints[name, ordinal]))
                old = lent.pop() if lent else COMPLEXITY_LIMIT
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
