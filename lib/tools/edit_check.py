#!/usr/bin/env python3
"""PostToolUse (file edits): lint findings on the lines the agent just changed, as context.

Mode: report only. It never fixes or formats, always exits 0, and prints nothing for a clean edit;
otherwise one JSON object whose hookSpecificOutput.additionalContext the harness hands the agent.
Reads Claude, Codex and Devin file-edit payloads on stdin, plus OMP and OpenCode file-tool
inputs, whose paths may sit in nested lists and objects.
Each tool runs only when installed, with cwd = the file's git toplevel; files outside git are skipped.
A file's tools run concurrently, so a Python edit costs max(ruff, mypy).
Python: ruff uses the repo's config when there is one, else only bug-class rules; F401 is always
ignored, since it fires between the edit that adds an import and the one that uses it.
mypy runs only when the repo configures it.
Shell (.sh, .bash, or an sh/bash/dash/ksh shebang; never zsh): shellcheck at warning level.
Lua: luac -p, and selene when selene.toml is at the repo root.
Findings are kept for lines changed against HEAD (every line of an untracked file or an unborn repo);
the file's other findings are counted on one line, only when something is listed.
Ratchet: a root pyproject [tool.edit_check] adds a second ruff run with its stricter `ruff-select`
rules, skipping files that match its `exclude` globs.
Coupling: with `coupling = true` in that table, an edit that adds a link between top-level folders, or a
loop between files inside one, is reported too, whatever the file's language (coupling.py beside this file
says what counts).
Scan: a changed line holding a bare whole-tree scan is reported too, and refused in CLI and staged mode: a
subprocess git ls-files/status with no pathspec, an os.walk, rglob or recursive `**` glob call, or the shell
form of the git pair. In a test file (tests/, harness/tests/, a pytest-named skills/ file) an iterdir,
os.listdir/os.scandir or single-level glob on a repo-rooted receiver is refused too. A receiver is rooted
when it is ALL-CAPS-named (`isupper()`) or bound to a rooted value anywhere in the file, so fixture
receivers (tmp_path and kin) escape unless ALL-CAPS-named or same-named as such an assignment elsewhere in
the file; getattr-obtained callables, a bare `Path('.')`, f-string patterns and no-argument listdir() escape
the rule (named in _rooted_idiom). A scan-ok: <reason> comment on the line exempts it all, for a
deliberate whole-tree scan.
Moved paths: --moved-only (with --staged or --base) sweeps the tracked tree for references to the old
path of each rename in the diff, in literal, split-join, join(...) call, $REPO/... and (when the old
directory holds nothing any more) glob and loop-variable forms, and as a symlink target;
docs/decisions/ records are exempt, as history.
CLI mode (any argument): only the ratchet and the scan check, on the changed lines of the given files, as plain
`path:line: code message` lines, exit 1 on any. `--staged` lints the index against HEAD (pre-commit),
reads the ratchet table from the index and refuses when a ruff config differs between the index and
the working tree, and fails closed when ruff is missing but a ratchet run is required; hook mode and `--base` report
nothing without ruff, as before. Otherwise the working tree is diffed against `--base` (default HEAD).
"""
from __future__ import annotations

import argparse
import ast
import configparser
import io
import json
import os
import re
import shlex
import subprocess
import sys
import tokenize
import tomllib
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from fnmatch import fnmatchcase
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parent))

TOOL_TIMEOUT = 5.0  # seconds per linter run; the harness kills the whole hook at 15 s
PROBE_TIMEOUT = 2.0  # seconds per git probe; three probes and one linter fit inside those 15 s
MAX_FINDINGS = 20  # listed lines; the agent reads every byte of the context
HEADER = "edit-check found issues on lines you changed:"
COUPLING_HEADER = "edit-check: this edit adds coupling between top-level folders, or between files inside one:"
BUG_CLASS = "E9,F63,F7,F82"  # syntax errors, broken comparisons, misplaced statements, undefined names
# Devin apply_patch names its files in the patch text, relative to the session cwd.
PATCH_PATH = re.compile(r"^\*\*\* (?:Add File|Update File|Move to): (.+?)\s*$", re.M)
# OMP edit names several files as entries[].path or paths[]; OpenCode uses an absolute path or filePath.
PATH_KEYS = ("file_path", "path", "filePath")
PATCH_KEYS = ("patch", "patchText", "input")  # where a patch's text sits; Write and Edit content may quote markers
MAX_PATH_DEPTH = 4  # lists and objects count a level each; deeper JSON is never walked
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


def _named_paths(value: object, depth: int = 0) -> Iterator[str]:
    """Strings under a path key and items of a `paths` list, in order, searched MAX_PATH_DEPTH levels deep."""
    if depth > MAX_PATH_DEPTH:
        return
    if isinstance(value, list):
        for item in value:
            yield from _named_paths(item, depth + 1)
        return
    if not isinstance(value, dict):
        return
    for key, item in value.items():
        if key in PATH_KEYS and isinstance(item, str):
            yield item
        elif key == "paths" and isinstance(item, list):
            yield from (name for name in item if isinstance(name, str))
        yield from _named_paths(item, depth + 1)


