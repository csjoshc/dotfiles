#!/usr/bin/env python3
"""tdd: the suite's fitness function, the way a linter is code style's.

`tdd --budget <file> budget` checks that file: commented-out tests may not grow, so a test is
deleted deliberately or fixed instead of hidden. `tdd --budget <file> --runner <runner> fast`
runs the same check, then `<runner> --fast --all`, the whole fast tier, and fails it over the
wall-time ceiling for this machine. `--runner` with `strict` times the merge-time run, e2e and
slow tiers included, against its own larger ceiling.

That is the worst case an edit can wait on: `<runner> --fast` itself runs only the units the
change reaches, so its time is the change's, not a ceiling's.

The budget file and the runner are passed in, never spelled here: naming the caller's files
would itself read them, and folder coupling counts that read against this folder. When the
budget sets a work key, `--work-cmd` is passed in the same way and its printed JSON report is
checked beside the seconds; this tool never reads record storage itself.

Seconds, not case counts: a case costs what it runs, and the fast tier is what an edit waits on.
A new test per edge case still earns its review, but the gate weighs the time it adds to the loop.

Patterns this borrows: Shopify's test budget (a time ceiling CI enforces); test-ratchet (a suite
may not fit by commenting or skipping tests).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

# `tests/*.py` is not matched by `tests/**/*.py`: git's `**/` needs a directory, so a suite file
# directly in the folder was invisible (10 parked cases, 2026-12-03). `skills/*.py` has the shape.
TEST_PATTERNS = ("tests/*.py", "tests/**/*.py", "harness/tests/*.py", "lib/tests/*.py", "lib/tests/**/*.py",
                 "llm/tests/*.py", "llm/tests/**/*.py", "git/tests/*.py", "git/tests/**/*.py",
                 "bin/tests/*.py", "bin/tests/**/*.py", "zsh/tests/*.py", "zsh/tests/**/*.py",
                 "wezterm/tests/*.py", "wezterm/tests/**/*.py",
                 "skills/*.py", "skills/**/*.py", "work_template/tests/*.py")
# The pushed base: a ceiling may not rise above the count there, or one change raises both.
BASE = "origin/main"
# The cheat PR #810 used: keep the body, comment out the def, and the collected count drops.
COMMENTED_TEST = re.compile(r"^\s*#\s*def\s+test\w*\s*\(")
# What a Pi 400 answers where a laptop does not; any Pi gets the generous ceiling, which is safe.
BOARD = re.compile(r"Raspberry Pi|Cortex-A72|BCM2711|BCM2835")
MODEL = Path("/sys/firmware/devicetree/base/model")
CPUINFO = Path("/proc/cpuinfo")
REQUIRED = {"max_disabled_cases", "max_fast_seconds", "max_fast_seconds_board",
            "max_strict_seconds", "max_strict_seconds_board"}
# Optional tables: the retired folder-mode ceilings (max_nccd, per-folder caps) stay readable for
# a budget still carrying them, and the package-mode ceilings (prod graph plus shipped internal
# graphs) coupling.py --packages reads are the enforced ones.
OPTIONAL = {"nccd_folders", "nccd_packages", "max_nccd"}
# Optional work keys, judged from the report `--work-cmd` prints, never from record storage.
WORK_KEYS = ("max_stale_units", "max_smeared_units", "min_covered_fraction")


class BudgetError(Exception):
    """The budget file is not readable."""


@dataclass(frozen=True)
class Budget:
    max_disabled_cases: int
    max_fast_seconds: float
    max_fast_seconds_board: float
    max_strict_seconds: float
    max_strict_seconds_board: float
    max_nccd: float = 3.90
    nccd_folders: dict[str, float] = field(default_factory=dict)
    nccd_packages: dict[str, float] = field(default_factory=dict)
    max_stale_units: int | None = None
    max_smeared_units: int | None = None
    min_covered_fraction: float | None = None


def _number(where: str, value: object, *, whole: bool = True, minimum: float = 1) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BudgetError(f"{where} must be a number, not {value!r}")
    if whole and not isinstance(value, int):
        raise BudgetError(f"{where} must be a whole number, not {value!r}")
    if value < minimum:
        raise BudgetError(f"{where} must be at least {minimum:g}, not {value!r}")
    return value


def load_budget(path: Path, source: str | None = None, label: str | None = None) -> Budget:
    try:
        data = tomllib.loads(path.read_text() if source is None else source)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise BudgetError(f"cannot read {label or path}: {exc}") from exc
    missing = REQUIRED - data.keys()
    unknown = data.keys() - REQUIRED - OPTIONAL - set(WORK_KEYS)
    if missing:
        raise BudgetError(f"{path}: missing {', '.join(sorted(missing))}")
    if unknown:
        raise BudgetError(f"{path}: unknown keys {', '.join(sorted(unknown))}")
    folders = data.get("nccd_folders", {})
    if not isinstance(folders, dict) or any(
            not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0 or not math.isfinite(value)
            for value in folders.values()):
        raise BudgetError(f"{path}: nccd_folders must map folder names to finite numbers at least 0")
    packages = data.get("nccd_packages", {})
    if not isinstance(packages, dict) or any(
            not isinstance(value, (int, float)) or isinstance(value, bool) or value < 0 or not math.isfinite(value)
            for value in packages.values()):
        raise BudgetError(f"{path}: nccd_packages must map package names to finite numbers at least 0")
    fast = _number(f"{path}: max_fast_seconds", data["max_fast_seconds"], whole=False)
    fast_board = _number(f"{path}: max_fast_seconds_board", data["max_fast_seconds_board"], whole=False)
    strict = _number(f"{path}: max_strict_seconds", data["max_strict_seconds"], whole=False)
    strict_board = _number(f"{path}: max_strict_seconds_board", data["max_strict_seconds_board"], whole=False)
    # A loop ceiling above a merge-time one would let the cheap tier promise more than the run that proves it.
    if not fast <= strict < strict_board or fast > fast_board:
        raise BudgetError(f"{path}: need max_fast_seconds <= max_strict_seconds < max_strict_seconds_board, "
                          "and max_fast_seconds <= max_fast_seconds_board")
    fraction = None
    if "min_covered_fraction" in data:
        fraction = float(_number(f"{path}: min_covered_fraction", data["min_covered_fraction"],
                                 whole=False, minimum=0))
        if not 0 < fraction <= 1:
            raise BudgetError(f"{path}: min_covered_fraction must be above 0 and at most 1, not {fraction!r}")
    return Budget(
        max_stale_units=(int(_number(f"{path}: max_stale_units", data["max_stale_units"], minimum=0))
                         if "max_stale_units" in data else None),
        max_smeared_units=(int(_number(f"{path}: max_smeared_units", data["max_smeared_units"], minimum=0))
                           if "max_smeared_units" in data else None),
        min_covered_fraction=fraction,
        max_disabled_cases=int(_number(f"{path}: max_disabled_cases", data["max_disabled_cases"], minimum=0)),
        max_fast_seconds=fast,
        max_fast_seconds_board=fast_board,
        max_strict_seconds=strict,
        max_strict_seconds_board=strict_board,
        max_nccd=(_number(f"{path}: max_nccd", data["max_nccd"], whole=False, minimum=0)
                  if "max_nccd" in data else 3.90),
        nccd_folders={name: float(value) for name, value in folders.items()},
        nccd_packages={name: float(value) for name, value in packages.items()},
    )


def on_board(model: Path = MODEL, cpuinfo: Path = CPUINFO) -> bool:
    """A Pi 400's four Cortex-A72 cores take several times a laptop's time for the same suite."""
    for path in (model, cpuinfo):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        if BOARD.search(text):
            return True
    return False


def _run(command: Sequence[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(list(command), cwd=cwd, capture_output=True, text=True, check=False)


def _tracked(repo: Path, *patterns: str) -> list[str]:
    # Untracked files count too: a test added before its commit is still a case the suite runs, and
    # the gate must see it while the change is being made. Ignored files stay out.
    run = _run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", *patterns], repo)
    if run.returncode != 0:
        raise BudgetError(f"cannot list tracked tests: {run.stderr.strip()}")
    return run.stdout.split()


def disabled_tests(repo: Path) -> int:
    """Commented-out test definitions in the files the suites collect. They are the budget's cheat."""
    files = _tracked(repo, *TEST_PATTERNS)
    count = 0
    for name in files:
        try:
            text = (repo / name).read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            raise BudgetError(f"cannot read {name}: {exc}") from exc
        count += sum(1 for line in text.splitlines() if COMMENTED_TEST.match(line))
    return count


