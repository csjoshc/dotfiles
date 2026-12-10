from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .header import COUPLING_HEADER, HEADER, MAX_FINDINGS, SHELL_SHEBANG, Finding, ToolFailed
from .moved import _moved_findings
from .paths import _git, edited_paths, lines_changed, locate, staged_source
from .process import edited_process_findings, process_findings
from .scan import edited_scan_findings, scan_findings
from .tools import luac_findings, mypy_findings, ratchet_findings, ruff_findings, selene_findings, shellcheck_findings

Checker = Callable[[Path, Path], list[Finding]]
# One function per tool, keyed by extension, so a new language adds an entry, not a branch.
CHECKERS: dict[str, tuple[Checker, ...]] = {
    ".py": (ruff_findings, ratchet_findings, mypy_findings, edited_process_findings, edited_scan_findings),
    ".sh": (shellcheck_findings, edited_scan_findings),
    ".bash": (shellcheck_findings, edited_scan_findings),
    ".lua": (luac_findings, selene_findings),
}


def checkers_for(path: Path) -> tuple[Checker, ...]:
    """The checkers for path by extension; an extensionless file goes by an sh-family shebang."""
    if path.suffix:
        return CHECKERS.get(path.suffix, ())
    try:
        with path.open("rb") as f:
            first = f.readline(256).decode(errors="replace")
    except OSError:
        return ()
    return CHECKERS[".sh"] if SHELL_SHEBANG.match(first) else ()


def coupled_root(path: Path) -> Path | None:
    """The checkout that holds path, when its root pyproject turns the coupling check on. It starts no
    process, since this runs for every edited file of every repo."""
    for folder in path.resolve().parents:
        if (folder / ".git").exists():
            try:
                table = tomllib.loads((folder / "pyproject.toml").read_text()).get("tool", {}).get("edit_check")
            except (OSError, ValueError):
                return None
            return folder if isinstance(table, dict) and table.get("coupling") is True else None
    return None


def coupling_lines(paths: list[Path]) -> list[str]:
    """What these edits add to the folder graph of their repo, and the loops they add between files inside a
    folder, under COUPLING_HEADER; [] for nothing."""
    by_root: dict[Path, list[str]] = {}
    for path in paths:
        root = coupled_root(path) if path.is_file() else None
        if root:
            by_root.setdefault(root, []).append(path.resolve().relative_to(root).as_posix())
    if not by_root:
        return []
    import coupling  # here, so an edit in a repo without the setting does not pay for the import
    try:
        found = [finding for root, rels in by_root.items() for finding in coupling.edited(root, rels)]
    except (OSError, subprocess.SubprocessError) as exc:
        return [f"edit-check: the coupling check failed ({type(exc).__name__})"]
    return [COUPLING_HEADER, *(f"{path}:{line}: {code} {message}" for path, line, code, message in found)] if found else []


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def report(paths: list[Path]) -> str:
    """The context text for these files, '' when there is nothing to say."""
    shown: list[str] = []
    hidden = 0
    counts: list[str] = []
    failures: list[str] = []
    for path in paths:
        checkers = checkers_for(path) if path.is_file() else ()
        located = locate(path) if checkers else None
        if located is None:
            continue
        root, rel = located
        findings: list[Finding] = []
        with ThreadPoolExecutor(max_workers=len(checkers)) as pool:
            futures = [pool.submit(checker, root, rel) for checker in checkers]
        for future in futures:
            try:
                findings += future.result()
            except ToolFailed as exc:
                if str(exc) not in failures:  # one line per broken tool, however many files
                    failures.append(str(exc))
        changed = lines_changed(root, rel) if findings else set()
        mine = sorted((f for f in findings if changed is None or f.line in changed), key=lambda f: f.line)
        if not mine:
            continue
        room = MAX_FINDINGS - len(shown)
        shown += [f.render() for f in mine[:room]]
        hidden += len(mine[room:])
        if len(findings) > len(mine):
            counts.append(f"{rel.as_posix()}: {_count(len(findings) - len(mine), 'other finding')} "
                          "on lines you did not change")
    lines = [HEADER, *shown] if shown else []
    if hidden:
        lines.append(f"edit-check: {_count(hidden, 'more finding')} on changed lines not shown")
    return "\n".join(lines + counts + failures + coupling_lines(paths))