def edited_paths(payload: dict) -> list[Path]:
    """Every file the tool call names, resolved against the payload cwd, in order, once each."""
    args = payload.get("tool_input")
    if not isinstance(args, dict):
        return []
    base = Path(str(payload.get("cwd") or os.getcwd()))
    names = [name for name in _named_paths(args) if name]
    patch_keys = (*PATCH_KEYS, "command") if payload.get("tool_name") == "apply_patch" else PATCH_KEYS
    for key in patch_keys:
        if isinstance(value := args.get(key), str):
            names += PATCH_PATH.findall(value)
    return list(dict.fromkeys(base / name for name in names))


def changed_lines(diff: str) -> set[int]:
    """New-side line numbers from `git diff -U0` hunk headers; a count of 0 is a pure deletion."""
    import unified  # here: a top-level import would grow the import closure test trees reach
    lines: set[int] = set()
    for _old_start, _old_count, start, count in unified.headers(diff):
        lines.update(range(start, start + count))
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


def diff_paths(root: Path, path: str, *refs: str) -> list[str]:
    """The pathspec for a -U0 diff of path: with its rename or copy source, so git pairs them.

    A pathspec of the new path alone hides the source, and git mv would then mark every line changed.
    """
    found = _git(root, "diff", *refs, "-M", "-C", "--name-status", "--diff-filter=RC", "--no-color")
    for line in found.stdout.splitlines() if found and found.returncode == 0 else []:
        fields = line.split("\t")
        if len(fields) == 3 and fields[2] == path:
            return [fields[1], path]
    return [path]


def lines_changed(root: Path, rel: Path, base: str = "HEAD") -> set[int] | None:
    """Lines changed against base; None means every line (untracked file or no HEAD yet)."""
    path = rel.as_posix()
    tracked = _git(root, "ls-files", "--error-unmatch", "--", path)
    if not tracked or tracked.returncode != 0:
        return None
    # Without a HEAD this exits 128, so a staged file in an unborn repo counts every line.
    diff = _git(root, "diff", "-U0", "-M", "-C", "--no-color", "--no-ext-diff", "--no-textconv", base, "--",
                *diff_paths(root, path, base))
    return changed_lines(diff.stdout) if diff and diff.returncode == 0 else None


def staged_source(root: Path, rel: Path) -> tuple[str, set[int]] | None:
    """The staged text of rel and its lines changed against HEAD; None when rel has no staged change."""
    path = rel.as_posix()
    diff = _git(root, "diff", "--cached", "-U0", "-M", "-C", "--no-color", "--no-ext-diff", "--no-textconv", "--",
                *diff_paths(root, path, "--cached"))
    changed = changed_lines(diff.stdout) if diff and diff.returncode == 0 else None
    if changed == set():
        return None
    show = _git(root, "show", f":{path}")
    if changed is None or show is None or show.returncode != 0:
        raise ToolFailed(f"edit-check: git could not read the staged {path}")
    return show.stdout, changed


def _index_text(root: Path, path: str) -> str | None:
    """The staged text of path, None when the index does not hold it."""
    proc = _git(root, "show", f":{path}")
    return proc.stdout if proc is not None and proc.returncode == 0 else None


def run_tool(cmd: list[str], root: Path, ok: tuple[int, ...],
             stdin: str | None = None) -> subprocess.CompletedProcess[str] | None:
    """The tool's result, None when it is not installed, ToolFailed on a crash or timeout."""
    name = cmd[0]
    try:
        proc = subprocess.run(cmd, cwd=root, input=stdin, capture_output=True, text=True, timeout=TOOL_TIMEOUT,
                              check=False)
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


def _ruff(args: list[str], root: Path, rel: Path, source: str | None = None,
          require_ruff: bool = False) -> list[Finding]:
    """ruff check's findings for rel; source, when given, is linted in place of the file on disk.

    require_ruff turns a missing ruff into a failure instead of no findings (the staged ratchet).
    """
    cmd = ["ruff", "check", "--output-format", "json", "--no-fix", "--force-exclude", *args]
    cmd += [rel.as_posix()] if source is None else ["--stdin-filename", rel.as_posix(), "-"]
    proc = run_tool(cmd, root, ok=(0, 1), stdin=source)
    if proc is None:
        if require_ruff:
            raise ToolFailed("edit-check: ruff is missing; the staged ratchet cannot run without it")
        return []
    try:
        return [Finding(rel.as_posix(), int(item["location"]["row"]), str(item.get("code") or ""),
                        str(item["message"])) for item in json.loads(proc.stdout)]
    except (ValueError, KeyError, TypeError):
        raise _failed("ruff", proc) from None


def ruff_findings(root: Path, rel: Path) -> list[Finding]:
    # --ignore adds to the config's ignores; --extend-ignore is hidden in ruff 0.17 and may go away.
    args = ["--ignore", "F401"]
    if not has_config(root, rel, "ruff", ("ruff.toml", ".ruff.toml")):
        # --no-cache: an isolated run would leave .ruff_cache/ in a repo that never chose ruff.
        args += ["--isolated", "--no-cache", "--select", BUG_CLASS]
    return _ruff(args, root, rel)


