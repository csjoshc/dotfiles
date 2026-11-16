"""Which tracked paths a test names: the reads behind tests/suites.toml.

Python: the strings the code spells (docstrings aside); `imports` lists the modules a file imports.
Shell: the libraries a script sources from the checkout (`. "$REPO/..."`).
A mention counts here: a path a test only names still selects that test, which is the safe side.
skills/hooks/coupling.py reads code for the folder graph by a stricter rule, and in every language.
"""

import ast
import functools
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "skills/hooks"))
import coupling  # noqa: E402 - the one walker of the strings and imports of a Python source

TRACKED = subprocess.run(["git", "-C", str(REPO), "ls-files"], capture_output=True, text=True, timeout=30,
                         check=True).stdout.splitlines()
FILES = set(TRACKED)
DIRS = {d.as_posix() for p in TRACKED for d in Path(p).parents} - {"."}
# Leads that start a path at the checkout: `./`, or a shell variable the tests set to it or a dir in it
# (git_test.py and vscode_test.py set LIB to utils/lib/).
AT_CHECKOUT = {"./": "", "$REPO/": "", "$repo/": "", "$LIB/": "utils/lib/"}
PATH_TOKEN = re.compile(r"(\$\w+/|\./|/)?([\w.-]+(?:/[\w.-]+)*)")
# `. "$REPO/utils/lib/common.sh"`, the way utils/lib/check.sh and the bootstrap scripts load a library.
SOURCE_LINE = re.compile(r'^\s*(?:\.|source) "?\$(?:REPO|repo)/([\w./-]+)', re.MULTILINE)


@functools.cache
def parsed(path: str) -> ast.Module:
    return ast.parse((REPO / path).read_text())


def paths_in(text: str, at_root: bool) -> Iterator[str]:
    """The tracked files and dirs `text` names, relative to the checkout."""
    for match in PATH_TOKEN.finditer(text):
        lead, path = match.group(1) or "", match.group(2)
        rooted = lead in AT_CHECKOUT or (at_root and match.start() == 0)
        path = AT_CHECKOUT.get(lead, "") + path
        # A one-segment dir (git, lib, zsh) is as often a command or a word, and a root-level file needs a
        # spelling from the root: a bare README.md or AGENTS.md is as often in a home or a temp repo.
        if (path in DIRS and "/" in path) or (path in FILES and ("/" in path or rooted)):
            yield path


def imports(path: str) -> list[str]:
    """The module names `path` imports, as written."""
    return coupling.imports(parsed(path))


@functools.cache
def named(path: str) -> frozenset[str]:
    """The tracked paths a Python file spells in its strings."""
    return frozenset(p for text, at_root in coupling.strings(parsed(path)) for p in paths_in(text, at_root))


@functools.cache
def sourced(script: str) -> frozenset[str]:
    if not script.endswith(".sh"):
        return frozenset()
    return frozenset(p for p in SOURCE_LINE.findall((REPO / script).read_text()) if p in FILES)
