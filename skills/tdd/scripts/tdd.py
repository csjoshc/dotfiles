#!/usr/bin/env python3
"""tdd: the suite's fitness function, the way a linter is code style's.

`tdd budget` counts what the suites collect and fails when the suite outgrows
tests/suite-budget.toml: total cases, cases in one file, and commented-out tests.
`tdd fast` runs that check, then tests/run.sh --fast under its wall-time ceiling.

Counts, not coverage. A new test per edge case is cheap to add and expensive to keep, so a
ceiling makes each addition argue with a removal. The disabled count stops a suite from
fitting the budget by commenting tests out instead of deleting or fixing them.

Patterns this borrows: ArchUnit's fitness functions for AI-generated code (one executable
rule, a ceiling near today's number, narrow named exceptions); Shopify's test budget (the
time ceiling is what the gate enforces); test-ratchet (skipped or commented tests may not
grow); Fowler's tests as data (add inputs to one table instead of copying a test).
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import time
import tomllib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Mapping, Sequence

BUDGET = Path("tests/suite-budget.toml")
# pytest's --collect-only -q prints one node id per line, then a count and timing line.
NODE = re.compile(r"^(\S+\.py)::(\S.*)$")
# The cheat PR #810 used: keep the body, comment out the def, and the collected count drops.
COMMENTED_TEST = re.compile(r"^\s*#\s*def\s+test\w*\s*\(")
EXCEPTION_KEYS = {"path", "max", "reason"}
REQUIRED = {"max_cases", "max_cases_per_file", "max_disabled_cases", "max_fast_seconds"}


class BudgetError(Exception):
    """The budget file or the collection is not readable."""


@dataclass(frozen=True)
class Exception:
    max: int
    reason: str


@dataclass(frozen=True)
class Budget:
    max_cases: int
    max_cases_per_file: int
    max_disabled_cases: int
    max_fast_seconds: float
    exceptions: Mapping[str, Exception]


@dataclass(frozen=True)
class Counts:
    cases: int
    per_file: Mapping[str, int]
    disabled: int


def _positive(where: str, value: object, *, whole: bool = True) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetError(f"{where} must be a number, not {value!r}")
    if whole and not isinstance(value, int):
        raise BudgetError(f"{where} must be a whole number, not {value!r}")
    if value <= 0:
        raise BudgetError(f"{where} must be greater than 0, not {value!r}")
    return value


def load_budget(path: Path) -> Budget:
    try:
        data = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BudgetError(f"cannot read {path}: {exc}") from exc
    missing = REQUIRED - data.keys()
    unknown = data.keys() - REQUIRED - {"exception"}
    if missing:
        raise BudgetError(f"{path}: missing {', '.join(sorted(missing))}")
    if unknown:
        raise BudgetError(f"{path}: unknown keys {', '.join(sorted(unknown))}")
    exceptions: dict[str, Exception] = {}
    for row in data.get("exception", []):
        if not isinstance(row, dict) or set(row) != EXCEPTION_KEYS:
            raise BudgetError(f"{path}: each [[exception]] needs exactly {', '.join(sorted(EXCEPTION_KEYS))}")
        name = row["path"]
        if not isinstance(name, str) or not name:
            raise BudgetError(f"{path}: an exception path must be a non-empty string")
        if name in exceptions:
            raise BudgetError(f"{path}: two exceptions name {name}")
        reason = row["reason"]
        if not isinstance(reason, str) or not reason.strip():
            raise BudgetError(f"{path}: the exception for {name} needs a reason")
        exceptions[name] = Exception(int(_positive(f"{path}: exception {name} max", row["max"])), reason)
    return Budget(
        max_cases=int(_positive(f"{path}: max_cases", data["max_cases"])),
        max_cases_per_file=int(_positive(f"{path}: max_cases_per_file", data["max_cases_per_file"])),
        max_disabled_cases=int(_positive(f"{path}: max_disabled_cases", data["max_disabled_cases"])),
        max_fast_seconds=_positive(f"{path}: max_fast_seconds", data["max_fast_seconds"], whole=False),
        exceptions=exceptions,
    )


def node_ids(output: str) -> list[str]:
    """The collected node ids in pytest's --collect-only -q output, without warnings or counts."""
    ids = []
    for line in output.splitlines():
        match = NODE.match(line.strip())
        if match:
            ids.append(f"{match.group(1)}::{match.group(2)}")
    return ids


def count_cases(ids: Iterable[str], disabled: int) -> Counts:
    per_file: Counter[str] = Counter()
    for node in ids:
        per_file[node.partition("::")[0]] += 1
    return Counts(cases=sum(per_file.values()), per_file=dict(sorted(per_file.items())), disabled=disabled)


def _run(command: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), cwd=cwd, capture_output=True, text=True, check=False)


def _tracked(repo: Path, *patterns: str) -> list[str]:
    # Untracked files count too: a test added before its commit is still a case the suite runs, and
    # the gate must see it while the change is being made. Ignored files stay out.
    run = _run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", *patterns], repo)
    if run.returncode != 0:
        raise BudgetError(f"cannot list tracked tests: {run.stderr.strip()}")
    return run.stdout.split()


def _collect(repo: Path, args: Sequence[str]) -> list[str]:
    command = ["uv", "run", "-q", "--", "python", "-B", "-m", "pytest", "--collect-only", "-q",
               "-p", "no:xdist", "-p", "no:cacheprovider", *args]
    run = _run(command, repo)
    if run.returncode != 0:
        detail = (run.stderr or run.stdout).strip().splitlines()
        tail = "; ".join(detail[-3:]) if detail else "no output"
        raise BudgetError(f"pytest could not collect {args[0]}: {tail}")
    return node_ids(run.stdout)