def _staged_config_drift(root: Path, rel: Path) -> None:
    """Refuse when a ruff config the staged run would discover differs from the index.

    Ruff reads its config from disk, so an unstaged edit there (dropping a rule from
    ruff-select, say) must not change what the staged lint enforces. The root configs
    are always compared; a nested one only when the working tree has such a file.
    """
    folders = [root]
    folder = root
    for part in rel.parent.parts:
        folder /= part
        folders.append(folder)
    for folder in folders:
        for name in ("pyproject.toml", "ruff.toml", ".ruff.toml"):
            config = folder / name
            if folder != root and not config.is_file():
                continue
            relname = config.relative_to(root).as_posix()
            try:
                worktree_text: str | None = config.read_text()
            except (OSError, UnicodeDecodeError):
                worktree_text = None
            if _index_text(root, relname) != worktree_text:
                raise ToolFailed(f"edit-check: {relname} differs between the index and the working tree; "
                                 "stage it or restore it so the staged ratchet reads the committed config")


def ratchet_rules(root: Path, rel: Path, staged: bool = False) -> list[str]:
    """[tool.edit_check] ruff-select from the root pyproject; [] without the table or when exclude matches rel.

    Staged mode reads the pyproject from the index, not the working tree, so an
    unstaged config edit cannot weaken the rules a staged lint runs under.
    """
    try:
        text = _index_text(root, "pyproject.toml") if staged else (root / "pyproject.toml").read_text()
    except OSError:
        return []
    except UnicodeDecodeError as exc:
        raise ToolFailed(f"edit-check: pyproject.toml does not parse ({exc})") from None
    if text is None:
        return []
    try:
        table = tomllib.loads(text).get("tool", {}).get("edit_check")
    except ValueError as exc:  # read as no table, a pyproject that does not parse would turn the ratchet off
        raise ToolFailed(f"edit-check: pyproject.toml does not parse ({exc})") from None
    if table is None:
        return []
    if not isinstance(table, dict):
        raise ToolFailed("edit-check: [tool.edit_check] must be a table")
    select, exclude = table.get("ruff-select", []), table.get("exclude", [])
    if not all(isinstance(v, list) and all(isinstance(s, str) for s in v) for v in (select, exclude)):
        raise ToolFailed("edit-check: [tool.edit_check] ruff-select and exclude must be lists of strings")
    path = rel.as_posix()
    # fnmatch has no `**`; letting `**/` match zero folders keeps a root conftest.py under `**/conftest.py`.
    if any(fnmatchcase(path, glob) or (glob.startswith("**/") and fnmatchcase(path, glob[3:]))
           for glob in exclude):
        return []
    return select


def ratchet_findings(root: Path, rel: Path, source: str | None = None,
                     require_ruff: bool = False, staged: bool = False) -> list[Finding]:
    """Findings for the repo's ratchet rules only; source as in _ruff."""
    rules = ratchet_rules(root, rel, staged=staged)
    if not rules:
        return []
    if staged:
        _staged_config_drift(root, rel)
    # --extend-select, not --select: under --select, RUF100 flags every noqa for a base rule as non-enabled.
    found = _ruff(["--extend-select", ",".join(rules)], root, rel, source, require_ruff=require_ruff)
    return [f for f in found if f.code.startswith(tuple(rules))]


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
    # -x, as the commit hook has: a variable set for a sourced library is used there, not "unused".
    # With it shellcheck also reports the sourced files' own findings, which are not this file's lines.
    proc = run_tool(["shellcheck", "-S", "warning", "-x", "-f", "json1", rel.as_posix()], root, ok=(0, 1))
    if proc is None:
        return []
    try:
        return [Finding(rel.as_posix(), int(item["line"]), f"SC{item['code']}", str(item["message"]))
                for item in json.loads(proc.stdout)["comments"] if item["file"] == rel.as_posix()]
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


SCAN_OK = re.compile(r"scan-ok:\s*\S")
QUOTED_SPAN = re.compile(r"'[^']*'|\"[^\"]*\"")
SHELL_OPERATORS = {"&&", "||", ";", "|", ">", ">>", "<", "2>", "2>>", "&", "#", "(", ")"}
GIT_SCAN_SUBCOMMANDS = {"ls-files", "status"}
GIT_VALUE_OPTIONS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def _dotted_name(func: ast.expr) -> str:
    parts: list[str] = []
    node: ast.expr = func
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return ""


def _split_tokens(text: str) -> list[str | None] | None:
    try:
        return list(shlex.split(text))
    except ValueError:
        return None