def base_disabled_tests(repo: Path, rev: str = BASE) -> int | None:
    """The same count in the pushed base. None when the checkout has no such revision."""
    if _run(["git", "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}"], repo).returncode != 0:
        return None
    # A superset of COMMENTED_TEST: git's ERE has no \s, so the exact match happens below.
    found = _run(["git", "grep", "-I", "-h", "-E", "#.*def", rev, "--", *TEST_PATTERNS], repo)
    if found.returncode not in (0, 1):
        raise BudgetError(f"cannot count commented-out tests in {rev}: {found.stderr.strip()}")
    return sum(1 for line in found.stdout.splitlines() if COMMENTED_TEST.match(line))


def ceiling_above_base(ceiling: int, base: int | None) -> list[str]:
    """A ceiling raised with the count it allows lets one change park tests and still pass."""
    if base is None or ceiling <= base:
        return []
    return [f"max_disabled_cases {ceiling} > {base} commented-out tests on {BASE}: "
            "a change may not raise the ceiling, only lower it as cases go live or away"]


def violations(disabled: int, budget: Budget) -> list[str]:
    if disabled > budget.max_disabled_cases:
        return [f"{disabled} commented-out tests > max_disabled_cases {budget.max_disabled_cases}: "
                "delete the test deliberately, or fix and reinstate it"]
    return []