def ratchet_changes(path: Path, staged: bool, base: str) -> list[Finding]:
    """Ratchet and scan findings on the changed lines of one file: the index against HEAD, or the file against base.

    The scan check runs outside the ratchet exclude, so test code is in scope for scans.
    """
    located = locate(path) if path.suffix in (".py", ".sh", ".bash") or not path.suffix else None
    if located is None:
        return []
    root, rel = located
    changed: set[int] | None
    if staged:
        staged_file = staged_source(root, rel)
        if staged_file is None:
            return []
        source, changed = staged_file
        first_line = source.splitlines()[0] if source.splitlines() else ""
        scan_applies = rel.suffix in (".py", ".sh", ".bash") \
            or bool(SHELL_SHEBANG.match(first_line))
        found = scan_findings(rel, source) if scan_applies else []
        if rel.suffix == ".py":
            found = ratchet_findings(root, rel, source, require_ruff=True, staged=True) \
                + process_findings(rel, source) + found
    else:
        found = edited_scan_findings(root, rel) \
            if path.is_file() and (rel.suffix in (".py", ".sh", ".bash") or checkers_for(path)) else []
        if rel.suffix == ".py" and path.is_file():
            found = ratchet_findings(root, rel) + edited_process_findings(root, rel) + found
        if not found:
            return []
        # lines_changed reads a failed diff as "every line", so a mistyped ref would flag the whole file.
        known = _git(root, "rev-parse", "--verify", "--quiet", f"{base}^{{commit}}")
        if known is None or known.returncode != 0:
            raise ToolFailed(f"edit-check: {base} is not a commit in {root}")
        changed = lines_changed(root, rel, base)
    return sorted((f for f in found if changed is None or f.line in changed), key=lambda f: f.line)


def _file_findings(paths: list[Path], staged: bool, base: str) -> tuple[list[Finding], list[str]]:
    """Per-file ratchet and scan findings for paths, and one line per broken tool."""
    found: list[Finding] = []
    failures: list[str] = []
    for path in paths:
        try:
            found += ratchet_changes(path.absolute(), staged, base)
        except ToolFailed as exc:
            if str(exc) not in failures:
                failures.append(str(exc))
    return found, failures


def cli(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(
        prog="edit_check.py", description="Ratchet: [tool.edit_check] ruff rules on the changed lines of PATHS.")
    parser.add_argument("paths", nargs="*", type=Path, metavar="PATHS")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--staged", action="store_true", help="lint the index, diffed against HEAD (pre-commit)")
    mode.add_argument("--base", default="HEAD", help="ref the working tree is diffed against (default HEAD)")
    parser.add_argument("--moved-only", action="store_true",
                        help="only sweep for stale references to renamed files' old paths")
    args = parser.parse_args(argv)
    if args.moved_only:
        found, failures = _moved_findings(args.paths, args.staged, args.base)
    else:
        found, failures = _file_findings(args.paths, args.staged, args.base)
    for finding in found:
        print(finding.render())
    for failure in failures:
        print(failure, file=sys.stderr)
    return 1 if found or failures else 0


def main(argv: list[str] | None = None) -> int:
    """Hook mode with no arguments (the harness passes none), else the ratchet CLI."""
    if argv:
        return cli(argv)
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    try:
        text = report(edited_paths(payload)) if isinstance(payload, dict) else ""
    except Exception as exc:  # the hook must never fail the agent's tool call, whatever the bug
        text = f"edit-check: internal error ({type(exc).__name__})"
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
