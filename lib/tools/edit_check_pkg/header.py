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


__all__ = [  # shared packet names re-exported for standalone module import; stripped from the packet
    "argparse", "ast", "configparser", "io", "json", "os", "re", "shlex", "subprocess", "sys",
    "tokenize", "tomllib", "Callable", "Iterator", "ThreadPoolExecutor", "dataclass", "fnmatchcase",
    "Path", "NamedTuple", "TOOL_TIMEOUT", "PROBE_TIMEOUT", "MAX_FINDINGS", "HEADER",
    "COUPLING_HEADER", "BUG_CLASS", "PATCH_PATH", "PATH_KEYS", "PATCH_KEYS", "MAX_PATH_DEPTH",
    "SHELL_SHEBANG", "MYPY_LINE", "LUAC_LINE", "Finding", "ToolFailed",
]