def _literal_argv(node: ast.expr) -> list[str | None] | None:
    """The statically known argv tokens of node, None elements for unknown ones; None when unknowable."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return _split_tokens(node.value)  # a shell-form call (os.system and kin) carries one string
    if isinstance(node, (ast.List, ast.Tuple)):
        tokens: list[str | None] = []
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                tokens.append(elt.value)
                continue
            nested = _literal_argv(elt) if isinstance(elt, ast.Call) else None
            tokens += nested if nested is not None else [None]
        return tokens
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "split" \
            and isinstance(node.func.value, ast.Constant) and isinstance(node.func.value.value, str):
        text = node.func.value.value
        split: list[str | None] = []
        if not node.args:
            split += text.split()
        elif len(node.args) == 1 and isinstance(node.args[0], ast.Constant) \
                and isinstance(node.args[0].value, str):
            split += text.split(node.args[0].value)
        else:
            return None
        return split
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _literal_argv(node.left), _literal_argv(node.right)
        return left + right if left is not None and right is not None else None
    return None


ENV_ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def _substitution_rest(candidate: str) -> str | None:
    """What follows a '$(' or '`' opener in candidate, None when it is not a bare opener.

    A token holding a space or a closing paren is a whole argv element (echo's
    argument), not the opener a shell string was split at.
    """
    if candidate.startswith("$("):
        rest = candidate[2:]
    elif candidate.startswith("`"):
        rest = candidate[1:]
    else:
        return None
    return None if ")" in rest or any(ch.isspace() for ch in rest) else rest


def _is_env_prefix(tok: str, after_env: bool) -> bool:
    """An env option or assignment between `env` and the command it runs."""
    return after_env and (tok.startswith("-") or ENV_ASSIGNMENT.match(tok) is not None)


def _prefix_after_env(tok: str, name: str, after_env: bool) -> bool | None:
    """The after-env state when tok is consumed as a command prefix, else None (it is the command)."""
    if _is_env_prefix(tok, after_env):
        return True
    if name in ("env", "command"):
        return True
    if ENV_ASSIGNMENT.match(tok):
        return after_env
    return None


def _command_git_index(tokens: list[str | None]) -> int | None:
    """Index of the first git token in command position, or None.

    Command position is the start of the argv, after a shell operator or a command
    substitution, or after an env assignment / env / command prefix at the start of
    a command. A git token anywhere else is an argument (echo git status), not the
    command. An unknown token spends the command position, so an unknowable argv
    is never refused for a later token.
    """
    at_command = True
    after_env = False
    for index, tok in enumerate(tokens):
        if tok is None:
            at_command = False
            after_env = False
            continue
        candidate = tok.strip("'\"")
        if (rest := _substitution_rest(candidate)) is not None:
            at_command = True
            after_env = False
            if Path(rest.strip("'\"")).name == "git":
                return index
            continue
        if tok in SHELL_OPERATORS:
            at_command = True
            after_env = False
            continue
        if not at_command:
            if tok.endswith(";"):
                at_command = True
            continue
        name = Path(candidate).name
        if name == "git":
            return index
        prefix = _prefix_after_env(tok, name, after_env)
        if prefix is not None:
            after_env = prefix
            continue
        at_command = tok.endswith(";")
    return None


def _bare_git_subcommand(tokens: list[str | None]) -> str | None:
    """The ls-files/status subcommand in tokens when no pathspec follows it, else None.

    Only a git token in command position counts (see _command_git_index).
    A pathspec is a non-option argument after the subcommand, or any argument after a `--` separator.
    An unknown token counts as a possible pathspec, so an unknowable argv is never refused.
    """
    index = _command_git_index(tokens)
    if index is None:
        return None
    subcommand, rest = _git_scan_rest(tokens, index + 1)
    if subcommand is None or _has_pathspec(_scoped_tokens(rest)):
        return None
    return subcommand


def _git_scan_rest(tokens: list[str | None], start: int) -> tuple[str | None, list[str | None]]:
    """The scan subcommand at or after start and what follows it; (None, []) for any other subcommand."""
    i = start
    while i < len(tokens):
        tok = tokens[i]
        if tok is None:
            return None, []
        cleaned = tok.rstrip(");")
        if cleaned in GIT_SCAN_SUBCOMMANDS:
            return cleaned, tokens[i + 1:]
        if cleaned in GIT_VALUE_OPTIONS:
            i += 2
            continue
        if tok.startswith("-"):
            i += 1
            continue
        return None, []  # some other subcommand; this check only names the two scan forms
    return None, []


def _scoped_tokens(rest: list[str | None]) -> list[str | None]:
    """Tokens after the subcommand, cut at the first shell operator (a string argv may carry one)."""
    scoped: list[str | None] = []
    for tok in rest:
        if tok in SHELL_OPERATORS:
            break
        scoped.append(tok)
    return scoped


def _has_pathspec(scoped: list[str | None]) -> bool:
    if "--" in scoped:
        return any(tok is not None for tok in scoped[scoped.index("--") + 1:])
    return any(tok is None or not tok.startswith("-") for tok in scoped)


class ScanAliases(NamedTuple):
    """Local names for the scan calls: walk/glob functions, module aliases, process callables."""

    walk_names: set[str]
    glob_names: set[str]
    os_names: set[str]
    subprocess_names: set[str]
    asyncio_names: set[str]
    process_names: set[str]
    exec_names: set[str]
    listdir_names: set[str]
    scandir_names: set[str]


def _scan_aliases(tree: ast.Module) -> ScanAliases:
    """Local names bound to os.walk, glob functions, the os/subprocess/asyncio modules, and process callables.

    The last two sets are bare names from from-imports: every process callable, and the
    subset bound to asyncio.create_subprocess_exec, whose argv is its varargs. The two after
    those are the bare from-imported os.listdir and os.scandir names.
    """
    walk_names: set[str] = set()
    glob_names: set[str] = set()
    os_names: set[str] = set()
    subprocess_names: set[str] = set()
    asyncio_names: set[str] = set()
    process_names: set[str] = set()
    exec_names: set[str] = set()
    listdir_names: set[str] = set()
    scandir_names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            walk_names |= {alias.asname or alias.name for alias in node.names if alias.name == "walk"}
            listdir_names |= {alias.asname or alias.name for alias in node.names if alias.name == "listdir"}
            scandir_names |= {alias.asname or alias.name for alias in node.names if alias.name == "scandir"}
            process_names |= {alias.asname or alias.name for alias in node.names if alias.name in OS_PROCESS_ATTRS}
        elif isinstance(node, ast.ImportFrom) and node.module == "glob":
            glob_names |= {alias.asname or alias.name for alias in node.names
                           if alias.name in ("glob", "iglob")}
        elif isinstance(node, ast.ImportFrom) and node.module == "subprocess":
            process_names |= {alias.asname or alias.name for alias in node.names if alias.name in SUBPROCESS_ATTRS}
        elif isinstance(node, ast.ImportFrom) and node.module == "asyncio":
            process_names |= {alias.asname or alias.name for alias in node.names if alias.name in ASYNCIO_ATTRS}
            exec_names |= {alias.asname or alias.name for alias in node.names
                           if alias.name == "create_subprocess_exec"}
        elif isinstance(node, ast.Import):
            os_names |= {alias.asname or alias.name for alias in node.names if alias.name == "os"}
            subprocess_names |= {alias.asname or alias.name for alias in node.names if alias.name == "subprocess"}
            asyncio_names |= {alias.asname or alias.name for alias in node.names if alias.name == "asyncio"}
    return ScanAliases(walk_names, glob_names, os_names, subprocess_names, asyncio_names, process_names,
                       exec_names, listdir_names, scandir_names)


def _is_process_call(func: ast.expr, subprocess_names: set[str], os_names: set[str],
                     asyncio_names: set[str], process_names: set[str]) -> bool:
    """A process launch by literal dotted name, a module alias, or a from-imported callable."""
    if _dotted_name(func) in PROCESS_CALLS:
        return True
    if isinstance(func, ast.Name):
        return func.id in process_names
    if isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name):
        if func.value.id in subprocess_names:
            return func.attr in SUBPROCESS_ATTRS
        if func.value.id in os_names:
            return func.attr in OS_PROCESS_ATTRS
        if func.value.id in asyncio_names:
            return func.attr in ASYNCIO_ATTRS
    return False


def _is_exec_call(func: ast.expr, asyncio_names: set[str], exec_names: set[str]) -> bool:
    """create_subprocess_exec by any of its spellings; its argv arrives as varargs."""
    if _dotted_name(func) == "asyncio.create_subprocess_exec":
        return True
    if isinstance(func, ast.Name):
        return func.id in exec_names
    return isinstance(func, ast.Attribute) and isinstance(func.value, ast.Name) \
        and func.value.id in asyncio_names and func.attr == "create_subprocess_exec"


def _vararg_tokens(node: ast.Call) -> list[str | None]:
    """The statically known tokens of an exec call's varargs; None for an unknown argument."""
    tokens: list[str | None] = []
    for arg in node.args:
        literal = _literal_argv(arg)
        if literal is None:
            tokens.append(None)
        else:
            tokens += literal
    return tokens


