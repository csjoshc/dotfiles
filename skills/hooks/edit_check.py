#!/usr/bin/env python3
"""PostToolUse (file edits): lint findings on the lines the agent just changed, as context.

Mode: report only. It never fixes or formats, always exits 0, and prints nothing for a clean edit;
otherwise one JSON object whose hookSpecificOutput.additionalContext the harness hands the agent.
Reads Claude Edit/Write/MultiEdit and Devin edit/write/apply_patch payloads on stdin.
Each tool runs only when installed, with cwd = the file's git toplevel; files outside git are skipped.
A file's tools run concurrently, so a Python edit costs max(ruff, mypy).
Python: ruff uses the repo's config when there is one, else only bug-class rules; F401 is always
ignored, since it fires between the edit that adds an import and the one that uses it.
mypy runs only when the repo configures it.
Shell (.sh, .bash, or an sh/bash/dash/ksh shebang; never zsh): shellcheck at warning level.
Lua: luac -p, and selene when selene.toml is at the repo root.
Findings are kept for lines changed against HEAD (every line of an untracked file or an unborn repo);
the file's other findings are counted on one line, only when something is listed.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import subprocess
import sys
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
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
SHELL_SHEBANG = re.compile(r"#!\s*(?:\S*/)?(?:env\s+(?:-\S+\s+)*)?(?:sh|bash|dash|ksh)(?:\s|$)")
MYPY_LINE = re.compile(r"(.+?):(\d+):(?:\d+:)? error: (.*?)(?:  \[([\w-]+)\])?")
LUAC_LINE = re.compile(r"luac: .+?:(\d+): (.*)")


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
        raise _failed(name, proc)
    return proc


def _failed(name: str, proc: subprocess.CompletedProcess[str]) -> ToolFailed:
    return ToolFailed(f"edit-check: {name} failed (exit {proc.returncode})")


def has_config(root: Path, rel: Path, tool: str, files: tuple[str, ...], setup_cfg: bool = False) -> bool:
    """One of files, pyproject [tool.<tool>] or (setup_cfg) setup.cfg [<tool>], between file and root."""
    for folder in (root / rel.parent, *(root / p for p in rel.parent.parents)):
        if any((folder / name).is_file() for name in files):
            return True
        try:
            section = tomllib.loads((folder / "pyproject.toml").read_text()).get("tool")
        except (OSError, ValueError):  # missing, unreadable or not TOML: the tool would skip it too
            section = None
        if isinstance(section, dict) and tool in section:
            return True
        if setup_cfg and (folder / "setup.cfg").is_file():
            parser = configparser.ConfigParser(interpolation=None)
            try:
                parser.read(folder / "setup.cfg")
            except (UnicodeDecodeError, configparser.Error):  # read() itself skips unreadable files
                continue
            if parser.has_section(tool):
                return True
    return False


def ruff_findings(root: Path, rel: Path) -> list[Finding]:
    # --ignore adds to the config's ignores; --extend-ignore is hidden in ruff 0.17 and may go away.
    cmd = ["ruff", "check", "--output-format", "json", "--no-fix", "--force-exclude", "--ignore", "F401"]
    if not has_config(root, rel, "ruff", ("ruff.toml", ".ruff.toml")):
        cmd += ["--isolated", "--select", BUG_CLASS]
    proc = run_tool([*cmd, rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        return [Finding(rel.as_posix(), int(item["location"]["row"]), str(item.get("code") or ""),
                        str(item["message"])) for item in json.loads(proc.stdout)]
    except (ValueError, KeyError, TypeError):
        raise _failed("ruff", proc) from None


def mypy_findings(root: Path, rel: Path) -> list[Finding]:
    if not has_config(root, rel, "mypy", ("mypy.ini", ".mypy.ini"), setup_cfg=True):
        return []
    # --no-pretty: a repo's `pretty = true` wraps messages across lines the parser reads one at a time.
    cmd = ["mypy", "--follow-imports=silent", "--no-error-summary", "--show-column-numbers", "--no-pretty",
           rel.as_posix()]
    proc = run_tool(cmd, root, ok=(0, 1))  # 2 is a crash or a bad config
    if proc is None:
        return []
    found = []
    for line in proc.stdout.splitlines():
        match = MYPY_LINE.fullmatch(line)
        if match and Path(match[1]) == rel:  # notes and other modules' errors are not this edit's
            found.append(Finding(rel.as_posix(), int(match[2]), match[4] or "mypy", match[3]))
    return found


def shellcheck_findings(root: Path, rel: Path) -> list[Finding]:
    # shellcheck finds the repo's .shellcheckrc itself, walking up from the file.
    proc = run_tool(["shellcheck", "-S", "warning", "-f", "json1", rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        return [Finding(rel.as_posix(), int(item["line"]), f"SC{item['code']}", str(item["message"]))
                for item in json.loads(proc.stdout)["comments"]]
    except (ValueError, KeyError, TypeError):
        raise _failed("shellcheck", proc) from None


def luac_findings(root: Path, rel: Path) -> list[Finding]:
    proc = run_tool(["luac", "-p", rel.as_posix()], root, ok=(0, 1))
    if proc is None or proc.returncode == 0:
        return []
    match = LUAC_LINE.fullmatch(proc.stderr.strip())  # luac stops at the first syntax error
    if not match:
        raise _failed("luac", proc)
    return [Finding(rel.as_posix(), int(match[1]), "luac", match[2])]


def selene_findings(root: Path, rel: Path) -> list[Finding]:
    if not (root / "selene.toml").is_file():
        return []
    proc = run_tool(["selene", "--display-style", "json2", rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        items = [json.loads(line) for line in proc.stdout.splitlines()]
        # A bad selene.toml exits 1 with only prose on stderr, so no Summary means it failed.
        if not any(item["type"] == "Summary" for item in items):
            raise ValueError
        return [Finding(rel.as_posix(), int(item["primary_label"]["span"]["start_line"]) + 1,  # 0-based
                        str(item["code"]), str(item["message"])) for item in items if item["type"] == "Diagnostic"]
    except (ValueError, KeyError, TypeError):
        raise _failed("selene", proc) from None


Checker = Callable[[Path, Path], list[Finding]]
# One function per tool, keyed by extension, so a new language adds an entry, not a branch.
CHECKERS: dict[str, tuple[Checker, ...]] = {
    ".py": (ruff_findings, mypy_findings),
    ".sh": (shellcheck_findings,),
    ".bash": (shellcheck_findings,),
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
    return "\n".join(lines + counts + failures)


def main() -> int:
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
    sys.exit(main())