def has_work_keys(budget: Budget) -> bool:
    return any(getattr(budget, key) is not None for key in WORK_KEYS)


def _report_count(report: Mapping[str, object], key: str) -> int:
    value = report.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise BudgetError(f"work report: {key} must be a whole number at least 0, not {value!r}")
    return value


def work_violations(report: Mapping[str, object], budget: Budget) -> list[str]:
    """Work-ceiling problems in a report, naming the measured numbers; [] when every set key passes."""
    problems: list[str] = []
    stale = _report_count(report, "stale") if budget.max_stale_units is not None else 0
    if budget.max_stale_units is not None and stale > budget.max_stale_units:
        problems.append(f"work report: {stale} stale units > max_stale_units "
                        f"{budget.max_stale_units}: run the stale units first")
    smeared = _report_count(report, "smeared") if budget.max_smeared_units is not None else 0
    if budget.max_smeared_units is not None and smeared > budget.max_smeared_units:
        problems.append(f"work report: {smeared} smeared units > max_smeared_units "
                        f"{budget.max_smeared_units}: a stamp change must rerun only its stamp unit")
    if budget.min_covered_fraction is not None:
        units, covered = _report_count(report, "units"), _report_count(report, "covered")
        if units == 0 or covered / units < budget.min_covered_fraction:
            # Zero units is below any positive minimum, never a vacuous full coverage.
            problems.append(f"work report: covered fraction {covered}/{units} is below "
                            f"min_covered_fraction {budget.min_covered_fraction:g}: "
                            "record passing runs for the cold units before claiming coverage")
    return problems