def _process_scan_message(node: ast.Call, is_exec: bool) -> str | None:
    """The bare-git message for a process call, or None when its argv is no bare scan."""
    tokens: list[str | None] | None
    if is_exec:
        # create_subprocess_exec takes the argv as varargs, not one list.
        tokens = _vararg_tokens(node)
    else:
        argv_node = node.args[0] if node.args else next(
            (kw.value for kw in node.keywords if kw.arg in ("args", "command")), None)
        tokens = _literal_argv(argv_node) if argv_node is not None else None
    subcommand = _bare_git_subcommand(tokens) if tokens is not None else None
    if subcommand is None:
        return None
    return (f"bare `git {subcommand}` with no pathspec scans the whole tree; add a pathspec, "
            "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")


def _enumerating_test_file(rel: Path) -> bool:
    """A Python test file for the repo-rooted enumeration scan: any file under tests/,
    harness/tests/, lib/tests/, bin/tests/, llm/tests/, git/tests/, zsh/tests/ or
    wezterm/tests/, and a pytest-named file (test_*.py or *_test.py) under skills/."""
    if rel.suffix != ".py":
        return False
    parts = rel.parts
    if parts[:1] == ("tests",) or parts[:2] in (("harness", "tests"), ("lib", "tests"), ("bin", "tests"),
                                                ("llm", "tests"), ("git", "tests"), ("zsh", "tests"), ("wezterm", "tests")):
        return True
    return bool(parts[:1] == ("skills",)) and pytest_file(rel)


def _is_file_path_call(node: ast.Call) -> bool:
    """`Path(__file__)` by any spelling: a bare Path or an attribute ending in Path."""
    func = node.func
    named = isinstance(func, ast.Name) and func.id == "Path" \
        or isinstance(func, ast.Attribute) and func.attr == "Path"
    return named and any(isinstance(arg, ast.Name) and arg.id == "__file__" for arg in node.args)


def _repo_rooted(expr: ast.expr, names: set[str]) -> bool:
    """Whether an expression is built on the checkout, by the same convention coupling uses:
    an ALL-CAPS name (REPO, ROOT, SKILLS_ROOT) names the checkout, a lowercase name is a home,
    a tmp_path or a fixture repo. A `Path(__file__)` chain is the checkout too, as is a name
    this file assigns from any of those (collected whole-file, like the import aliases)."""
    if isinstance(expr, ast.Name):
        # __file__ is this checkout's own path, whatever a helper does with it.
        return expr.id == "__file__" or expr.id in names or expr.id.isupper()
    if isinstance(expr, ast.Attribute):
        return expr.attr.isupper() or _repo_rooted(expr.value, names)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        return _repo_rooted(expr.left, names) or _repo_rooted(expr.right, names)
    if isinstance(expr, ast.Subscript):
        return _repo_rooted(expr.value, names)
    if isinstance(expr, ast.Call):
        if _is_file_path_call(expr):
            return True
        if isinstance(expr.func, ast.Attribute) and _repo_rooted(expr.func.value, names):
            return True
        return any(_repo_rooted(arg, names) for arg in expr.args)
    return False


