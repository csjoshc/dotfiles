#!/usr/bin/env python3
"""PostToolUse (file edits): lint findings on the lines the agent just changed, as context.

Mode: report only. It never fixes or formats, always exits 0, and prints nothing for a clean edit;
otherwise one JSON object whose hookSpecificOutput.additionalContext the harness hands the agent.
Reads Claude Edit/Write/MultiEdit and Devin edit/write/apply_patch payloads on stdin.
Each tool runs only when installed, with cwd = the file's git toplevel; files outside git are skipped.
ruff uses the repo's config when there is one, else only bug-class rules; F401 is always ignored,
since it fires between the edit that adds an import and the one that uses it.
Findings are kept for lines changed against HEAD (every line of an untracked file or an unborn repo);
the file's other findings are counted on one line, only when something is listed.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

TOOL_TIMEOUT = 5.0  # seconds per linter run; the harness kills the whole hook at 15 s
PROBE_TIMEOUT = 2.0  # seconds per git probe; three probes and one linter fit inside those 15 s
MAX_FINDINGS = 20  # listed lines; the agent reads every byte of the context
HEADER = "edit-check found issues on lines you changed:"
BUG_CLASS = "E9,F63,F7,F82"  # syntax errors, broken comparisons, misplaced statements, undefined names
# Devin apply_patch names its files in the patch text, relative to the session cwd.
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.M)
HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.M)


@dataclass(frozen=True)
class Finding:
    path: str  # relative to the repo root
    line: int
    code: str
    message: str

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.code} {self.message}"


class ToolFailed(Exception):
    """A tool crashed, timed out or printed nonsense; the message is the one line the agent sees."""


def edited_paths(payload: dict) -> list[Path]:
    """Every file the tool call names, resolved against the payload cwd, in order, once each."""
    args = payload.get("tool_input")
    if not isinstance(args, dict):
        return []
    base = Path(str(payload.get("cwd") or os.getcwd()))
    names = [args[key] for key in ("file_path", "path") if isinstance(args.get(key), str) and args[key]]
    for value in args.values():
        if isinstance(value, str):
            names += PATCH_PATH.findall(value)
    return list(dict.fromkeys(base / name for name in names))


def changed_lines(diff: str) -> set[int]:
    """New-side line numbers from `git diff -U0` hunk headers; a count of 0 is a pure deletion."""
    lines: set[int] = set()
    for start, count in HUNK.findall(diff):
        lines.update(range(int(start), int(start) + (int(count) if count else 1)))
    return lines


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess[str] | None:
    """A git probe; None when git cannot run or answer in time, which skips the file."""
    try:
        return subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True,
                              timeout=PROBE_TIMEOUT, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def locate(path: Path) -> tuple[Path, Path] | None:
    """(repo root, path relative to it), or None outside a git work tree."""
    path = path.resolve()
    proc = _git(path.parent, "rev-parse", "--show-toplevel")
    if proc is None or proc.returncode != 0:
        return None
    root = Path(proc.stdout.strip()).resolve()
    return root, path.relative_to(root)


def lines_changed(root: Path, rel: Path) -> set[int] | None:
    """Lines changed against HEAD; None means every line (untracked file or no HEAD yet)."""
    tracked = _git(root, "ls-files", "--error-unmatch", "--", rel.as_posix())
    if not tracked or tracked.returncode != 0:
        return None
    # Without a HEAD this exits 128, so a staged file in an unborn repo counts every line.
    diff = _git(root, "diff", "-U0", "--no-color", "--no-ext-diff", "HEAD", "--", rel.as_posix())
    return changed_lines(diff.stdout) if diff and diff.returncode == 0 else None


def run_tool(cmd: list[str], root: Path, ok: tuple[int, ...]) -> subprocess.CompletedProcess[str] | None:
    """The tool's result, None when it is not installed, ToolFailed on a crash or timeout."""
    name = cmd[0]
    try:
        proc = subprocess.run(cmd, cwd=root, capture_output=True, text=True, timeout=TOOL_TIMEOUT, check=False)
    except FileNotFoundError:
        return None
    except subprocess.TimeoutExpired:
        raise ToolFailed(f"edit-check: {name} timed out after {TOOL_TIMEOUT:g} s") from None
    except OSError as exc:
        raise ToolFailed(f"edit-check: {name} failed ({exc.strerror})") from None
    if proc.returncode not in ok:
        raise ToolFailed(f"edit-check: {name} failed (exit {proc.returncode})")
    return proc


def has_ruff_config(root: Path, rel: Path) -> bool:
    """A ruff.toml, .ruff.toml or pyproject [tool.ruff] between the file and the repo root."""
    for folder in (root / rel.parent, *(root / p for p in rel.parent.parents)):
        if (folder / "ruff.toml").is_file() or (folder / ".ruff.toml").is_file():
            return True
        try:
            tool = tomllib.loads((folder / "pyproject.toml").read_text()).get("tool")
        except (OSError, ValueError):  # missing, unreadable or not TOML: ruff would skip it too
            continue
        if isinstance(tool, dict) and "ruff" in tool:
            return True
    return False


def ruff_findings(root: Path, rel: Path) -> list[Finding]:
    cmd = ["ruff", "check", "--output-format", "json", "--no-fix", "--force-exclude", "--extend-ignore", "F401"]
    if not has_ruff_config(root, rel):
        cmd += ["--isolated", "--select", BUG_CLASS]
    proc = run_tool([*cmd, rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        return [Finding(rel.as_posix(), int(item["location"]["row"]), str(item.get("code") or ""),
                        str(item["message"])) for item in json.loads(proc.stdout)]
    except (ValueError, KeyError, TypeError):
        raise ToolFailed(f"edit-check: ruff failed (exit {proc.returncode})") from None


# One function per tool, keyed by extension, so a new language adds an entry, not a branch.
CHECKERS: dict[str, tuple[Callable[[Path, Path], list[Finding]], ...]] = {
    ".py": (ruff_findings,),
}


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def report(paths: list[Path]) -> str:
    """The context text for these files, '' when there is nothing to say."""
    shown: list[str] = []
    hidden = 0
    counts: list[str] = []
    failures: list[str] = []
    for path in paths:
        checkers = CHECKERS.get(path.suffix)
        located = locate(path) if checkers and path.is_file() else None
        if not checkers or located is None:
            continue
        root, rel = located
        findings: list[Finding] = []
        for checker in checkers:
            try:
                findings += checker(root, rel)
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
    return "\n".join(lines + counts + failures)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return 0
    text = report(edited_paths(payload)) if isinstance(payload, dict) else ""
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
