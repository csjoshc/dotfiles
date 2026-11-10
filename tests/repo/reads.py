"""Which tracked paths a source file names: the reads behind tests/suites.toml and the folder seams.

Python: the strings the code spells (docstrings aside) and the modules it imports from another directory.
Shell: paths spelled from the checkout (`$REPO/...`) outside comments, which covers `source` lines.
Not seen: paths built at run time, a path spelled relative to the script's own directory, and Lua,
PowerShell and JavaScript sources.

`python3 -B tests/repo/reads.py` lists every read that crosses a top-level folder.
"""

import ast
import collections
import functools
import itertools
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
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
SHELL = (".sh", ".bash", ".zsh")
# A module name two tracked files share (conftest, run) names neither.
STEMS = collections.Counter(Path(p).stem for p in TRACKED if p.endswith(".py"))
MODULES = {Path(p).stem: p for p in TRACKED if p.endswith(".py") and STEMS[Path(p).stem] == 1}


@functools.cache
def parsed(path: str) -> ast.Module:
    return ast.parse((REPO / path).read_text())


def at_checkout(node: ast.expr) -> bool:
    # REPO and ROOT name the checkout; a lowercase name is a home, a tmp_path or a fixture repo.
    return isinstance(node, ast.Name) and node.id.isupper()


def strings(tree: ast.Module) -> Iterator[tuple[str, bool]]:
    """Each string the code spells, docstrings aside, and whether it starts at the checkout: a pathlib join
    onto a constant (`REPO / "utils" / "lib" / "common.sh"` is utils/lib/common.sh), or what follows `{REPO}` in an f-string."""
    docstrings = set()
    for node in ast.walk(tree):  # breadth first, so a docstring's owner comes before the docstring
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(first := node.body[0], ast.Expr):
                docstrings.add(id(first.value))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            yield node.value, False
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            root: ast.expr = node
            parts: list[ast.expr] = []
            while isinstance(root, ast.BinOp) and isinstance(root.op, ast.Div):
                parts.insert(0, root.right)
                root = root.left
            names = []
            for part in parts:
                if not (isinstance(part, ast.Constant) and isinstance(part.value, str)):
                    break
                names.append(part.value)
            if names:
                yield "/".join(names), at_checkout(root)
        elif isinstance(node, ast.JoinedStr):
            for before, part in itertools.pairwise(node.values):
                if isinstance(before, ast.FormattedValue) and at_checkout(before.value) and isinstance(part, ast.Constant):
                    yield str(part.value), True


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
    names = []
    for node in ast.walk(parsed(path)):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


@functools.cache
def named(path: str) -> frozenset[str]:
    """The tracked paths a Python file spells in its strings."""
    return frozenset(p for text, at_root in strings(parsed(path)) for p in paths_in(text, at_root))


@functools.cache
def sourced(script: str) -> frozenset[str]:
    if not script.endswith(".sh"):
        return frozenset()
    return frozenset(p for p in SOURCE_LINE.findall((REPO / script).read_text()) if p in FILES)


def folder(path: str) -> str:
    """The top-level folder of a tracked path; `.` for a file at the checkout root."""
    return path.split("/", 1)[0] if "/" in path else "."


def is_test(path: str) -> bool:
    name = Path(path).name
    return "tests" in Path(path).parts[:-1] or name.endswith("_test.py") or name.startswith("test_")


@functools.cache
def reads(path: str) -> frozenset[str]:
    """The tracked paths a Python or shell source reads; a directory ends in `/` and stands for all it holds."""
    found: set[str] = set()
    if path.endswith(".py"):
        found |= named(path)
        # A same-directory module wins the name, as it does on sys.path.
        found |= {MODULES[name] for name in imports(path)
                  if name in MODULES and name not in sys.stdlib_module_names
                  and Path(path).with_name(f"{name}.py").as_posix() not in FILES}
    elif path.endswith(SHELL):
        code = "\n".join(line for line in (REPO / path).read_text().splitlines() if not line.lstrip().startswith("#"))
        found |= {p for match in PATH_TOKEN.finditer(code) if (match.group(1) or "") in AT_CHECKOUT
                  for p in paths_in(match.group(0), False)}
    return frozenset(p if p in FILES else p + "/" for p in found)


def crossings() -> list[tuple[str, str]]:
    """(source, path) for every read by non-test code that leaves the source's top-level folder."""
    return sorted((src, path) for src in TRACKED if not is_test(src) and src.endswith((".py", *SHELL))
                  for path in reads(src) if folder(path) != folder(src))


if __name__ == "__main__":
    for src, path in crossings():
        print(src, path)