def _repo_rooted_names(tree: ast.Module) -> set[str]:
    """Names assigned in this file from a repo-rooted expression, to a fixpoint so a chain
    (`TESTS = ROOT / "tests"; HERE = TESTS / "repo"`) resolves; scope-blind, like the aliases."""
    bound: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        if value is not None:
            bound += [(target.id, value) for target in targets if isinstance(target, ast.Name)]
    names: set[str] = set()
    grew = True
    while grew:
        grew = False
        for name, value in bound:
            if name not in names and _repo_rooted(value, names):
                names.add(name)
                grew = True
    return names


def _rooted_idiom(node: ast.Call, func: ast.expr, attr: str, rooted_names: set[str],
                  aliases: ScanAliases) -> str | None:
    """The repo-rooted enumeration idiom in a call, or None: `iterdir` on a rooted receiver,
    os.listdir/os.scandir (or their from-imports) on a rooted argument, and a single-level
    glob on a rooted receiver, pattern or `root_dir=`, module-qualified `glob.glob(pattern)`
    included. Keyword arguments (`pathname=`, `path=`, `root_dir=`) are judged like positional
    ones. A receiver name is rooted by either of two paths: it is ALL-CAPS (`isupper()`, the
    REPO/ROOT convention), or the whole-file assignment fixpoint binds it to a rooted value
    somewhere in the file. Fixture receivers (tmp_path and kin) are lowercase, so neither path
    roots them - unless a fixture receiver is itself ALL-CAPS or shares a name with a rooted
    assignment elsewhere in the file, in which case it fires too; the escape is a scan-ok:
    <reason> comment on the line. Accepted gaps, by construction: a callable obtained by
    getattr (no Attribute/Name call form), a bare `Path('.')` receiver or a lowercase name
    assigned only `Path('.')` (assigning it to an ALL-CAPS name does fire, by `isupper()`), an
    f-string pattern (JoinedStr is not rooted), and `os.listdir()` with no argument (no
    receiver expression to judge). A `**` glob is the caller's recursive branch, checked
    before this is consulted for its message."""
    if isinstance(func, ast.Attribute) and attr == "iterdir" and _repo_rooted(func.value, rooted_names):
        return "iterdir"
    pattern = node.args[0] if node.args else next(
        (kw.value for kw in node.keywords if kw.arg in ("pathname", "path")), None)
    root_dir = next((kw.value for kw in node.keywords if kw.arg == "root_dir"), None)
    rooted_pattern = pattern is not None and _repo_rooted(pattern, rooted_names)
    rooted_root_dir = root_dir is not None and _repo_rooted(root_dir, rooted_names)
    if isinstance(func, ast.Name) and func.id in aliases.glob_names:
        if rooted_pattern or rooted_root_dir:
            return "glob"
    if isinstance(func, ast.Attribute) and attr in ("glob", "iglob") and (
            _repo_rooted(func.value, rooted_names) or rooted_pattern or rooted_root_dir):
        return "glob"
    if rooted_pattern:
        dotted = _dotted_name(func)
        for idiom, bare in (("listdir", aliases.listdir_names), ("scandir", aliases.scandir_names)):
            if (isinstance(func, ast.Name) and func.id in bare) \
                    or dotted in {f"{name}.{idiom}" for name in aliases.os_names}:
                return idiom
    return None