def disabled_tests(repo: Path) -> int:
    """Commented-out test definitions in the files the suites collect. They are the budget's cheat."""
    files = _tracked(repo, "tests/**/*.py", "harness/tests/*.py", "skills/**/*.py")
    count = 0
    for name in files:
        try:
            text = (repo / name).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise BudgetError(f"cannot read {name}: {exc}") from exc
        count += sum(1 for line in text.splitlines() if COMMENTED_TEST.match(line))
    return count


def testpaths(repo: Path) -> list[str]:
    """The paths pytest collects here, from pyproject, so the gate follows a testpath change."""
    try:
        data = tomllib.loads((repo / "pyproject.toml").read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BudgetError(f"cannot read pyproject.toml: {exc}") from exc
    paths = data.get("tool", {}).get("pytest", {}).get("ini_options", {}).get("testpaths")
    if not isinstance(paths, list) or not paths or not all(isinstance(p, str) and p for p in paths):
        raise BudgetError("pyproject.toml: [tool.pytest.ini_options] testpaths must be a list of paths")
    return paths


def measure(repo: Path) -> Counts:
    ids = _collect(repo, testpaths(repo))
    skills = _tracked(repo, "skills/**/test_*.py")
    ids += _collect(repo, ["--import-mode=importlib", *skills])
    return count_cases(ids, disabled_tests(repo))


def violations(counts: Counts, budget: Budget) -> list[str]:
    problems = []
    if counts.cases > budget.max_cases:
        problems.append(f"{counts.cases} collected cases > max_cases {budget.max_cases}: add inputs to an existing "
                        "table-driven test, remove a redundant case, or raise max_cases in tests/suite-budget.toml")
    for name, count in counts.per_file.items():
        exception = budget.exceptions.get(name)
        if exception is not None:
            if count > exception.max:
                problems.append(f"{name}: {count} cases > its [[exception]] max {exception.max}: split the file "
                                "or lower its count")
        elif count > budget.max_cases_per_file:
            problems.append(f"{name}: {count} cases > max_cases_per_file {budget.max_cases_per_file}: split the "
                            "file, or name it in a [[exception]] with a reason")
    for name in budget.exceptions:
        if name not in counts.per_file:
            problems.append(f"[[exception]] names no collected test file: {name}: remove the stale entry")
    if counts.disabled > budget.max_disabled_cases:
        problems.append(f"{counts.disabled} commented-out tests > max_disabled_cases {budget.max_disabled_cases}: "
                        "delete the test deliberately, or fix and reinstate it")
    return problems


def hints(counts: Counts, budget: Budget) -> list[str]:
    advise = []
    if counts.cases < budget.max_cases:
        advise.append(f"lower max_cases from {budget.max_cases} to {counts.cases}")
    if counts.disabled < budget.max_disabled_cases:
        advise.append(f"lower max_disabled_cases from {budget.max_disabled_cases} to {counts.disabled}")
    for name, exception in budget.exceptions.items():
        count = counts.per_file.get(name, 0)
        if count and count < exception.max:
            advise.append(f"lower the [[exception]] for {name} from {exception.max} to {count}")
    return advise


def check_fast(seconds: float, budget: Budget) -> list[str]:
    if seconds <= budget.max_fast_seconds:
        return []
    return [f"tests/run.sh --fast took {seconds:.1f}s > max_fast_seconds {budget.max_fast_seconds:g}: tier or "
            "remove the slow tests, or raise the ceiling in tests/suite-budget.toml"]


def repo_root() -> Path:
    run = _run(["git", "rev-parse", "--show-toplevel"], Path.cwd())
    if run.returncode != 0:
        raise BudgetError("not in a git checkout")
    return Path(run.stdout.strip())


def _report(counts: Counts, budget: Budget) -> None:
    files = counts.per_file
    largest = max(files.values(), default=0)
    print(f"suite budget: {counts.cases}/{budget.max_cases} cases, {largest} in one file "
          f"(cap {budget.max_cases_per_file}, {len(budget.exceptions)} exceptions), "
          f"{counts.disabled}/{budget.max_disabled_cases} commented-out")


def _fail(problems: Iterable[str]) -> int:
    for problem in problems:
        print(f"suite budget: {problem}", file=sys.stderr)
    return 1


def run_fast(budget: Budget, run: Callable[[], int], clock: Callable[[], float] = time.monotonic) -> int:
    started = clock()
    code = run()
    seconds = clock() - started
    if code != 0:
        print(f"tdd fast: tests/run.sh --fast failed (exit {code})", file=sys.stderr)
        return code or 1
    over = check_fast(seconds, budget)
    if over:
        return _fail(over)
    print(f"tdd fast: tests/run.sh --fast passed in {seconds:.1f}s (ceiling {budget.max_fast_seconds:g}s)")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tdd", description="Check the suite budget, or run the fast tier under it.")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("budget", help="collect the suites and check tests/suite-budget.toml")
    sub.add_parser("fast", help="check the budget, then run tests/run.sh --fast under its time ceiling")
    args = parser.parse_args(argv)
    try:
        repo = repo_root()
        budget = load_budget(repo / BUDGET)
        counts = measure(repo)
    except BudgetError as exc:
        print(f"tdd: {exc}", file=sys.stderr)
        return 2
    _report(counts, budget)
    problems = violations(counts, budget)
    if problems:
        return _fail(problems)
    for hint in hints(counts, budget):
        print(f"suite budget: {hint}")
    if args.command == "budget":
        return 0
    def fast() -> int:
        return subprocess.run(["tests/run.sh", "--fast"], cwd=repo, check=False).returncode

    return run_fast(budget, fast)


if __name__ == "__main__":
    sys.exit(main())