def run_work_command(command: str, repo: Path) -> dict[str, object]:
    """Run the caller's work command in the checkout root and read its JSON report off stdout."""
    done = subprocess.run(command, shell=True, cwd=repo, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise BudgetError(f"--work-cmd failed (exit {done.returncode}): {(done.stderr or done.stdout).strip()}")
    try:
        report = json.loads(done.stdout)
    except ValueError as exc:
        raise BudgetError(f"--work-cmd did not print a JSON work report: {exc}") from exc
    if not isinstance(report, dict):
        raise BudgetError("--work-cmd did not print a JSON work report object")
    for key in ("units", "covered", "stale", "smeared"):
        value = report.get(key)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise BudgetError(f"--work-cmd report: {key} must be a whole number at least 0, not {value!r}")
    if report["covered"] > report["units"]:
        raise BudgetError(f"--work-cmd report: covered {report['covered']} exceeds units {report['units']}")
    return report


def hints(disabled: int, budget: Budget) -> list[str]:
    if disabled < budget.max_disabled_cases:
        return [f"lower max_disabled_cases from {budget.max_disabled_cases} to {disabled}"]
    return []


def fast_ceiling(budget: Budget, board: bool) -> tuple[float, str]:
    if board:
        return budget.max_fast_seconds_board, "the Pi 400"
    return budget.max_fast_seconds, "this machine"


def strict_ceiling(budget: Budget, board: bool) -> tuple[float, str]:
    if board:
        return budget.max_strict_seconds_board, "the Pi 400"
    return budget.max_strict_seconds, "this machine"


def check_fast(seconds: float, budget: Budget, board: bool = False, command: str = "the fast tier",
               budget_label: str = "the budget file") -> list[str]:
    limit, where = fast_ceiling(budget, board)
    if seconds <= limit:
        return []
    return [f"{command} took {seconds:.1f}s > {limit:g}s on {where}: tier or remove the slow "
            f"tests, or raise the ceiling in {budget_label}"]


def check_strict(seconds: float, budget: Budget, board: bool = False, command: str = "the strict run",
                 budget_label: str = "the budget file") -> list[str]:
    limit, where = strict_ceiling(budget, board)
    if seconds <= limit:
        return []
    return [f"{command} took {seconds:.1f}s > {limit:g}s on {where}: move a case down a tier, delete "
            f"the one another covers, or raise the ceiling in {budget_label}"]


def repo_root() -> Path:
    run = _run(["git", "rev-parse", "--show-toplevel"], Path.cwd())
    if run.returncode != 0:
        raise BudgetError("not in a git checkout")
    return Path(run.stdout.strip())


def _report(disabled: int, budget: Budget) -> None:
    print(f"suite budget: {disabled}/{budget.max_disabled_cases} commented-out tests, "
          f"fast tier under {budget.max_fast_seconds:g}s ({budget.max_fast_seconds_board:g}s on the Pi 400), "
          f"strict under {budget.max_strict_seconds:g}s ({budget.max_strict_seconds_board:g}s on the Pi 400)")


def _fail(problems: Iterable[str]) -> int:
    for problem in problems:
        print(f"suite budget: {problem}", file=sys.stderr)
    return 1


def run_tier(run: Callable[[], int], clock: Callable[[], float], limit: float, where: str,
             command: str, budget_label: str = "the budget file") -> int:
    started = clock()
    code = run()
    seconds = clock() - started
    if code != 0:
        print(f"tdd: {command} failed (exit {code})", file=sys.stderr)
        return code or 1
    if seconds > limit:
        return _fail([f"{command} took {seconds:.1f}s > {limit:g}s on {where}: move a case down a tier, "
                      f"delete the one another covers, or raise the ceiling in {budget_label}"])
    print(f"tdd: {command} passed in {seconds:.1f}s (ceiling {limit:g}s on {where})")
    return 0


def run_fast(budget: Budget, run: Callable[[], int], clock: Callable[[], float] = time.monotonic,
             board: bool = False, command: str = "the fast tier",
             budget_label: str = "the budget file") -> int:
    limit, where = fast_ceiling(budget, board)
    return run_tier(run, clock, limit, where, command, budget_label)


def run_strict(budget: Budget, run: Callable[[], int], clock: Callable[[], float] = time.monotonic,
               board: bool = False, command: str = "the strict run",
               budget_label: str = "the budget file") -> int:
    limit, where = strict_ceiling(budget, board)
    return run_tier(run, clock, limit, where, command, budget_label)


def _flag_problem(args: argparse.Namespace, budget: Budget | None = None) -> str | None:
    """Why the invocation cannot run as given, naming the missing flag; None when it can. The budget
    is needed by every subcommand and the runner by the tiers, and neither has a default. The work
    command is needed only once the budget sets a work key, which only the loaded budget can say."""
    if args.budget is None:
        return "--budget is required: pass --budget <budget-file>"
    if args.command != "budget" and args.runner is None:
        return f"--runner is required for {args.command}: pass --runner <runner>"
    # Work ceilings gate only the `budget` check (the pre-push hook); fast/strict are seconds
    # gates and must run the tier without a work command ever being required.
    if (args.command == "budget" and budget is not None and has_work_keys(budget)
            and getattr(args, "work_cmd", None) is None):
        return "--work-cmd is required: pass --work-cmd <command> (the budget sets work keys)"
    return None


def _run_runner(runner: Path, cwd: Path, *tier: str) -> int:
    try:
        return subprocess.run([str(runner), *tier], cwd=cwd, check=False).returncode
    except OSError as exc:
        print(f"tdd: cannot run {runner}: {exc}", file=sys.stderr)
        return 127


def _execute(args: argparse.Namespace, repo: Path, budget: Budget) -> int:
    """Run the tier the caller named, with the runner it passed: its flags are this tool's only
    spelling of a tier, and its path as passed is what the timing messages name."""
    # args.runner is not None here: _flag_problem refused a tier without one.
    runner = args.runner if args.runner.is_absolute() else repo / args.runner
    if args.command == "strict":
        return run_strict(budget, lambda: _run_runner(runner, repo, "--strict"), board=on_board(),
                          command=f"{args.runner} --strict", budget_label=str(args.budget))
    return run_fast(budget, lambda: _run_runner(runner, repo, "--fast", "--all"), board=on_board(),
                    command=f"{args.runner} --fast --all", budget_label=str(args.budget))


def suite_inputs(repo: Path, args: argparse.Namespace) -> tuple[Budget, int, str | None]:
    path = repo / args.budget
    if not getattr(args, "pushed", False):
        return load_budget(path), disabled_tests(repo), None
    ref = os.environ.get("PRE_COMMIT_TO_REF") or os.environ.get("PRE_COMMIT_LOCAL_BRANCH") or "HEAD"
    # A checkout symlink can point at a different policy from the one in the pushed tree.
    inside, base = Path(os.path.abspath(path)), repo
    if not inside.is_relative_to(base):
        raise BudgetError(f"--pushed needs a budget inside the repository, not {path}")
    resolved = _run(["git", "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}"], repo)
    if resolved.returncode:
        raise BudgetError(f"cannot resolve pushed revision {ref}")
    sha = resolved.stdout.strip()
    source = _run(["git", "show", f"{sha}:{inside.relative_to(base).as_posix()}"], repo)
    if source.returncode:
        raise BudgetError(f"cannot read {path} at {sha}")
    count = base_disabled_tests(repo, sha)
    if count is None:
        raise BudgetError(f"cannot count tests at {sha}")
    return load_budget(path, source.stdout, f"{path} at {sha}"), count, sha


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tdd", description="Check the suite budget, or run the fast tier under it.")
    # Passed in by the caller, before or after the subcommand, and relative to the checkout root:
    # there is no default, so a bare invocation fails naming the flag instead of quietly reading
    # (and coupling this folder to) a file this code may not name.
    parser.add_argument("--budget", type=Path, default=None,
                        help="the suite budget file to check against (required)")
    parser.add_argument("--runner", type=Path, default=None,
                        help="the test runner for fast/strict, run with the tier's own flags (required there)")
    parser.add_argument("--work-cmd", default=None,
                        help="shell command printing the work report JSON (required when the budget sets work keys)")
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
            ("budget", "check the budget file passed with --budget"),
            ("fast", "check the budget, then run the runner --fast --all under its time ceiling"),
            ("strict", "check the budget, then run the runner --strict under its time ceiling")):
        child = sub.add_parser(name, help=help_text)
        child.add_argument("--budget", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        child.add_argument("--runner", type=Path, default=argparse.SUPPRESS, help=argparse.SUPPRESS)
        child.add_argument("--work-cmd", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    sub.choices["budget"].add_argument("--pushed", action="store_true",
                                       help="read the pushed commit and pass --tree SHA to the work command")
    args = parser.parse_args(argv)
    if (problem := _flag_problem(args)) is not None:
        print(f"tdd: {problem}", file=sys.stderr)
        return 2
    try:
        repo = repo_root()
        budget, disabled, revision = suite_inputs(repo, args)
        if (problem := _flag_problem(args, budget)) is not None:
            print(f"tdd: {problem}", file=sys.stderr)
            return 2
        base = base_disabled_tests(repo)
        command = f"{args.work_cmd} --tree {revision}" if revision else args.work_cmd
        work = (work_violations(run_work_command(command, repo), budget)
                if args.command == "budget" and has_work_keys(budget) else [])
    except BudgetError as exc:
        print(f"tdd: {exc}", file=sys.stderr)
        return 2
    _report(disabled, budget)
    problems = violations(disabled, budget) + ceiling_above_base(budget.max_disabled_cases, base) + work
    if problems:
        return _fail(problems)
    for hint in hints(disabled, budget):
        print(f"suite budget: {hint}")
    if args.command == "budget":
        return 0
    return _execute(args, repo, budget)


if __name__ == "__main__":
    sys.exit(main())
