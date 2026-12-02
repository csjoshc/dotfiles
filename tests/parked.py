#!/usr/bin/env python3
"""Runs the test bodies this repo keeps parked as comments, in parallel, without touching the live gate.

A parked test is a contiguous run of `#` lines holding `def test`. This uncomments those runs in a
detached worktree of HEAD, keeps the files that still parse, and runs each file in its own pytest
process, several at a time, with a hard timeout. `tests/run.sh` is untouched: a body that no longer
matches the code is a report here, not a red gate. A file whose parked block stops parsing when
uncommented is listed and left out, never half-restored.
"""

from __future__ import annotations

import argparse
import ast
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path

PARKED_TEST = re.compile(r"^(\s*)#\s*(?:async\s+)?def test", re.MULTILINE)
STRIP = re.compile(r"^(\s*)#\s?(.*)$")
TEST_DEF = (ast.FunctionDef, ast.AsyncFunctionDef)
TIMEOUT = 124


@dataclass(frozen=True)
class Result:
    path: str
    code: int
    seconds: float
    output: str

    @property
    def summary(self) -> str:
        lines = [line.strip() for line in self.output.splitlines() if line.strip()]
        for line in reversed(lines):
            if re.search(r"\d+ (passed|failed|error|skipped|xfailed|xpassed)", line):
                return line
        return lines[-1] if lines else ""


def tracked_python(root: Path) -> list[str]:
    done = subprocess.run(
        ["git", "-C", str(root), "ls-files", "*.py"], capture_output=True, text=True, check=True
    )
    return done.stdout.splitlines()


def parked_runs(lines: list[str]) -> list[tuple[int, int]]:
    """Ranges of contiguous comment lines, each holding at least one commented test def."""
    runs: list[tuple[int, int]] = []
    index = 0
    while index < len(lines):
        if not PARKED_TEST.match(lines[index]):
            index += 1
            continue
        start = index
        while start > 0 and lines[start - 1].lstrip().startswith("#"):
            start -= 1
        end = index
        while end + 1 < len(lines) and lines[end + 1].lstrip().startswith("#"):
            end += 1
        runs.append((start, end))
        index = end + 1
    return runs


def unparked_text(text: str) -> tuple[str | None, str]:
    """The file with every parked run uncommented, or None and why the result is not Python."""
    lines = text.splitlines()
    runs = parked_runs(lines)
    if not runs:
        return None, "no parked block"
    for start, end in runs:
        for number in range(start, end + 1):
            match = STRIP.match(lines[number])
            if match:
                lines[number] = match.group(1) + match.group(2)
    candidate = "\n".join(lines) + "\n"
    try:
        ast.parse(candidate)
    except SyntaxError as error:
        return None, f"line {error.lineno}: {error.msg}"
    return candidate, ""


def test_defs(text: str) -> int:
    return sum(
        1
        for node in ast.walk(ast.parse(text))
        if isinstance(node, TEST_DEF) and node.name.startswith("test")
    )


def make_tree(root: Path) -> Path:
    base = root / ".worktrees"
    base.mkdir(exist_ok=True)
    tree = Path(tempfile.mkdtemp(prefix="parked-", dir=base))
    tree.rmdir()
    subprocess.run(
        ["git", "-C", str(root), "worktree", "add", "--detach", str(tree), "HEAD"], check=True
    )
    return tree