def _python_scan_findings(rel: Path, source: str, tree: ast.Module) -> list[Finding]:
    try:
        explained = {
            token.start[0] for token in tokenize.generate_tokens(io.StringIO(source).readline)
            if token.type == tokenize.COMMENT and SCAN_OK.search(token.string)
        }
    except (tokenize.TokenError, IndentationError, SyntaxError):
        explained = set()
    aliases = _scan_aliases(tree)
    (walk_names, glob_names, os_names, subprocess_names, asyncio_names, process_names, exec_names,
     listdir_names, scandir_names) = aliases
    enumerating = _enumerating_test_file(rel)
    rooted_names = _repo_rooted_names(tree) if enumerating else set()
    found: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) \
                or not explained.isdisjoint(range(node.lineno, (node.end_lineno or node.lineno) + 1)):
            continue
        func = node.func
        attr = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        is_walk = (isinstance(func, ast.Name) and func.id in walk_names) \
            or _dotted_name(func) in {f"{name}.walk" for name in os_names}
        # Any receiver: a variable holding a Path is the common spelling, and a '**'
        # pattern on some other object's glob method still scans recursively.
        is_glob = (isinstance(func, ast.Name) and func.id in glob_names) \
            or (isinstance(func, ast.Attribute) and attr in ("glob", "iglob"))
        is_process = _is_process_call(func, subprocess_names, os_names, asyncio_names, process_names)
        is_exec = _is_exec_call(func, asyncio_names, exec_names)
        rooted_idiom = _rooted_idiom(node, func, attr, rooted_names, aliases) if enumerating else None
        message: str | None = None
        if is_walk:
            message = ("whole-tree `os.walk` scan; narrow the walk to the subtree you need, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif attr == "rglob":
            message = ("whole-tree `rglob` scan; narrow the walk to the subtree you need, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif is_glob and any(isinstance(arg, ast.Constant) and isinstance(arg.value, str) and "**" in arg.value
                             for arg in [*node.args, *(kw.value for kw in node.keywords)]):
            message = ("recursive `**` glob scan; narrow the glob to the subtree you need, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif rooted_idiom:
            message = (f"repo-rooted `{rooted_idiom}` enumeration in a test; name the files to read instead, "
                       "or add a scan-ok: <reason> comment for a deliberate whole-tree scan")
        elif is_process:
            message = _process_scan_message(node, is_exec)
        if message is not None:
            found.append(Finding(rel.as_posix(), node.lineno, "SCAN", message))
    return sorted(found, key=lambda finding: finding.line)


def _shell_scan_findings(rel: Path, source: str) -> list[Finding]:
    found: list[Finding] = []
    for lineno, line in enumerate(source.splitlines(), 1):
        stripped = line.strip()
        # Quoted spans are arguments, not comments: only an unquoted scan-ok explains the line.
        if not stripped or stripped.startswith("#") or SCAN_OK.search(QUOTED_SPAN.sub("", line)):
            continue
        prepared = line.replace("$(", " $( ").replace("`", " ` ")
        try:
            raw = shlex.split(prepared, comments=True)
        except ValueError:
            raw = prepared.split()
        # Keep a trailing ';' (or a lone one) as its own token: stripping it everywhere
        # would hide the command that follows it, which is in command position.
        tokens: list[str | None] = []
        for tok in raw:
            core = tok.rstrip(");")
            if core.endswith(("&&", "||")):
                tokens += [piece for piece in (core[:-2], core[-2:]) if piece]
                continue
            if core:
                tokens.append(core)
            if ";" in tok[len(core):]:
                tokens.append(";")
        subcommand = _bare_git_subcommand(tokens)
        if subcommand is not None:
            found.append(Finding(rel.as_posix(), lineno, "SCAN",
                                 f"bare `git {subcommand}` with no pathspec scans the whole tree; "
                                 "add a pathspec, or add a scan-ok: <reason> comment "
                                 "for a deliberate whole-tree scan"))
    return found


def scan_findings(rel: Path, source: str) -> list[Finding]:
    """Flag bare whole-tree scans: Python by AST call, shell by line. Mirrors process_findings."""
    if rel.suffix == ".py":
        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []  # The Python syntax check owns parse errors.
        return _python_scan_findings(rel, source, tree)
    if rel.suffix in (".sh", ".bash", ""):
        return _shell_scan_findings(rel, source)
    return []


def edited_scan_findings(root: Path, rel: Path) -> list[Finding]:
    return scan_findings(rel, (root / rel).read_text(encoding="utf-8"))


def _dated_record(rel: str) -> bool:
    """Whether rel sits in the dated records tree, spelled in parts so this tool reads no path there."""
    parts = Path(rel).parts
    return len(parts) > 2 and parts[:2] == ("docs", "decisions")


def _repo_root(cwd: Path) -> Path | None:
    proc = _git(cwd, "rev-parse", "--show-toplevel")
    return Path(proc.stdout.strip()).resolve() if proc is not None and proc.returncode == 0 else None


def _git_detail(proc: subprocess.CompletedProcess[str] | None) -> str:
    """One-line git failure detail for a ToolFailed message."""
    if proc is None:
        return "git could not run"
    return " ".join(proc.stderr.split()) or f"git exited {proc.returncode}"


def renames(root: Path, staged: bool, base: str) -> list[tuple[str, str]]:
    """(old, new) rename pairs of the diff: the index against HEAD staged, else the tree against base.

    A failed diff fails closed (ToolFailed), same as ratchet_changes on a bad base: a sweep that
    read the failure as "no renames" would exit 0 over a stale tree.
    """
    args = ["diff", "--cached", "-M", "--name-status", "--no-color"] if staged \
        else ["diff", "-M", "--name-status", "--no-color", base]
    proc = _git(root, *args)
    if proc is None or proc.returncode != 0:
        raise ToolFailed(f"edit-check: git diff against {'the index' if staged else base} "
                         f"failed in {root}: {_git_detail(proc)}")
    found = []
    for line in proc.stdout.splitlines():
        fields = line.split("\t")
        if len(fields) == 3 and fields[0].startswith("R"):
            found.append((fields[1], fields[2]))
    return found


def _join_commas(text: str) -> str:
    """Commas inside a join call as slashes, so os.path.join(old, sub) reads as old/sub.

    Depth is counted so a nested join collapses too. Residue: a directory held in a variable on
    another line (BASE = "old"; BASE + "/sub" or join(BASE, "sub")) spells no old path on the use
    line, and resolving it would need tracking assignments and rebindings across the file.
    """
    inside: set[int] = set()
    for opening in re.finditer(r"(?<![A-Za-z0-9_])join\w*\(", text):
        depth = 0
        for index in range(opening.end() - 1, len(text)):
            if text[index] == "(":
                depth += 1
            elif text[index] == ")":
                depth -= 1
                if depth == 0:
                    break
            elif text[index] == ",":
                inside.add(index)
    parts: list[str] = []
    after_comma = False
    for index, char in enumerate(text):
        if index in inside:
            parts.append("/")
            after_comma = True
        elif after_comma and char == " ":
            continue
        else:
            after_comma = False
            parts.append(char)
    return "".join(parts)


def _joined(line: str) -> str:
    """A line with quotes dropped and quoted joins collapsed, so "old" / "sub" reads as old/sub."""
    text = line.replace('"', "").replace("'", "").replace("\\", "/")
    collapsed = re.sub(r"\s+/\s+", "/", text).replace(")/", "/").replace("(/", "/")
    return _join_commas(collapsed)


def _path_spans(text: str, needle: str) -> list[tuple[int, int]]:
    """Spans where text spells needle as a whole path. A slash-less needle counts only under a
    checkout-root qualifier ($REPO/..., REPO/...): a file named by its basename alone, or built
    under a fixture root, is named all over, often rightly."""
    if "/" in needle:
        pattern = rf"(?<![A-Za-z0-9_.\-]){re.escape(needle)}(?![A-Za-z0-9_.\-])"
        return [match.span() for match in re.finditer(pattern, text)]
    pattern = r"(?:\$REPO/|\$\{REPO\}/|\$repo/|\$\{repo\}/|[A-Z_][A-Z0-9_]*/)" \
        + rf"({re.escape(needle)})(?![A-Za-z0-9_.\-])"
    return [match.span(1) for match in re.finditer(pattern, text)]


def _needle_hit(text: str, needle: str, new: str) -> bool:
    """Whether text spells needle as a whole path, outside any spelling of new that contains it."""
    if needle not in text:
        return False
    fresh = _path_spans(text, new)
    return any(not any(start < fresh_end and fresh_start < end for fresh_start, fresh_end in fresh)
               for start, end in _path_spans(text, needle))


def _dir_hit(text: str, gone_dir: str, new_dir: str) -> bool:
    """Whether text spells a gone directory as a path (oldlib/*.sh, oldlib/$name)."""
    fresh = [m.span() for m in re.finditer(rf"(?<![A-Za-z0-9_.\-]){re.escape(new_dir)}/", text)]
    for match in re.finditer(rf"(?<![A-Za-z0-9_.\-]){re.escape(gone_dir)}/", text):
        if not any(match.start() < end and start < match.end() for start, end in fresh):
            return True
    return "/" in gone_dir and _needle_hit(text, gone_dir, new_dir)


def _stale_hit(line: str, old: str, new: str, gone_dir: str | None) -> bool:
    """Whether line still spells old, or a gone old directory (a glob or loop variable over it)."""
    text = _joined(line)
    return _needle_hit(text, old, new) \
        or (gone_dir is not None and _dir_hit(text, gone_dir, Path(new).parent.as_posix()))


def _stale_in_file(root: Path, rel: str, renamed: list[tuple[str, str]], gone_dirs: set[str]) -> list[Finding]:
    path = root / rel
    if path.is_symlink():
        # The target is the file's whole content for this sweep, at line 1.
        try:
            lines = [os.readlink(path)]
        except OSError:
            return []
    else:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            return []
        if "\0" in text:
            return []
        lines = text.splitlines()
    found = []
    for lineno, line in enumerate(lines, 1):
        for old, new in renamed:
            parent = Path(old).parent.as_posix()
            if rel != new and _stale_hit(line, old, new, parent if parent in gone_dirs else None):
                found.append(Finding(rel, lineno, "STALE-PATH",
                                     f"stale reference to {old}, renamed to {new}; update it"))
    return found


def stale_findings(root: Path, staged: bool, base: str) -> list[Finding]:
    """References to renamed files' old paths across the tracked tree, as on disk.

    The destination file is exempt for its own rename (it may name where it came from) and
    docs/decisions/ is exempt (dated records are history). A directory spelling only counts
    when no tracked file remains under it, so a glob over a partly moved directory still passes.
    Contents are read as on disk in both modes; the rename diff alone is mode-scoped.
    """
    renamed = renames(root, staged, base)
    if not renamed:
        return []
    proc = _git(root, "ls-files", "-z")
    if proc is None or proc.returncode != 0:
        raise ToolFailed(f"edit-check: git ls-files failed in {root}: {_git_detail(proc)}")
    tracked = [p for p in proc.stdout.split("\0") if p]
    gone = {parent for old, _ in renamed if (parent := Path(old).parent.as_posix()) != "."
            and not any(p.startswith(parent + "/") for p in tracked)}
    found: list[Finding] = []
    for rel in tracked:
        if not _dated_record(rel):
            found += _stale_in_file(root, rel, renamed, gone)
    return sorted(found, key=lambda f: (f.path, f.line, f.message))


def _moved_findings(paths: list[Path], staged: bool, base: str) -> tuple[list[Finding], list[str]]:
    """The stale-path sweep for each checkout the given paths (or the cwd) belong to, once each,
    and one line per broken git probe, so a failed sweep exits nonzero like _file_findings."""
    roots: list[Path] = []
    for path in paths:
        located = locate(path)
        if located is not None and located[0] not in roots:
            roots.append(located[0])
    if not roots and (root := _repo_root(Path.cwd())) is not None:
        roots = [root]
    found: list[Finding] = []
    failures: list[str] = []
    for sweep_root in roots:
        try:
            found += stale_findings(sweep_root, staged, base)
        except ToolFailed as exc:
            if str(exc) not in failures:
                failures.append(str(exc))
    return found, failures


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