def run_file(tree: Path, relative: str, logs: Path, timeout: int, extra: list[str]) -> Result:
    (logs / "basetemp").mkdir(parents=True, exist_ok=True)
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-q",
        "-p",
        "no:cacheprovider",
        "--basetemp",
        str(logs / "basetemp" / relative.replace("/", "_")),
        relative,
        *extra,
    ]
    log = logs / f"{relative.replace('/', '_')}.log"
    started = time.monotonic()
    # The log is a file, not a pipe: a parked test that leaves a daemon holding stdout would
    # otherwise keep the pipe open after pytest finished, and a finished file would read as a timeout.
    with log.open("w", encoding="utf-8") as handle:
        process = subprocess.Popen(
            command,
            cwd=tree,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            code = TIMEOUT
            handle.write(f"\ntimed out after {timeout}s\n")
    seconds = time.monotonic() - started
    output = log.read_text(encoding="utf-8", errors="replace")
    if code == TIMEOUT:
        return Result(relative, code, seconds, output)
    return Result(relative, code, seconds, output)


def collect(root: Path, needle: str) -> tuple[dict[str, str], list[tuple[str, str]], int]:
    """Every file with a parked block: the ones that unpark cleanly, and the ones left alone."""
    restored: dict[str, str] = {}
    broken: list[tuple[str, str]] = []
    parked_files = 0
    for relative in tracked_python(root):
        if needle and needle not in relative:
            continue
        text = (root / relative).read_text(encoding="utf-8", errors="replace")
        if not PARKED_TEST.search(text):
            continue
        parked_files += 1
        unparked, reason = unparked_text(text)
        if unparked is None:
            broken.append((relative, reason))
        else:
            restored[relative] = unparked
    return restored, broken, parked_files


def run_all(
    tree: Path, restored: dict[str, str], logs: Path, workers: int, timeout: int, extra: list[str]
) -> tuple[list[Result], float]:
    started = time.monotonic()
    results: list[Result] = []
    with ThreadPoolExecutor(max_workers=workers) as pool:
        pending = {
            pool.submit(run_file, tree, relative, logs, timeout, extra): relative
            for relative in sorted(restored)
        }
        for finished, done in enumerate(as_completed(pending), 1):
            results.append(done.result())
            if finished % 40 == 0:
                print(f"  {finished}/{len(restored)} files", flush=True)
    return results, time.monotonic() - started


def report(results: list[Result], took: float, logs: Path) -> int:
    passed = [result for result in results if result.code == 0]
    timed_out = [result for result in results if result.code == TIMEOUT]
    failed = [result for result in results if result.code not in (0, TIMEOUT)]
    print(
        f"\nparked run: {len(passed)} files pass, {len(failed)} fail, "
        f"{len(timed_out)} timed out in {took:.0f}s"
    )
    for result in sorted(failed + timed_out, key=lambda item: item.path):
        kind = "timeout" if result.code == TIMEOUT else f"exit {result.code}"
        print(f"  {kind}: {result.path} ({result.summary or 'no summary'})")
    print(f"per-file logs: {logs}")
    return 0 if not failed and not timed_out else 1


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--list", action="store_true", help="report the parked corpus and exit")
    parser.add_argument("--keep", action="store_true", help="keep the worktree and print its path")
    parser.add_argument("--workers", type=int, default=8, help="files run at once (default: 8)")
    parser.add_argument("--timeout", type=int, default=120, help="seconds per file (default: 120)")
    parser.add_argument("--filter", default="", help="only files whose path contains this text")
    parser.add_argument("pytest_args", nargs=argparse.REMAINDER, help="passed to pytest after --")
    args = parser.parse_args()

    restored, broken, parked_files = collect(root, args.filter)
    defs = sum(test_defs(body) for body in restored.values())
    print(f"parked: {parked_files} files; unparked: {len(restored)} files, {defs} test defs")
    for relative, reason in broken:
        print(f"  left parked: {relative} ({reason})")
    if args.list:
        return 0
    if not restored:
        print("nothing to run", file=sys.stderr)
        return 2

    tree = make_tree(root)
    logs = Path(tempfile.mkdtemp(prefix="parked-logs-"))
    extra = [arg for arg in args.pytest_args if arg != "--"]
    try:
        for relative, body in restored.items():
            (tree / relative).write_text(body, encoding="utf-8")
        print(
            f"running {len(restored)} files, {args.workers} at once, {args.timeout}s each",
            flush=True,
        )
        results, took = run_all(tree, restored, logs, args.workers, args.timeout, extra)
    finally:
        if args.keep:
            print(f"worktree kept at {tree}")
        else:
            subprocess.run(
                ["git", "-C", str(root), "worktree", "remove", "--force", str(tree)],
                check=False,
                capture_output=True,
            )

    return report(results, took, logs)


if __name__ == "__main__":
    sys.exit(main())
