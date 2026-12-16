#!/usr/bin/env python3
"""Folder coupling of a git checkout: which top-level folder reads which, and how far that is from a tree.

A read is a tracked path the code anchors: a whole string or a bare word, or a path after a variable, a
`/` or a `..` (`$REPO/lib/notify-tmux.sh`, `REPO .. "/lib/project_label.py"`, `../harness/managed.json`). A path inside
a sentence, a comment or a docstring is a mention and is left out. A Python import is a read too: of the
module beside the source, as on sys.path, else of the one file in the checkout of that name, alone (`lease`)
or with its package (`avlib.core`). A package is its `__init__.py`, named the same two ways (`board`,
`avlib.board`). A longer name is read through its package: `avlib.act.press` is `press.py` beside
`avlib/act/__init__.py`, whatever other directory is named `act`.
Read this way: Python, shell (a shebang or an rc name marks a file with no suffix), Lua, PowerShell,
JavaScript and TypeScript, and the JSON, TOML, YAML and tmux files that name paths as data.
Not seen: a path built at run time, a file reached through an installed link (`~/.local/bin/...`), a glob
under a one-word dir (`wsl/*.py`), and prose (Markdown). A test is a source like any other: testing a folder
brings along whatever its tests read, so test-time coupling counts toward the folder's measure, and a loop
a test closes fails the gates the way one in shipped code does.
Nor, between files of one folder, a Lua `require` or a shell file sourced by its bare name (`. "$here/lib.sh"`).

The measure is Lakos's (Large-Scale C++ Software Design, 1996, chapter 4), with a top-level folder as his
component; `.` is the files at the checkout root. CCD (cumulative component dependency) is, for each
folder, itself plus every folder it reaches, summed: what a test of each folder brings along. NCCD is CCD
over the CCD of a balanced binary tree with as many folders, (N+1)*log2(N+1) - N. About 1.0 is a tree,
under it is flatter, over it is more tangled, and a cycle costs most: every folder on it brings all the
others. Nothing is stored: compare a run on a branch with a run on main.

Package mode (`--packages`) keeps the folder mode above as the default and adds the production
reading. A package is the longest ancestor directory holding a manifest `component.json` with a
`components` list, so a depth-2 manifest (`platform/linux`) is a package and its physical parent is
not. Root files and `.cursor/` are the orchestrator and no node; the retained top-level `tests/`
folder is the `contracts` dev package, a node of the dev graph only. A folder with shipped files
and no such manifest is counted by its top-level folder and listed as unmanifested. A manifest may
declare top-level `deps` (production package names) and `dev_deps` (dev package names); names are
package node names as printed (`lib`, `platform/linux`). Test files, under any `tests/` or `testsupport/` or matching
the test names above, feed the dev graph only, and the named test doubles (`fake_beads`, `hand_built`
stems anywhere, in shipped directories too) are dev sources as well. In package mode a manifest file is a declaration,
not a runtime read, and a path anchored at a fixture, sandbox or pack directory (`tmp_path`, a
seeded repo root, `$dir/`) is not a read of the checkout path it spells, while a checkout-anchored
path (an ALL-CAPS or `Path(__file__)` root in Python, `$REPO/` in shell data) counts even when
copied into a sandbox. A string literal that follows an unknown (non-constant, unrooted) argument
in the same call, or that is a piece of an f-string, is fixture-relative data on that literal
alone (`open(dest, 'other/tool.py')`, a helper writing into a directory it was handed). Rootedness propagates whole-file: a name assigned from a rooted
expression, a parameter defaulted from one, a parameter a call site in the same file passes
one to, and a `cast(...)` around a `__file__` all root their paths, so `root.parent / "lib" /
"plan_reasons.py"` over such a parameter is the read it spells. A load the reader cannot
resolve to a tracked file is listed as unresolved-load in exactly the forms it can prove,
and dropped below them: a subprocess or importlib target built over a rooted name with a
variable segment, in any source (a rooted `Path(...)` call included); in shipped (non-dev)
sources, such a target whose first segment is a variable over an unknown root followed by a
top-level folder with a file under it (`f'{root}/lib/tool.py'`, `root/'lib'/v/'tool.py'`), an
f-string target whose first literal segment is a top-level folder and a later segment varies
(`f'lib/{v}/tool.py'`), and a Div path over a bare-name, attribute, subscript or +-joined
anchor the file neither roots nor fixture-binds, with at least two leading literal segments
starting at a top-level folder (`root/'lib'/'tool.py'`, `roots[0]/'lib'/'tool.py'`,
`(root+'x')/'lib'/'tool.py'`); and shell-like load lines whose quoted path varies after a
literal segment. An assigned program name is followed through its assignments, so a program
bound twice (`p = ...; q = p; subprocess.run([q])`) surfaces as the assigned-once form does,
and a program bound from a call to a helper defined in the same file surfaces as the return
form the helper spells, through its assignments too (`p = make(root, v); q = p` over a helper
returning `root / 'lib' / v / 'tool.py'` surfaces `lib/<var>/tool.py`; a helper that assigns
the form locally and returns the name, `p = root / 'lib' / v / 'tool.py'; return p`, surfaces
the same), however long the same-file helper chain that spells it. A cycle through helpers or
returned names spells no provable form and drops.
Below the thresholds a spelling is dropped on purpose: an unrooted call anchor
(`venv()/'bin'/'python'`, `get_root()/'lib'/v/'tool.py'`, `f'{get_root()}/lib/tool.py'`,
`f'{get_root()}/lib/{v}/tool.py'` are computed paths; a name bound from an unrooted call is
the same anchor spelled through a variable, propagated whole-file like the rooted and fixture
names (assignment, parameter default or call site, helper return), so `r = get_root()` then
`r/'lib'/v/'tool.py'` drops in a load or not; a rooted call is the rooted form above, and
`str(...)`/`Path(...)` around an anchor changes nothing (`f'{str(REPO)}/lib/{v}/tool.py'`
surfaces, `f'{str(tmp_path)}/lib/{v}/tool.py'` drops), one leading literal segment
(`state.parent/'config'` is a state file), a fixture-anchored path (a name bound from
`tmp_path`/`tmpdir`/`sandbox`/`tmp`/`fixture`, propagated whole-file, so
`f'{tmp_path}/lib/{v}/tool.py'` is authored sandbox data, and a fixture first segment drops
however later segments vary, rooted ones included: `f'{tmp_path}/lib/{REPO}/tool.py'`), and
any unknown-root path in a
dev source (test files and the named test doubles: the authored sandbox layout). The
thresholds are measured, not guessed: on this tree the reader proves exactly 1
unresolved-load (the rooted `wsl/tests/test_codex_hooks.py` herdr build), and loosening the
Div fallback from two leading literals to one would flag 1 shipped Python path and 74 Python
paths in all sources - 4 of them already at the two-literal threshold, in dev sources the
gate drops: state files and authored sandbox layouts, not built loads. Re-measure by
counting the `_pkg_div_fallbacks` candidates at `len(names) < 1` over the tracked Python
files. The budget file's
`[nccd_packages]` section carries the package-mode ceilings: `prod` for the production graph,
a package name for its shipped internal graph, each equal to its measure when set. With
`--budget PATH`, `--packages` exits 1 when measured prod NCCD is over the prod ceiling or
the prod graph has a cycle, and 2 when a budget passed to it carries no prod ceiling.
The same budget mode also exits 1 on a dev-graph cycle, a shipped internal cycle in any
package, an undeclared prod edge, a stale prod declaration, or a shipped internal NCCD over
its package ceiling; undeclared dev edges and stale dev declarations stay reported, not
enforced. Without a budget only a prod cycle fails.
The folder ceilings (`max_nccd`, `[nccd_folders]`) are retired: `--against --budget PATH`
on a file carrying none of them exits 2 naming the retirement, while `--against` without
a budget still reports both measures and the new-loop findings.

A change is judged against the commit it starts from, so there is no list to keep:
loop       a new link between two folders that puts them on a loop they were not on: the folder read
           already reaches the reader. `--staged` exits 1 on one; a reason on the line that spells the
           path, as `link-ok: <reason>`, lets it through. The same holds one level down, between two
           files of one top-level folder: a file that now reads a file which already reaches it.
tangle     a new link between two folders that were on one loop already.
fan-out    a new link that leaves a folder reading more than three others.
interface  the first read of a file from outside its folder, along a link that exists.
lib/tools/edit_check.py prints all three after an edit, in a repo whose root pyproject sets
`coupling = true` under [tool.edit_check].

Run inside the checkout:
python3 -B coupling.py           the measure, each cycle with the cheapest way out of it, and the links
                                 whose removal lowers CCD most
python3 -B coupling.py A B       the reads behind the link from folder A to folder B
python3 -B coupling.py A         the same measure inside folder A, with its files as the components
python3 -B coupling.py --packages [--budget PATH]
                                 the package-mode measures: prod and dev graphs, per-package
                                 shipped internal graphs, and declaration findings; with a
                                 budget, exit 1 on a prod cycle or prod NCCD over its ceiling,
                                 a dev or internal cycle, an undeclared or stale prod
                                 declaration, or an internal NCCD over its ceiling (a depth-2
                                 cycle between packages under one folder is invisible to the
                                 folder mode, which is why this mode fails it)
python3 -B coupling.py --staged  the loops the index adds to HEAD (pre-commit)
python3 -B coupling.py --against REF [--budget PATH]
                                 CCD and NCCD at the merge-base with REF and now, and what the change
                                 adds; exit 1 on a new loop, between folders or inside one, or when NCCD rose
                                 and a new link (a tangle or a fan-out) has no `link-ok:` reason.
                                 PATH is the caller's retired folder-ceiling file, read only when passed;
                                 a file with no folder ceilings exits 2, a missing file names none;
                                 without PATH there are no ceilings
"""
from __future__ import annotations

import ast
import collections
import contextlib
import hashlib
import itertools
import json
import math
import os
import posixpath
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

# Variables that hold the checkout. A root-level file needs one before it: a bare README.md or AGENTS.md
# is as often in a home or a temp repo.
AT_CHECKOUT = ("$REPO/", "$repo/")
# The line and block comment of each kind of source the token reader takes; JSON has neither. `#{` is a
# tmux format and `${x#y}` a shell expansion, so a `#` opens a comment only before a space or a `!`.
HASH = r"#(?=[\s!]|$)"
SYNTAX: dict[str, tuple[str | None, str | None]] = {
    **dict.fromkeys((".sh", ".bash", ".zsh", ".toml", ".yaml", ".yml", ".conf"), (HASH, None)),
    **dict.fromkeys((".ps1", ".psm1"), (HASH, r"<#.*?#>")),
    **dict.fromkeys((".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"), ("//", r"/\*.*?\*/")),
    ".lua": ("--", None),
    ".json": (None, None),
}
RC_NAMES = {"zshrc", "zprofile", "zshenv", "bashrc"}
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'')
# A path and what anchors it: a variable (`$REPO/`, `${repo}/`, `$env:HOME\`), the end of an expansion or
# a placeholder (`}/`, `)/`), or a bare separator after a concatenation.
ANCHORED = re.compile(r"(\$\{?[\w:]+\}?[/\\]+|[})\]][/\\]+|[/\\]+)?([\w.-]+(?:[/\\]+[\w.-]+)*)")

ALLOWED = re.compile(r"link-ok:\s*\S")
# Seconds per git call. A per-edit run sits in a hook the harness kills at 15 s, so it stays short; the
# pre-push gate has no such budget and lists a whole-repo diff, which a WSL checkout on /mnt/c took 21 s over.
GIT_TIMEOUT = 5.0
GATE_TIMEOUT = 120.0
# Bump when a reader change could alter a cached base side beyond what the module hash below already
# catches (any edit to this file changes that hash, so this is the belt to its braces).
READER_VERSION = 1
try:  # hashed at import, so the key names the reader actually loaded, not a later edit in a long process
    _MODULE_SHA = hashlib.sha256(Path(__file__).resolve().read_bytes()).hexdigest()
except OSError:
    _MODULE_SHA = "unknown"

Graph = Mapping[str, set[str]]
Finding = tuple[str, int, str, str]  # path, line, code, message


@dataclass(frozen=True)
class Checkout:
    """A checkout's tracked files, the directories that hold them, and each Python module one file alone names
    (two files share `conftest` or `run`, so those name neither). A file is named with its directory too
    (`avlib.core`, and `avlib` for its `__init__.py`) when one directory of that name holds Python, and so is
    the `__init__.py` of a package in that directory (`avlib.board`). A longer name has no entry here: `named`
    looks it up through the entry of its package (`avlib.board.state` is `state.py` beside the file of
    `avlib.board`), so a second directory called `board` hides no module of the package."""
    root: Path
    files: frozenset[str]
    dirs: frozenset[str]
    modules: Mapping[str, str]


def folder(path: str) -> str:
    """The top-level folder of a tracked path; `.` for a file at the checkout root."""
    return path.split("/", 1)[0] if "/" in path else "."


def is_test(path: str) -> bool:
    """A test or a skill's eval fixture. Still a source: testing a folder brings along whatever its tests read."""
    name = Path(path).name
    return (bool({"tests", "testsupport", "evals"} & set(Path(path).parts[:-1])) or name.endswith("_test.py")
            or name.startswith(("test_", "test.", "test-")) or ".test." in name)


def at_checkout(node: ast.expr) -> bool:
    # REPO and ROOT name the checkout; a lowercase name is a home, a tmp_path or a fixture repo.
    return isinstance(node, ast.Name) and node.id.isupper()


def strings(tree: ast.Module) -> Iterator[tuple[str, bool]]:
    """Each string the code spells, docstrings aside, and whether it starts at the checkout: a pathlib join
    onto a constant (`REPO / "lib" / "shell" / "common.sh"` is lib/shell/common.sh), or what follows `{REPO}` in an f-string."""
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


def module_file(name: str, base: str, relative: bool, repo: Checkout) -> str | None:
    """The tracked file a dotted module name means from directory `base`: beside it first, then, unless the
    import is relative, the one file in the checkout of that name."""
    parts = name.split(".") if name else []
    if not relative and (not parts or parts[0] in sys.stdlib_module_names):
        return None
    beside = posixpath.normpath(posixpath.join(base, *parts))
    for path in ((f"{beside}.py",) if parts else ()) + (f"{beside}/__init__.py",):
        if path in repo.files:
            return path
    return None if relative else named(parts, repo)


def named(parts: list[str], repo: Checkout) -> str | None:
    """The one file in the checkout that a dotted name means from anywhere. A name of three or more parts is
    looked up through its package first: where the parts before the last name an `__init__.py`, the last is
    the module beside that file, else the package there. `act.press` names no file once a second directory
    called `act` holds Python, and `avlib.act.press` still does. A name not found that way, and any shorter
    one, is the file the checkout lists under its last two parts."""
    package = named(parts[:-1], repo) if len(parts) > 2 else None
    if package and package.endswith("/__init__.py"):
        inside = f"{posixpath.dirname(package)}/{parts[-1]}"
        for path in (f"{inside}.py", f"{inside}/__init__.py"):
            if path in repo.files:
                return path
    return repo.modules.get(".".join(parts[-2:]))


def imported(tree: ast.Module, src: str, repo: Checkout) -> Iterator[tuple[str, int]]:
    """(file, line) for each import that names one tracked file. `from pkg import name` is the module
    pkg/name.py when there is one, else the file of pkg itself."""
    here = posixpath.dirname(src)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            wanted = [(alias.lineno, [alias.name]) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            wanted = [(alias.lineno, [f"{module}.{alias.name}".lstrip("."), module]) for alias in node.names]
        else:
            continue
        level = getattr(node, "level", 0)
        base = posixpath.normpath(posixpath.join(here, *[".."] * (level - 1))) if level else here
        for line, names in wanted:
            found = next((path for name in names if (path := module_file(name, base, bool(level), repo))), None)
            if found:
                yield found, line


def marks(src: str, text: str) -> tuple[str | None, str | None] | None:
    """The line and block comment of a source the token reader takes; None for any other file."""
    if suffix := Path(src).suffix:
        return SYNTAX.get(suffix)
    shell = Path(src).name in RC_NAMES or re.match(r"#!.*\b(sh|bash|zsh)\b", text)
    return SYNTAX[".sh"] if shell else None


def spans(text: str, line: str | None, block: str | None) -> Iterator[tuple[str, bool]]:
    """Source text as (piece, bare), comments dropped: the inside of each one-line quoted string, and the code
    around it as bare. A string that runs over lines (a heredoc, a here-string) reads as bare code."""
    if block:
        text = re.sub(block, "", text, flags=re.DOTALL)
    for row in text.splitlines():
        if line:
            row = re.split(rf"(?:^|\s){line}", row, maxsplit=1)[0]
        end = 0
        for match in QUOTED.finditer(row):
            yield row[end:match.start()], True
            yield match.group(1) if match.group(1) is not None else match.group(2), False
            end = match.end()
        yield row[end:], True


def tracked(path: str, src: str, rooted: bool, repo: Checkout) -> str | None:
    """The tracked file or dir that `path`, spelled in `src`, names."""
    parts = path.split("/")
    if not set(parts) - {".", ".."}:  # `..` alone is Lua's concatenation, `.` the shell's source
        return None
    if ".." in parts or parts[0] == ".":
        # From the source's own directory; else what follows the last `..`, from the checkout
        # (a file in a folder that is linked into a config dir climbs out of that dir).
        own = posixpath.normpath(posixpath.join(posixpath.dirname(src), path))
        rest = "/".join(parts[len(parts) - parts[::-1].index(".."):] if ".." in parts else parts[1:])
        return next((p for p in (own, rest) if p in repo.files or p in repo.dirs), None)
    # A one-segment dir (git, lib, zsh) is as often a command or a word.
    if (path in repo.dirs and "/" in path) or (path in repo.files and ("/" in path or rooted)):
        return path
    return None


def spelled(text: str, src: str, repo: Checkout, bare: bool = False, at_root: bool = False) -> Iterator[str]:
    """The tracked paths one string or piece of code anchors; `bare` is code outside a string, where every
    word stands alone, and `at_root` a string that starts at the checkout."""
    whole = text.strip().rstrip("/\\*")  # `wezterm/lib/**` and `obsidian/plugins/` name the directory
    for match in ANCHORED.finditer(text):
        lead, path = match.group(1) or "", re.sub(r"[/\\]+", "/", match.group(2))
        start = at_root and match.start() == 0
        if lead or bare or start or match.group(0) == whole:
            found = tracked(path, src, start or lead in AT_CHECKOUT, repo)
            if found:
                yield found


def reads(text: str, src: str, repo: Checkout) -> set[str]:
    """The tracked paths the text of source `src` reads: what it anchors and, for Python, what it imports."""
    if src.endswith(".py"):
        try:
            tree = ast.parse(text)
        except SyntaxError:  # an edit in progress: nothing can be said about it yet
            return set()
        found = {p for piece, at_root in strings(tree) for p in spelled(piece, src, repo, at_root=at_root)}
        return found | {path for path, _ in imported(tree, src, repo)}
    syntax = marks(src, text)
    return {p for piece, bare in spans(text, *syntax) for p in spelled(piece, src, repo, bare)} if syntax else set()


def readable(path: str) -> bool:
    """A file the reader takes: a suffix it knows or none."""
    return Path(path).suffix in ("", ".py", *SYNTAX)


def outside(text: str, src: str, repo: Checkout) -> set[str]:
    """The reads of one source that leave its top-level folder; a directory ends in `/` and stands for all it holds."""
    return {path if path in repo.files else path + "/" for path in reads(text, src, repo) if folder(path) != folder(src)}


def inside(text: str, src: str, repo: Checkout) -> set[str]:
    """The source files one source reads in its own top-level folder: the links a loop between files is made of."""
    return {path for path in reads(text, src, repo) if folder(path) == folder(src) and path != src
            and path in repo.files and readable(path)}


def linked(text: str, src: str, repo: Checkout) -> set[str]:
    """Every read of one source that can add a link: what leaves its top-level folder, and each file inside it."""
    return outside(text, src, repo) | inside(text, src, repo)


def line_of(text: str, path: str, src: str, repo: Checkout) -> int:
    """The line of the import in `src` that reads `path`, else the first line that spells the last part of
    `path`; 1 when none does."""
    if src.endswith(".py"):
        with contextlib.suppress(SyntaxError):
            lines = [line for found, line in imported(ast.parse(text), src, repo) if found == path]
            if lines:
                return min(lines)
    name = Path(path.rstrip("/")).name
    rows = text.splitlines()
    for word in (name, name.removesuffix(".py")):
        for number, row in enumerate(rows, 1):
            if word in row:
                return number
    return 1


def _pkg_is_file_expr(expr: ast.expr) -> bool:
    """Whether an expression denotes some module's `__file__`, bare or wrapped: a `cast(...)`, `str(...)`
    or `Path(...)` around a bare or attribute `__file__` still denotes that file."""
    if isinstance(expr, ast.Name):
        return expr.id == "__file__"
    if isinstance(expr, ast.Attribute):
        return expr.attr == "__file__"
    if isinstance(expr, ast.Call):
        func = expr.func
        named = isinstance(func, ast.Name) and func.id in {"cast", "str", "Path"} \
            or isinstance(func, ast.Attribute) and func.attr in {"cast", "Path"}
        return bool(named and any(_pkg_is_file_expr(arg) for arg in expr.args))
    return False


def _pkg_file_path_call(node: ast.Call) -> bool:
    func = node.func
    named = isinstance(func, ast.Name) and func.id == "Path" or isinstance(func, ast.Attribute) and func.attr == "Path"
    return bool(named and any(_pkg_is_file_expr(arg) for arg in node.args))


def _pkg_rooted(expr: ast.expr, names: set[str]) -> bool:
    """Whether a Python expression is built on the checkout: an ALL-CAPS name, a `Path(__file__)` chain,
    or a name this file assigns from either. A lowercase name is a home, a tmp_path or a fixture repo,
    the convention the folder reader and edit_check already use."""
    if isinstance(expr, ast.Name):
        return expr.id == "__file__" or expr.id in names or expr.id.isupper()
    if isinstance(expr, ast.Attribute):
        return expr.attr == "__file__" or expr.attr.isupper() or _pkg_rooted(expr.value, names)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        return _pkg_rooted(expr.left, names) or _pkg_rooted(expr.right, names)
    if isinstance(expr, ast.Subscript):
        return _pkg_rooted(expr.value, names)
    if isinstance(expr, ast.Call):
        if _pkg_file_path_call(expr) or _pkg_is_file_expr(expr):
            return True
        func = expr.func
        if (isinstance(func, ast.Name) and func.id == "cast") or (isinstance(func, ast.Attribute) and func.attr == "cast"):
            return any(_pkg_rooted(arg, names) for arg in expr.args)
        if isinstance(expr.func, ast.Attribute) and _pkg_rooted(expr.func.value, names):
            return True
        return any(_pkg_rooted(arg, names) for arg in expr.args)
    return False


def _pkg_assignment_bindings(tree: ast.Module) -> list[tuple[str, ast.expr]]:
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
    return bound


def _pkg_functions(tree: ast.Module) -> tuple[dict[str, tuple[list[str], list[str]]], list[tuple[str, ast.expr]]]:
    """Function name to (all parameter names, positional parameter names), and the bindings a
    parameter default makes: a parameter defaulted from a rooted value is rooted in its body."""
    functions: dict[str, tuple[list[str], list[str]]] = {}
    bound: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        positional = [arg.arg for arg in (*node.args.posonlyargs, *node.args.args)]
        kwonly = [arg.arg for arg in node.args.kwonlyargs]
        functions[node.name] = ([*positional, *kwonly], positional)
        bound += list(zip(reversed(positional), reversed(node.args.defaults), strict=False))
        bound += [(name, default) for name, default in zip(kwonly, node.args.kw_defaults, strict=False)
                  if default is not None]
    return functions, bound


def _pkg_callsite_bindings(tree: ast.Module,
                           functions: Mapping[str, tuple[list[str], list[str]]]) -> list[tuple[str, ast.expr]]:
    """The bindings a call in this file makes: a parameter ever passed a rooted (or fixture) value
    at a call site in the same file carries that character in its body, scope-blind like assignments."""
    bound: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if name is None or name not in functions:
            continue
        all_names, positional = functions[name]
        bound += [(positional[i], arg) for i, arg in enumerate(node.args) if i < len(positional)]
        bound += [(kw.arg, kw.value) for kw in node.keywords if kw.arg in all_names]
    return bound


def _pkg_bindings(tree: ast.Module) -> list[tuple[str, ast.expr]]:
    functions, defaults = _pkg_functions(tree)
    return _pkg_assignment_bindings(tree) + defaults + _pkg_callsite_bindings(tree, functions)


def _pkg_rooted_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    grew = True
    while grew:
        grew = False
        for name, value in _pkg_bindings(tree):
            if name not in names and _pkg_rooted(value, names):
                names.add(name)
                grew = True
    return names


_PKG_FIXTURE_SEEDS = {"tmp_path", "tmpdir", "tmp_path_factory", "sandbox", "tmp", "fixture"}


def _pkg_refers_fixture(expr: ast.expr, names: set[str]) -> bool:
    return any(isinstance(node, ast.Name) and node.id in names for node in ast.walk(expr))


def _pkg_function_returns(tree: ast.Module) -> list[tuple[str, ast.expr]]:
    found: list[tuple[str, ast.expr]] = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            found += [(node.name, sub.value) for sub in ast.walk(node)
                      if isinstance(sub, ast.Return) and sub.value is not None]
    return found


def _pkg_fixture_names(tree: ast.Module) -> set[str]:
    """Names this file binds from a fixture root (`tmp_path` and kin, by assignment, parameter
    default or call site), to a fixpoint: a Div path over one of these is authored fixture data,
    where a Div path over a name bound from nothing rooted or fixture is an unknown root."""
    names = set(_PKG_FIXTURE_SEEDS)
    bound = _pkg_bindings(tree) + _pkg_function_returns(tree)
    grew = True
    while grew:
        grew = False
        for name, value in bound:
            if name not in names and _pkg_refers_fixture(value, names):
                names.add(name)
                grew = True
    return names


def _pkg_unwrapped_call(expr: ast.expr) -> ast.expr:
    """The anchor inside `str(...)`/`Path(...)` wrappers: they change the spelling, not the provenance."""
    while isinstance(expr, ast.Call) and expr.args:
        func = expr.func
        named = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else None
        if named not in ("str", "Path"):
            break
        expr = expr.args[0]
    return expr


def _pkg_computed_names(tree: ast.Module, rooted: set[str]) -> set[str]:
    """Names this file binds from an unrooted call (`r = get_root()`, a parameter ever passed one, a
    helper returning one), to a fixpoint like the fixture names: a name so bound is the call anchor
    itself spelled through a variable, computed wherever the call would be, while a name bound from a
    rooted call stays rooted and never lands here."""
    names: set[str] = set()
    bound = _pkg_bindings(tree) + _pkg_function_returns(tree)
    grew = True
    while grew:
        grew = False
        for name, value in bound:
            if name in names or name in rooted:
                continue
            anchor = _pkg_unwrapped_call(value)
            if (isinstance(anchor, ast.Call) and not _pkg_rooted(anchor, rooted)) \
                    or _pkg_refers_fixture(value, names):
                names.add(name)
                grew = True
    return names


def _pkg_docstrings(tree: ast.Module) -> set[int]:
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.body and isinstance(first := node.body[0], ast.Expr):
                docstrings.add(id(first.value))
    return docstrings


def _pkg_fixture_call_arg(node: ast.Constant, parents: dict[int, ast.AST], rooted: set[str]) -> bool:
    """A literal after an unknown argument in the same call (`open(dest, 'x/y.py')`, a helper handed a
    directory) is fixture-relative data, not a checkout read; so is a piece of an f-string."""
    parent = parents.get(id(node))
    if isinstance(parent, ast.JoinedStr):
        return True
    if not isinstance(parent, ast.Call):
        return False
    for arg in parent.args:
        if arg is node:
            return False
        if not isinstance(arg, ast.Constant) and not _pkg_rooted(arg, rooted):
            return True
    return False


def _pkg_binop_fixture(node: ast.Constant, parents: dict[int, ast.AST], rooted: set[str]) -> bool:
    top: ast.AST = node
    while isinstance(parents.get(id(top)), ast.BinOp):
        top = parents[id(top)]  # type: ignore[assignment]
    if not isinstance(top, ast.BinOp):
        return False
    left: ast.expr = top
    while isinstance(left, ast.BinOp) and isinstance(left.op, (ast.Div, ast.Add)):
        left = left.left
    return isinstance(left, (ast.Name, ast.Attribute, ast.Subscript)) and not _pkg_rooted(left, rooted)


def _pkg_div_chain(node: ast.BinOp) -> tuple[ast.expr, list[ast.expr]]:
    parts: list[ast.expr] = []
    left: ast.expr = node
    while isinstance(left, ast.BinOp) and isinstance(left.op, ast.Div):
        parts.insert(0, left.right)
        left = left.left
    return left, parts


def _pkg_leading_names(parts: list[ast.expr], consumed: set[int]) -> list[str]:
    names: list[str] = []
    for part in parts:
        consumed.add(id(part))
        if isinstance(part, ast.Constant) and isinstance(part.value, str):
            names.append(part.value)
        else:
            break
    return names


def _pkg_div_reads(tree: ast.Module, src: str, repo: Checkout, rooted: set[str],
                   parents: dict[int, ast.AST]) -> tuple[set[str], set[int]]:
    found: set[str] = set()
    consumed: set[int] = set()
    for node in ast.walk(tree):
        if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
            continue
        parent = parents.get(id(node))
        if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div) and parent.left is node:
            continue
        left, parts = _pkg_div_chain(node)
        consumed.add(id(left))
        names = _pkg_leading_names(parts, consumed)
        if names and _pkg_rooted(left, rooted):
            found.update(spelled("/".join(names), src, repo, at_root=True))
        elif names and isinstance(left, ast.Constant) and isinstance(left.value, str):
            found.update(spelled("/".join(names), src, repo))
    return found, consumed


def _pkg_joined_reads(tree: ast.Module, src: str, repo: Checkout, rooted: set[str]) -> tuple[set[str], set[int]]:
    found: set[str] = set()
    consumed: set[int] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.JoinedStr):
            continue
        for before, part in itertools.pairwise(node.values):
            if isinstance(before, ast.FormattedValue) and _pkg_rooted(before.value, rooted) \
                    and isinstance(part, ast.Constant):
                found.update(spelled(str(part.value), src, repo, at_root=True))
                consumed.add(id(part))
    return found, consumed


def _py_package_reads(tree: ast.Module, src: str, repo: Checkout) -> set[str]:
    rooted = _pkg_rooted_names(tree)
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    docstrings = _pkg_docstrings(tree)
    found, consumed = _pkg_div_reads(tree, src, repo, rooted, parents)
    joined, joined_consumed = _pkg_joined_reads(tree, src, repo, rooted)
    found |= joined
    consumed |= joined_consumed
    found.update(path for path, _ in imported(tree, src, repo))
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) \
                and id(node) not in consumed and id(node) not in docstrings:
            if _pkg_fixture_call_arg(node, parents, rooted) or _pkg_binop_fixture(node, parents, rooted):
                continue
            found.update(spelled(node.value, src, repo))
    return found


_PKG_FIXTURE_NAMES = {"dir", "tmp", "sandbox", "fixture", "pack_dir", "packs_dir"}


def _pkg_anchor_kind(token: str) -> str | None:
    upper = token.upper()
    if token in _PKG_FIXTURE_NAMES or token.lower().startswith("tmp") or "sandbox" in token.lower() \
            or "HOME" in upper or upper.startswith("XDG"):
        return "fixture"
    if "REPO" in upper or upper in {"ROOT", "CHECKOUT", "DOTFILES", "HERE"} or token in {"here", "repo", "checkout"}:
        return "checkout"
    return None


def _pkg_fixture_before(line: str, at: int) -> bool:
    """Whether the anchor nearest before `at` on a non-Python line is a fixture or external root."""
    prefix = line[:at]
    last_kind: str | None = None
    last_at = -1
    for match in re.finditer(r"\$(?:\{)?([A-Za-z_][A-Za-z0-9_:]*)|\{([A-Za-z_][A-Za-z0-9_]*)\}", prefix):
        kind = _pkg_anchor_kind(match.group(1) or match.group(2))
        if kind and match.start() > last_at:
            last_kind, last_at = kind, match.start()
    for match in re.finditer(r"\b(tmp_path|tmpdir|sandbox|repo|checkout|here|REPO|ROOT)\b", prefix):
        kind = _pkg_anchor_kind(match.group(1))
        if kind and match.start() > last_at:
            last_kind, last_at = kind, match.start()
    return last_kind == "fixture"


def _text_package_reads(text: str, src: str, repo: Checkout) -> set[str]:
    found = reads(text, src, repo)
    kept: set[str] = set()
    syntax = marks(src, text)
    search = re.sub(syntax[1], "", text, flags=re.DOTALL) if syntax and syntax[1] else text
    rows = [re.split(rf"(?:^|\s){syntax[0]}", row, maxsplit=1)[0] if syntax and syntax[0] else row
            for row in search.splitlines()]
    for path in found:
        spellings = {path, path.replace("/", "\\"), "./" + path}
        seen = False
        for row in rows:
            for spelling in spellings:
                at = row.find(spelling)
                while at >= 0:
                    seen = True
                    if not _pkg_fixture_before(row, at):
                        kept.add(path)
                    at = row.find(spelling, at + 1)
                if path in kept:
                    break
            if path in kept:
                break
        if not seen:
            kept.add(path)
    return kept


def package_reads(text: str, src: str, repo: Checkout) -> set[str]:
    """The tracked paths `src` reads under the package anchor rule: a path anchored at a fixture,
    sandbox or pack directory is not a checkout read, however it spells a tracked path; a
    checkout-anchored path counts even when the code copies it into that sandbox. Python uses the
    rooted-name rule above; other languages keep a read unless its nearest preceding anchor on the
    line is a fixture or external root (`$dir/`, `$HOME/`, `tmp_path`)."""
    if src.endswith(".py"):
        try:
            return _py_package_reads(ast.parse(text), src, repo)
        except SyntaxError:
            return set()
    return _text_package_reads(text, src, repo) if marks(src, text) else set()


_PKG_LOAD_NAMES = {"run", "Popen", "call", "check_call", "check_output", "system", "popen",
                   "execv", "execve", "execvp", "execl", "execle", "spawnl", "spawnv", "spawnve",
                   "spec_from_file_location", "import_module"}


def _pkg_joined_fragment(expr: ast.JoinedStr, tops: set[str], rooted: set[str],
                         fixture: set[str], surface_divs: bool) -> str | None:
    # Mirror the first-segment guard on the anchor segment: an f-string over a fixture (or computed,
    # see _pkg_computed_names) root is authored sandbox data however a later segment varies, rooted
    # or not, and over an unrooted call anchor it is a computed path. An unknown name anchor in a dev
    # source surfaces only through a rooted later segment; a rooted anchor surfaces in any source.
    formatted = [value.value for value in expr.values if isinstance(value, ast.FormattedValue)]
    if expr.values and isinstance(expr.values[0], ast.FormattedValue):
        anchor = _pkg_unwrapped_call(expr.values[0].value)
        if _pkg_root_name(anchor) in fixture:
            return None
        if isinstance(anchor, ast.Call) and not _pkg_rooted(anchor, rooted):
            return None
    if not surface_divs and not any(_pkg_rooted(value, rooted) for value in formatted):
        return None
    pieces: list[str] = []
    variable = False
    token = ""
    for value in expr.values:
        if isinstance(value, ast.Constant) and isinstance(value.value, str):
            pieces.append(value.value)
            token = re.split(r"[\s'\";|&]+", value.value)[-1] if re.search(r"[\s'\";|&]", value.value) else token + value.value
        elif isinstance(value, ast.FormattedValue):
            if "/" in token:
                variable = True
            pieces.append("<var>")
            token = "<var>"
    fragment = "".join(pieces).strip("/")
    literal = [part for part in re.split(r"[/\\]", fragment) if part and part != "<var>"]
    return fragment if variable and literal and literal[0] in tops else None


def _pkg_binop_fragment(expr: ast.BinOp, rooted: set[str], tops: set[str],
                        surface_divs: bool = True) -> str | None:
    operands: list[ast.expr] = []
    left: ast.expr = expr
    while isinstance(left, ast.BinOp) and isinstance(left.op, (ast.Div, ast.Add)):
        operands.insert(0, left.right)
        left = left.left
    # An unknown bare/attribute/subscript/call anchor is another helper's job (the first-segment and
    # Div-fallback forms, shipped only); an unrooted call anchor is a computed path and never surfaces
    # here, while a rooted one (Path(REPO), a __file__ chain) is the rooted form and surfaces anywhere.
    if not _pkg_rooted(left, rooted) and (
            isinstance(left, (ast.Name, ast.Attribute, ast.Subscript, ast.Call)) or not surface_divs):
        return None
    pieces = []
    variable = False
    for operand in operands:
        if isinstance(operand, ast.Constant) and isinstance(operand.value, str):
            pieces.append(operand.value)
        else:
            variable = True
            pieces.append("<var>")
    literal = [part for part in pieces if part != "<var>"]
    return "/".join(pieces) if variable and any(part in tops for part in literal) else None


def _pkg_call_name(expr: ast.expr) -> str | None:
    if not isinstance(expr, ast.Call):
        return None
    return expr.func.id if isinstance(expr.func, ast.Name) \
        else expr.func.attr if isinstance(expr.func, ast.Attribute) else None


def _pkg_built_fragment(expr: ast.expr, rooted: set[str], assigned: dict[str, ast.expr],
                        tops: set[str], fixture: set[str] | None = None,
                        surface_divs: bool = True,
                        returns: dict[str, list[ast.expr]] | None = None,
                        seen_helpers: frozenset[str] = frozenset(),
                        seen_names: frozenset[str] = frozenset()) -> str | None:
    # Seen sets, not a depth cap: a delegation chain of any length resolves, and a cycle through
    # helpers or returned names terminates per path and spells no fragment.
    if isinstance(expr, ast.Name) and expr.id in assigned and expr.id not in seen_names:
        return _pkg_built_fragment(assigned[expr.id], rooted, assigned, tops,
                                   fixture, surface_divs, returns,
                                   seen_helpers, seen_names | {expr.id})
    if isinstance(expr, ast.JoinedStr):
        return _pkg_joined_fragment(expr, tops, rooted, fixture or set(), surface_divs)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        return _pkg_binop_fragment(expr, rooted, tops, surface_divs)
    # A call to a helper defined in this file spells what its returns spell, scope-blind like the
    # rooted/fixture fixpoints: the return parameters carry whatever the call sites passed them.
    helper = _pkg_call_name(expr)
    if helper and helper not in seen_helpers:
        for returned in returns.get(helper, []) if returns else []:
            fragment = _pkg_built_fragment(returned, rooted, assigned, tops,
                                           fixture, surface_divs, returns,
                                           seen_helpers | {helper}, seen_names)
            if fragment:
                return fragment
    return None


def _pkg_assigned(tree: ast.Module) -> dict[str, ast.expr]:
    assigned: dict[str, ast.expr] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assigned[target.id] = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            assigned[node.target.id] = node.value
    return assigned


def _pkg_call_targets(node: ast.Call) -> list[ast.expr]:
    targets: list[ast.expr] = []
    for arg in [*node.args, *(kw.value for kw in node.keywords)]:
        targets.extend(arg.elts if isinstance(arg, (ast.List, ast.Tuple)) else [arg])
    return targets


def _pkg_root_name(expr: ast.expr) -> str | None:
    """The name at the bottom of a built-path anchor: through attributes, subscripts, joins and
    calls (`root.parent`, `Path(somewhere)`, `get_root()`), or None for a literal anchor."""
    if isinstance(expr, ast.Name):
        return expr.id
    if isinstance(expr, (ast.Attribute, ast.Subscript)):
        return _pkg_root_name(expr.value)
    if isinstance(expr, ast.BinOp):
        return _pkg_root_name(expr.left)
    if isinstance(expr, ast.Call):
        if isinstance(expr.func, ast.Attribute):
            return _pkg_root_name(expr.func.value)
        if isinstance(expr.func, ast.Name) and expr.func.id == "Path" and expr.args:
            return _pkg_root_name(expr.args[0])
        return expr.func.id if isinstance(expr.func, ast.Name) else None
    return None


def _pkg_div_fallbacks(tree: ast.Module, rooted: set[str],
                       fixture: set[str], tops: set[str]) -> list[tuple[int, str]]:
    """Div paths the reader dropped silently, surfaced: a path built over an anchor this file never
    roots and never binds from a fixture root (bare name, attribute, subscript or +-joined anchor;
    never a call or a literal), whose leading literal segment is a top-level folder, is an
    unknown-root load, not authored fixture data. Rooted paths resolve as reads; fixture-rooted
    paths are the sandbox literals the anchor rule excludes."""
    parents = {id(child): node for node in ast.walk(tree) for child in ast.iter_child_nodes(node)}
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div)):
            continue
        parent = parents.get(id(node))
        if isinstance(parent, ast.BinOp) and isinstance(parent.op, ast.Div) and parent.left is node:
            continue
        left, parts = _pkg_div_chain(node)
        if _pkg_rooted(left, rooted) or isinstance(left, (ast.Constant, ast.Call)):
            continue
        if _pkg_root_name(left) in fixture:
            continue
        names = _pkg_leading_names(parts, set())
        if len(names) < 2 or names[0] not in tops:
            continue
        fragment = "/".join([*names, *(["<var>"] if len(parts) > len(names) else [])])
        if (node.lineno, fragment) not in found:
            found.append((node.lineno, fragment))
    return found


def _pkg_joined_first_fragment(expr: ast.JoinedStr, rooted: set[str], fixture: set[str],
                               tops: set[str]) -> str | None:
    """A variable-first f-string load (`f'{root}/lib/tool.py'`) over an unknown root: the first
    segment is a variable, the next literal is a top-level folder with a file under it."""
    if len(expr.values) < 2 or not isinstance(expr.values[0], ast.FormattedValue):
        return None
    first = expr.values[0].value
    if _pkg_rooted(first, rooted) or _pkg_root_name(first) in fixture or isinstance(first, ast.Call):
        return None
    following = expr.values[1]
    if not (isinstance(following, ast.Constant) and isinstance(following.value, str)):
        return None
    literal = following.value.lstrip("/")
    if "/" not in following.value[1:] or literal.split("/", 1)[0] not in tops:
        return None
    pieces = [value.value if isinstance(value, ast.Constant) and isinstance(value.value, str) else "<var>"
              for value in expr.values]
    return "".join(pieces).strip("/") or None


def _pkg_binop_first_fragment(expr: ast.BinOp, rooted: set[str], fixture: set[str],
                              tops: set[str]) -> str | None:
    """A Div load whose variable segment follows a top-level literal (`root/'lib'/v/'tool.py'`)
    over an unknown bare-name, attribute or subscript anchor. A call anchor is a computed path,
    never this finding."""
    operands: list[ast.expr] = []
    left: ast.expr = expr
    while isinstance(left, ast.BinOp) and isinstance(left.op, (ast.Div, ast.Add)):
        operands.insert(0, left.right)
        left = left.left
    if not isinstance(left, (ast.Name, ast.Attribute, ast.Subscript)):
        return None
    if _pkg_rooted(left, rooted) or _pkg_root_name(left) in fixture:
        return None
    if not operands or not (isinstance(operands[0], ast.Constant) and isinstance(operands[0].value, str)):
        return None
    if operands[0].value.split("/", 1)[0] not in tops:
        return None
    if all(isinstance(operand, ast.Constant) for operand in operands):
        return None
    pieces = [operand.value if isinstance(operand, ast.Constant) and isinstance(operand.value, str) else "<var>"
              for operand in operands]
    return "/".join(pieces)


def _pkg_first_segment_fragment(expr: ast.expr, rooted: set[str], fixture: set[str],
                                tops: set[str],
                                returns: dict[str, list[ast.expr]] | None = None,
                                assigned: dict[str, ast.expr] | None = None,
                                seen_helpers: frozenset[str] = frozenset(),
                                seen_names: frozenset[str] = frozenset()) -> str | None:
    # A returned bare name resolves through the same assigned map the built path uses (a helper
    # assigning locally then returning the name spells the assigned form); seen sets replace the
    # depth cap, so chains of any length resolve and cycles terminate per path.
    if isinstance(expr, ast.Name) and assigned and expr.id in assigned and expr.id not in seen_names:
        return _pkg_first_segment_fragment(assigned[expr.id], rooted, fixture, tops, returns,
                                           assigned, seen_helpers, seen_names | {expr.id})
    if isinstance(expr, ast.JoinedStr):
        return _pkg_joined_first_fragment(expr, rooted, fixture, tops)
    if isinstance(expr, ast.BinOp) and isinstance(expr.op, (ast.Div, ast.Add)):
        return _pkg_binop_first_fragment(expr, rooted, fixture, tops)
    helper = _pkg_call_name(expr)
    if helper and helper not in seen_helpers:
        for returned in returns.get(helper, []) if returns else []:
            fragment = _pkg_first_segment_fragment(returned, rooted, fixture, tops, returns,
                                                   assigned, seen_helpers | {helper}, seen_names)
            if fragment:
                return fragment
    return None


def _py_unresolved(tree: ast.Module, tops: set[str], surface_divs: bool = True) -> list[tuple[int, str]]:
    rooted = _pkg_rooted_names(tree)
    assigned = _pkg_assigned(tree)
    # Unknown-root paths surface only in shipped sources (`surface_divs`, computed by the caller):
    # in a dev source such a path is the authored layout of the sandbox being built, which the
    # anchor rule excludes, and its root arrives through a fixture the file may not define.
    # Computed names (bound from an unrooted call) suppress exactly where fixture names do: the
    # call-anchor exclusion spelled through a variable is the same computed path.
    fixture = _pkg_fixture_names(tree) | _pkg_computed_names(tree, rooted)
    returns: dict[str, list[ast.expr]] = {}
    for func_name, returned in _pkg_function_returns(tree):
        returns.setdefault(func_name, []).append(returned)
    found: list[tuple[int, str]] = (_pkg_div_fallbacks(tree, rooted, fixture, tops)
                                    if surface_divs else [])
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else func.id if isinstance(func, ast.Name) else ""
        if name not in _PKG_LOAD_NAMES:
            continue
        for target in _pkg_call_targets(node):
            fragment = _pkg_built_fragment(target, rooted, assigned, tops, fixture, surface_divs,
                                           returns)
            if not fragment and surface_divs:
                # Follow an assigned program name to the end of its chain: a program bound twice
                # (`p = ...; q = p; run([q])`) is the same spelling as the assigned-once form.
                candidate: ast.expr = target
                seen: set[str] = set()
                while isinstance(candidate, ast.Name) and candidate.id in assigned \
                        and candidate.id not in seen:
                    seen.add(candidate.id)
                    candidate = assigned[candidate.id]
                fragment = _pkg_first_segment_fragment(candidate, rooted, fixture, tops, returns,
                                                      assigned)
            if fragment and (node.lineno, fragment) not in found:
                found.append((node.lineno, fragment))
    return found


_PKG_LOAD_LINE = re.compile(r"\b(source|bash|sh|python3?|pwsh|exec|require|dofile|loadfile)\b|^\s*\.\s|&\s+['\"]?\$|\bimport\s*\(")
_PKG_BUILT_TOKEN = re.compile(r'"([^"]*)"|\'([^\']*)\'|`([^`]*)`')


def _text_unresolved(text: str, src: str, tops: set[str]) -> list[tuple[int, str]]:
    if not marks(src, text):
        return []
    found: list[tuple[int, str]] = []
    for number, row in enumerate(text.splitlines(), 1):
        if not _PKG_LOAD_LINE.search(row):
            continue
        for match in _PKG_BUILT_TOKEN.finditer(row):
            token = match.group(1) or match.group(2) or match.group(3) or ""
            varying = re.search(r"/\$\{?([A-Za-z_][A-Za-z0-9_]*)\}?((?:\.[A-Za-z0-9]+)?)(?=/|$)", token)
            templated = re.search(r"/\$\{([A-Za-z_][A-Za-z0-9_]*)\}", token)
            if not varying and not templated:
                continue
            segments = [part for part in re.split(r"[/\\]", token) if part]
            start = 1 if segments and segments[0].startswith("$") else 0
            varying_at = next((i for i in range(start, len(segments)) if "$" in segments[i]), None)
            literal = segments[start:]
            if varying_at is None or not literal or literal[0] not in tops:
                continue
            fragment = re.sub(r"\$\{?[A-Za-z_][A-Za-z0-9_]*\}?", "<var>", token)
            if (number, fragment) not in found:
                found.append((number, fragment))
    return found


def unresolved_loads(text: str, src: str, repo: Checkout) -> list[tuple[int, str]]:
    """Loads the reader could not resolve to a tracked file, in the forms it can prove (the packet
    header enumerates them; keep the two in step):
    subprocess/importlib targets built over a rooted name with a variable segment (any source,
    a rooted Path call included); in shipped (non-dev) sources, such targets whose first segment
    is a variable over an unknown root followed by a top-level folder, f-string targets whose
    first literal segment is a top-level folder and a later segment varies, and Div paths over a
    bare-name, attribute, subscript or +-joined anchor this file neither roots nor fixture-binds
    with at least two leading literal segments starting at a top-level folder; and shell-like
    load lines whose quoted path varies after a literal segment; an assigned program name is
    followed through its assignments and through a same-file helper's return. Below those
    thresholds a spelling is dropped on purpose: an unrooted call anchor (or a name bound from
    one), one literal segment, a fixture-anchored path, and unknown roots in dev sources (test
    files and the named test doubles). A fully spelled built path is a read, not a finding; a
    fixture-anchored Python path is neither."""
    tops = {folder(path) for path in repo.dirs} | {folder(path) for path in repo.files}
    if src.endswith(".py"):
        try:
            return _py_unresolved(ast.parse(text), tops, surface_divs=not _pkg_is_dev_source(src))
        except SyntaxError:
            return []
    return _text_unresolved(text, src, tops)


def graph(crossings: Iterable[tuple[str, str]]) -> tuple[dict[str, set[str]], dict[tuple[str, str], int]]:
    """Each folder's direct links, and how many reads stand behind each link."""
    links: dict[str, set[str]] = collections.defaultdict(set)
    weight: collections.Counter[tuple[str, str]] = collections.Counter()
    for src, path in crossings:
        links[folder(src)].add(folder(path))
        weight[(folder(src), folder(path))] += 1
    return dict(links), dict(weight)


def reach(node: str, links: Graph) -> set[str]:
    """Every folder `node` reads, directly or through another."""
    seen: set[str] = set()
    stack = [node]
    while stack:
        for nxt in links.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def ccd(links: Graph, nodes: list[str]) -> int:
    return sum(len(reach(node, links) | {node}) for node in nodes)


def tree_ccd(count: int) -> float:
    """The CCD of a balanced binary tree of `count` nodes."""
    return (count + 1) * math.log2(count + 1) - count


def cycles(links: Graph, nodes: list[str]) -> list[list[str]]:
    """Each set of folders that all reach one another, sorted."""
    reached = {node: reach(node, links) for node in nodes}
    rings = {tuple(sorted(m for m in reached[n] if n in reached[m])) for n in nodes if n in reached[n]}
    return [list(ring) for ring in sorted(rings)]


def cuts(links: Graph, nodes: list[str]) -> dict[tuple[str, str], int]:
    """For each link, how far CCD falls when that link alone is removed."""
    total = ccd(links, nodes)
    return {(a, b): total - ccd({**links, a: links[a] - {b}}, nodes) for a in links for b in links[a]}


def way_out(ring: list[str], weight: Mapping[tuple[str, str], int]) -> tuple[list[str], list[tuple[str, str]]]:
    """The cheapest way out of a cycle: an order of its folders, top first, and the links that point up it,
    picked so that the fewest reads stand behind those links. Exact, over every subset of the cycle, so
    it is quick up to about 18 folders."""
    size = len(ring)
    into = [[weight.get((ring[low], ring[high]), 0) for low in range(size)] for high in range(size)]
    # Per set of folders already placed at the bottom: the fewest reads pointing up, and the last one placed.
    best = [(0, -1)] + [(sys.maxsize, -1)] * ((1 << size) - 1)
    for placed in range(1 << size):
        below = [low for low in range(size) if placed >> low & 1]
        for high in range(size):
            if not placed >> high & 1:
                cost = best[placed][0] + sum(into[high][low] for low in below)
                if cost < best[placed | 1 << high][0]:
                    best[placed | 1 << high] = (cost, high)
    order, placed = [], (1 << size) - 1
    while placed:
        order.append(ring[best[placed][1]])
        placed ^= 1 << best[placed][1]
    rank = {name: at for at, name in enumerate(order)}
    return order, sorted((a, b) for a, b in weight if a in rank and b in rank and rank[a] > rank[b])


def route(start: str, goal: str, links: Graph) -> list[str] | None:
    """The shortest chain of links from `start` to `goal`, both ends included; None when there is none."""
    chains = collections.deque([[start]])
    seen = {start}
    while chains:
        chain = chains.popleft()
        for nxt in sorted(links.get(chain[-1], ())):
            if nxt == goal:
                return [*chain, nxt]
            if nxt not in seen:
                seen.add(nxt)
                chains.append([*chain, nxt])
    return None


CONTRACTS = "contracts"

# Test doubles that live in shipped directories, named as the todo contract test enumerates
# them: imported only by the tests beside them, so in package mode they are dev sources
# wherever they sit. `is_test` itself is unchanged, so the folder mode does not move.
_PKG_TEST_DOUBLES = {"fake_beads", "hand_built"}


def _pkg_is_dev_source(path: str) -> bool:
    return is_test(path) or Path(path).stem in _PKG_TEST_DOUBLES


def manifest_dirs(repo: Checkout, texts: Mapping[str, str | None] | None = None) -> dict[str, dict[str, Any]]:
    """Package manifests by their directory: a `component.json` holding a `components` list. The
    directory is the package name at any depth, so `platform/linux` is a package and `platform`
    is not. Top-level `deps` and `dev_deps` lists of package names are the declarations the
    package graph is checked against; anything else in the file is the dispatcher's business."""
    texts = texts or {}
    found: dict[str, dict[str, Any]] = {}
    for path in sorted(repo.files):
        if Path(path).name != "component.json":
            continue
        directory = posixpath.dirname(path)
        if not directory:
            continue
        text = texts[path] if path in texts else on_disk(path, repo)
        if text is None:
            continue
        try:
            data = json.loads(text)
        except ValueError:
            continue
        if not isinstance(data, dict) or not isinstance(data.get("components"), list):
            continue
        declared: dict[str, set[str]] = {}
        for key in ("deps", "dev_deps"):
            values = data.get(key)
            declared[key] = {value for value in values if isinstance(value, str)} if isinstance(values, list) else set()
        found[directory] = {"manifest": path, "deps": declared["deps"], "dev_deps": declared["dev_deps"]}
    return found


def _pkg_resolve(path: str, manifests: Mapping[str, Any], repo: Checkout) -> tuple[str | None, bool]:
    """(package, manifested) for a tracked file or directory path: the longest manifest-bearing
    ancestor, the contracts dev package for the retained top-level `tests/`, or None for the
    orchestrator (root files and `.cursor/`). Unmanifested paths fall back to their top-level
    folder, so shipped code with no manifest is counted and named, never hidden."""
    clean = path.rstrip("/")
    if not clean or clean == ".cursor" or clean.startswith(".cursor/"):
        return None, True
    if clean == "tests" or clean.startswith("tests/"):
        return CONTRACTS, "tests" in manifests
    if clean in repo.files and "/" not in clean:
        return None, True
    parts = clean.split("/")
    for depth in range(len(parts), 0, -1):
        candidate = "/".join(parts[:depth])
        if candidate in manifests:
            return candidate, True
    if len(parts) == 1:
        return (clean, False) if clean in repo.dirs else (None, True)
    return parts[0], False


def _pkg_measure(nodes: list[str], edges: Iterable[tuple[str, str]]) -> dict[str, Any]:
    links: dict[str, set[str]] = {node: set() for node in nodes}
    for a, b in edges:
        links.setdefault(a, set()).add(b)
        links.setdefault(b, set())
    total = ccd(links, nodes) if nodes else 0
    tree = tree_ccd(len(nodes)) if nodes else 1.0
    return {"nodes": list(nodes), "edges": sorted([list(edge) for edge in edges]),
            "links": {node: sorted(links.get(node, ())) for node in nodes},
            "ccd": total, "tree": tree, "nccd": total / tree if nodes else 0.0,
            "cycles": cycles(links, nodes) if nodes else []}


def _pkg_node_index(repo: Checkout, manifests: Mapping[str, Any]) -> dict[str, Any]:
    packages: dict[str, dict[str, Any]] = {}
    prod_nodes: set[str] = set()
    unmanifested: set[str] = set()
    has_contracts = False
    for path in sorted(repo.files):
        package, manifested = _pkg_resolve(path, manifests, repo)
        if package is None:
            continue
        if package == CONTRACTS:
            has_contracts = True
            info = manifests.get("tests", {})
            packages[CONTRACTS] = {"manifest": info.get("manifest"), "deps": [],
                                   "dev_deps": sorted(info.get("dev_deps", set()))}
            if not manifested:
                unmanifested.add(CONTRACTS)
            continue
        prod_nodes.add(package)
        if not manifested:
            unmanifested.add(package)
        packages[package] = ({"manifest": manifests[package]["manifest"],
                               "deps": sorted(manifests[package]["deps"]),
                               "dev_deps": sorted(manifests[package]["dev_deps"])}
                              if package in manifests else
                              packages.get(package, {"manifest": None, "deps": [], "dev_deps": []}))
    return {"packages": packages, "prod_nodes": prod_nodes, "unmanifested": unmanifested,
            "has_contracts": has_contracts}


def _pkg_add_edge(source: str, dest: str, src: str, dev_src: bool,
                  buckets: tuple[set[tuple[str, str]], set[tuple[str, str]],
                                 dict[tuple[str, str], set[str]], dict[tuple[str, str], set[str]]]) -> None:
    prod_edges, dev_edges, sole_prod, sole_dev = buckets
    if dev_src:
        dev_edges.add((source, dest))
        sole_dev[(source, dest)].add(src)
    elif dest != CONTRACTS:
        prod_edges.add((source, dest))
        sole_prod[(source, dest)].add(src)


def _pkg_collect(repo: Checkout, texts: Mapping[str, str | None], manifests: Mapping[str, Any]) -> dict[str, Any]:
    prod_edges: set[tuple[str, str]] = set()
    dev_edges: set[tuple[str, str]] = set()
    sole_prod: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    sole_dev: dict[tuple[str, str], set[str]] = collections.defaultdict(set)
    unresolved: list[list[Any]] = []
    all_reads: dict[str, set[str]] = {}
    for src in sorted(repo.files):
        if not readable(src) or Path(src).name == "component.json":
            continue
        text = texts[src] if src in texts else on_disk(src, repo)
        if text is None:
            continue
        source, _ = _pkg_resolve(src, manifests, repo)
        if source is None:
            continue
        unresolved.extend([src, line, fragment] for line, fragment in unresolved_loads(text, src, repo))
        found = package_reads(text, src, repo)
        all_reads[src] = found
        for target in sorted(found):
            dest, _ = _pkg_resolve(target, manifests, repo)
            if dest is not None and dest != source:
                _pkg_add_edge(source, dest, src, _pkg_is_dev_source(src), (prod_edges, dev_edges, sole_prod, sole_dev))
    return {"prod_edges": prod_edges, "dev_edges": dev_edges, "sole_prod": sole_prod,
            "sole_dev": sole_dev, "unresolved": unresolved, "all_reads": all_reads}


def _pkg_internal_files(repo: Checkout, manifests: Mapping[str, Any],
                        all_reads: Mapping[str, set[str]], package: str) -> dict[str, set[str]]:
    files: dict[str, set[str]] = {}
    for src in sorted(all_reads):
        if _pkg_is_dev_source(src) or _pkg_resolve(src, manifests, repo)[0] != package:
            continue
        files[src] = {target for target in all_reads[src] if target != src and target in repo.files
                      and readable(target) and not _pkg_is_dev_source(target)
                      and Path(target).name != "component.json"
                      and _pkg_resolve(target, manifests, repo)[0] == package}
    for target in {name for names in files.values() for name in names}:
        files.setdefault(target, set())
    return files


def _pkg_internal_graphs(repo: Checkout, manifests: Mapping[str, Any], all_reads: Mapping[str, set[str]],
                         prod_nodes: Iterable[str]) -> dict[str, Any]:
    internal: dict[str, Any] = {}
    for package in sorted(prod_nodes):
        files = _pkg_internal_files(repo, manifests, all_reads, package)
        if not files:
            continue
        total = ccd(files, sorted(files))
        tree = tree_ccd(len(files))
        internal[package] = {"files": len(files), "ccd": total, "nccd": total / tree,
                             "cycles": cycles(files, sorted(files))}
    return internal


def _pkg_findings(packages: Mapping[str, Any], prod_edges: set[tuple[str, str]],
                  dev_edges: set[tuple[str, str]]) -> tuple[list[list[str]], list[list[str]], list[list[str]]]:
    undeclared = [[a, b] for a, b in sorted(prod_edges) if b not in packages.get(a, {}).get("deps", [])]
    undeclared_dev = [[a, b] for a, b in sorted(dev_edges) if b not in packages.get(a, {}).get("dev_deps", [])]
    stale: list[list[str]] = []
    for package in sorted(packages):
        for dest in packages[package]["deps"]:
            if (package, dest) not in prod_edges:
                stale.append([package, dest, "prod"])
        for dest in packages[package]["dev_deps"]:
            if (package, dest) not in dev_edges:
                stale.append([package, dest, "dev"])
    return undeclared, undeclared_dev, sorted(stale)


def package_report(repo: Checkout, texts: Mapping[str, str | None] | None = None) -> dict[str, Any]:
    """The package-mode measures of a checkout: production and dev package graphs, per-package
    shipped-file internal graphs, and the declaration findings. `texts` stands in for the files
    on disk, as in `crossings`; a manifest file is a declaration here, never a runtime read."""
    texts = texts or {}
    manifests = manifest_dirs(repo, texts)
    nodes = _pkg_node_index(repo, manifests)
    collected = _pkg_collect(repo, texts, manifests)
    prod_nodes = sorted(nodes["prod_nodes"])
    dev_nodes = sorted(nodes["prod_nodes"] | ({CONTRACTS} if nodes["has_contracts"] else set()))
    prod = _pkg_measure(prod_nodes, collected["prod_edges"])
    dev = _pkg_measure(dev_nodes, collected["dev_edges"])
    prod["sole"] = {f"{a} -> {b}": sorted(collected["sole_prod"][(a, b)]) for a, b in sorted(collected["prod_edges"])}
    dev["sole"] = {f"{a} -> {b}": sorted(collected["sole_dev"][(a, b)]) for a, b in sorted(collected["dev_edges"])}
    undeclared, undeclared_dev, stale = _pkg_findings(nodes["packages"], collected["prod_edges"], collected["dev_edges"])
    return {"prod": prod, "dev": dev,
            "internal": _pkg_internal_graphs(repo, manifests, collected["all_reads"], prod_nodes),
            "undeclared": undeclared, "undeclared_dev": undeclared_dev, "stale": stale,
            "unmanifested": sorted(nodes["unmanifested"]),
            "unresolved": sorted(collected["unresolved"]), "packages": nodes["packages"]}


def looped(before: Checkout, after: Checkout, old: Mapping[str, str | None], new: Mapping[str, str | None],
           before_inside: Mapping[str, Iterable[str]] | None = None) -> list[Finding]:
    """The loops a change adds between the files of one top-level folder: a file now reads one that already
    reaches it. A loop is not new when it has no more files than one that held every file of it that was
    there before: a link added inside it, or a file renamed on it."""
    added = {src: inside(text, src, after) - inside(old.get(src) or "", src, before)
             for src, text in new.items() if text is not None and readable(src)}
    found: list[Finding] = []
    for top in sorted({folder(src) for src, paths in added.items() if paths}):
        was = within(before, top, old) if before_inside is None else _inside_folder(before_inside, top)
        now = within(after, top, new)
        rings = [set(ring) for ring in cycles(was, sorted(was))]
        for ring in cycles(now, sorted(now)):
            kept = set(ring) & set(was)
            if kept and any(kept <= held and len(ring) <= len(held) for held in rings):
                continue
            for src in sorted(set(ring) & set(added)):
                text = new[src] or ""
                for path in sorted(added[src] & set(ring)):
                    line, back = line_of(text, path, src, after), route(path, src, now) or []
                    if not any(ALLOWED.search(row) for row in text.splitlines()[max(line - 2, 0):line]):
                        found.append((src, line, "loop", f"this file now reads {path}, which already reaches it ({' -> '.join(back)}); "
                                      "move what both need below them, or say why on this line: link-ok: <reason>"))
    return found


def judged(before: Checkout, after: Checkout, old: Mapping[str, str | None],
           new: Mapping[str, str | None], base_crossings: list[tuple[str, str]] | None = None,
           before_inside: Mapping[str, Iterable[str]] | None = None) -> list[Finding]:
    """What a change adds to the folder graph, and the loops it adds between the files of one folder, as the
    module docstring names them. `old` and `new` hold the text of each changed file before and after, None
    for no file; `before` and `after` are the files of the two states, since a path is a read only where it
    is tracked."""
    sources = {src: text for src, text in new.items() if text is not None and readable(src)}
    found = looped(before, after, old, new, before_inside)
    added = {src: outside(text, src, after) - outside(old.get(src) or "", src, before) for src, text in sources.items()}
    if not any(added.values()):
        return sorted(found)
    baseline = crossings(before, old) if base_crossings is None else base_crossings
    links, _ = graph(baseline)
    known = {path for _, path in baseline}
    now = {a: set(b) for a, b in links.items()}
    for src, paths in added.items():
        now.setdefault(folder(src), set()).update(folder(path) for path in paths)
    wider: dict[str, tuple[str, int]] = {}  # per folder with a new link, where its first one is
    for src in sorted(added):
        text, rows = sources[src], sources[src].splitlines()
        for path in sorted(added[src], key=lambda path: (line_of(text, path, src, after), path)):
            line, a, b = line_of(text, path, src, after), folder(src), folder(path)
            if any(ALLOWED.search(row) for row in rows[max(line - 2, 0):line]):
                continue
            if b in links.get(a, ()):
                if path not in known:
                    found.append((src, line, "interface", f"first read of {path} from outside {b}, which joins {b}'s interface"))
                continue
            wider.setdefault(a, (src, line))
            back = route(b, a, now)
            if back and route(a, b, links) and route(b, a, links):
                found.append((src, line, "tangle", f"{a} now reads {b} inside the loop they are both on ({' -> '.join(back)}); "
                              "one more link to move before it opens"))
            elif back:
                found.append((src, line, "loop", f"{a} now reads {b}, and {b} already reaches {a} ({' -> '.join(back)}); "
                              "move what both need below them, or say why on this line: link-ok: <reason>"))
    for a, (src, line) in wider.items():
        if len(now[a]) > 3:
            fresh = ", ".join(sorted(now[a] - links.get(a, set())))
            found.append((src, line, "fan-out", f"{a} now reads {len(now[a])} folders with {fresh}; a tree has 2 or 3"))
    return sorted(found)


def budget_from_text(text: str) -> tuple[float | None, dict[str, float]]:
    """The NCCD ceilings in a budget file's text: the repo-wide max_nccd and [nccd_folders] caps
    for the folders over the 1.0 standard. No keys, no ceilings. Parsed by line, not tomllib:
    this hook runs on every host python3 the repo supports."""
    ceiling: float | None = None
    folders: dict[str, float] = {}
    in_folders = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("["):
            in_folders = stripped == "[nccd_folders]"
            continue
        name, sep, value = stripped.partition("=")
        if not sep:
            continue
        try:
            number = float(value.strip())
        except ValueError:
            continue
        if in_folders:
            folders[name.strip()] = number
        elif name.strip() == "max_nccd":
            ceiling = number
    return ceiling, folders


def _ceiling_problems(name: str, then: float | None, today: float | None, cap: float, where: str) -> list[str]:
    """One ceiling's problems: over its measure now, above the base measure, or above today's
    measure (a ceiling left over a fallen measure blocks every later push until it is dropped)."""
    found: list[str] = []
    if today is not None and round(today, 2) > cap:
        found.append(f"NCCD {name}: {today:.2f} > ceiling {cap:g}{where}: "
                     "cut a link (the printed way out names the cheapest), the standard is 1.0")
    if then is not None and cap > round(then, 2):
        found.append(f"NCCD ceiling {cap:g} for {name} > {then:.2f} on the base: "
                     "a ceiling may only fall as the measure falls")
    if today is not None and cap > round(today, 2):
        found.append(f"NCCD ceiling {cap:g} for {name} > {today:.2f} now: "
                     "a ceiling must equal today's measure; drop it in the same change that drops the measure")
    return found


def budget_problems(
    was: float | None,
    now: float | None,
    ceiling: float | None,
    was_folders: Mapping[str, float],
    now_folders: Mapping[str, float],
    caps: Mapping[str, float],
    budget: Path | str | None = None,
) -> list[str]:
    """Why an NCCD measure breaks its ceiling, at the 2dp the ceilings are written in: over the
    ceiling now, a ceiling raised above the base measure (a ceiling may only fall, as the
    budget file's commented-out ceiling beside these has always had to), or a ceiling left
    above today's measure. At 2dp a ceiling must equal today's measure to pass."""
    found: list[str] = []
    where = f" in {budget}" if budget is not None else " in the budget file"
    if ceiling is not None:
        found += _ceiling_problems("repo", was, now, ceiling, where)
    for name, cap in sorted(caps.items()):
        found += _ceiling_problems(name, was_folders.get(name), now_folders.get(name), cap, where)
    return found


def _pkg_budget_key(name: str, where: str) -> str:
    if len(name) >= 2 and name[0] == '"' and name[-1] == '"':
        try:
            unquoted = json.loads(name)
        except ValueError:
            raise ValueError(f"{where}: not a valid quoted key: {name!r}") from None
        if not isinstance(unquoted, str):
            raise ValueError(f"{where}: not a valid quoted key: {name!r}")
        return unquoted
    if len(name) >= 2 and name[0] == "'" and name[-1] == "'":
        return name[1:-1]
    if '"' in name or "'" in name:
        raise ValueError(f"{where}: not a valid key: {name!r}")
    return name


def _pkg_budget_number(raw: str, where: str) -> float:
    try:
        number = float(raw)
    except ValueError:
        raise ValueError(f"{where}: {raw!r} is not a number") from None
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{where}: a ceiling is a finite number at least 0, not {raw!r}")
    return number


def budget_packages_from_text(text: str) -> tuple[float | None, dict[str, float]]:
    """The `[nccd_packages]` ceilings in a budget file's text: `prod` is the package-mode
    production NCCD ceiling, any other key a package's shipped-file internal ceiling. A
    trailing comment is stripped and a quoted key unquoted, as tomllib reads them; a value
    that is not a finite number at least 0 is an error naming its line, never a dropped
    ceiling. `budget_from_text` keeps owning the folder-mode ceilings."""
    prod: float | None = None
    caps: dict[str, float] = {}
    in_packages = False
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith("["):
            in_packages = stripped[1:].split("]", 1)[0].strip() == "nccd_packages"
            continue
        if not in_packages or not stripped or stripped.startswith("#"):
            continue
        name, sep, value = stripped.partition("=")
        where = f"budget line {number}"
        if not sep or not name.strip():
            raise ValueError(f"{where}: expected `name = value` inside [nccd_packages]: {stripped!r}")
        key = _pkg_budget_key(name.strip(), where)
        ceiling = _pkg_budget_number(value.split("#", 1)[0].strip(), where)
        if key == "prod":
            prod = ceiling
        else:
            caps[key] = ceiling
    return prod, caps


# Git-dir steering a hook exports for the caller's repo: leaked in, it overrides -C discovery.
# The same set impact.cleaned_env drops; spelled here because this tool must run copied alone
# (the work template installs it singly), so it imports no sibling.
_GIT_STEERING = frozenset({
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_DIR", "GIT_INDEX_FILE",
    "GIT_NAMESPACE", "GIT_OBJECT_DIRECTORY", "GIT_WORK_TREE",
})


def _env() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name not in _GIT_STEERING}


def git(root: Path, *args: str) -> str | None:
    """A git command's output in `root`; None when it fails, as `show HEAD:path` does for a new file."""
    try:
        done = subprocess.run(["git", "-C", str(root), *args], capture_output=True, encoding="utf-8", errors="replace",
                              timeout=GIT_TIMEOUT, check=False, env=_env())
    except subprocess.TimeoutExpired:
        return None
    return done.stdout if done.returncode == 0 else None


def changes(root: Path, *args: str) -> list[str]:
    """The NUL-separated fields of a git listing a gate judges by. A listing that fails ends the run: read
    as no change, it would pass a commit or a push nothing was checked in."""
    out = git(root, *args)
    if out is None:
        raise SystemExit(f"coupling: git {' '.join(args)} failed or timed out in {root}")
    return out.split("\0")


def blobs(root: Path, names: list[str], timeout: float = GIT_TIMEOUT) -> dict[str, str | None]:
    """The text of each object git names (`HEAD:path`, `:path`), None for one there is not, in one git call
    for all of them: a commit of 200 files paid 400 process starts. A call that fails ends the run."""
    try:
        done = subprocess.run(["git", "-C", str(root), "cat-file", "--batch"], input="".join(f"{name}\n" for name in names).encode(),
                              capture_output=True, timeout=timeout, check=False, env=_env())
    except subprocess.TimeoutExpired:
        raise SystemExit(f"coupling: git cat-file --batch timed out in {root}") from None
    if done.returncode != 0:
        raise SystemExit(f"coupling: git cat-file --batch failed in {root}")
    found: dict[str, str | None] = {}
    rest = done.stdout
    for name in names:
        head, _, rest = rest.partition(b"\n")
        if head.endswith(b" missing"):
            found[name] = None
            continue
        size = int(head.rsplit(b" ", 1)[1])
        found[name], rest = rest[:size].decode("utf-8", "replace"), rest[size + 1:]
    return found


def link_modes(root: Path, *args: str) -> set[str]:
    """The paths git lists in `args` with a link's mode: a link's blob is its target, not text to read."""
    out = git(root, *args)
    if out is None:
        raise SystemExit(f"coupling: git {' '.join(args)} failed or timed out in {root}")
    return {entry.split("\t", 1)[1] for entry in out.split("\0") if entry.split(" ", 1)[0] == "120000"}


def tree_texts(root: Path, repo: Checkout, ref: str) -> dict[str, str | None]:
    """The text of each readable file of `repo`, the tree of commit `ref`, in one git call; None for a link.

    Measuring the graph before a change read every file of it once, which cost 10.8 s of a 13.6 s run over
    WSL's /mnt/c: the filesystem, not the parsing, was the cost.
    """
    links = link_modes(root, "ls-tree", "-r", "-z", ref)
    names = [path for path in repo.files if readable(path) and path not in links]
    found = blobs(root, [f"{ref}:{path}" for path in names])
    return {path: found[f"{ref}:{path}"] for path in names}


def index_texts(root: Path, repo: Checkout) -> dict[str, str | None]:
    """The text of each readable file of `repo`, the index's, in one git call; None for a link, as on disk."""
    links = link_modes(root, "ls-files", "-s", "-z")
    names = [path for path in repo.files if readable(path) and path not in links]
    return blobs(root, [f":{path}" for path in names])


def changed(root: Path, fields: Iterable[tuple[str, str]], then: str, now: str | Checkout) -> tuple[dict[str, str | None], dict[str, str | None]]:
    """The text of each changed file a gate reads, before and after: (status, path) pairs, the files then at
    `then:path`, and the files now at `now:path`, or on disk for a checkout. A Python file that does not
    parse ends the run: read as a file with no reads, it would hide the link it adds."""
    pairs = [(status, path) for status, path in fields if readable(path)]
    texts = blobs(root, [f"{then}:{path}" for status, path in pairs if status != "A"]
                  + [f"{now}:{path}" for status, path in pairs if status != "D" and isinstance(now, str)])
    old = {path: None if status == "A" else texts[f"{then}:{path}"] for status, path in pairs}
    new = {path: None if status == "D" else texts[f"{now}:{path}"] if isinstance(now, str) else on_disk(path, now)
           for status, path in pairs}
    for path, text in new.items():
        if path.endswith(".py") and text is not None:
            try:
                ast.parse(text)
            except SyntaxError as exc:
                raise SystemExit(f"coupling: {path}:{exc.lineno}: does not parse, so what it reads cannot be judged") from None
    return old, new


def listed(root: Path, paths: Iterable[str]) -> Checkout:
    """A checkout at `root` that tracks `paths`."""
    tracked = sorted(set(paths))
    python = [Path(p) for p in tracked if p.endswith(".py")]
    stems = collections.Counter(p.stem for p in python)
    holds = {p.parent for p in python}
    homes = collections.Counter(d.name for d in holds)
    alone = {d for d in holds if d.name and homes[d.name] == 1}  # the one directory of its name that holds Python
    packaged = {f"{p.parent.name}.{p.stem}".removesuffix(".__init__"): p.as_posix() for p in python if p.parent in alone}
    # A package in such a directory is named as a module there is; where both exist the module keeps the name,
    # as it does in module_file.
    nested = {f"{p.parent.parent.name}.{p.parent.name}": p.as_posix() for p in python
              if p.stem == "__init__" and p.parent.parent in alone}
    return Checkout(root, frozenset(tracked), frozenset(d.as_posix() for p in tracked for d in Path(p).parents) - {"."},
                    nested | packaged | {p.stem: p.as_posix() for p in python if stems[p.stem] == 1})


def checkout(root: Path, ref: str | None = None, extra: Iterable[str] = ()) -> Checkout:
    """The files of the index, or of `ref` (none when there is no such commit), and `extra` paths with them."""
    names = git(root, "ls-files") if ref is None else git(root, "ls-tree", "-r", "--name-only", ref)
    return listed(root, {*(names or "").splitlines(), *extra})


def on_disk(path: str, repo: Checkout) -> str | None:
    file = repo.root / path
    return file.read_text(errors="replace") if file.is_file() and not file.is_symlink() else None


def within(repo: Checkout, top: str, texts: Mapping[str, str | None] | None = None) -> dict[str, set[str]]:
    """Each source file of top-level folder `top`, with the files of that folder it reads; `texts` as in crossings.
    A file that is read and has no text here (a link, or gone from disk) is in it too, reading nothing."""
    texts = texts or {}
    found = {src: inside(text, src, repo) for src in sorted(repo.files) if folder(src) == top and readable(src)
             for text in [texts[src] if src in texts else on_disk(src, repo)] if text is not None}
    return found | {path: set() for read in found.values() for path in read if path not in found}


def crossings(repo: Checkout, texts: Mapping[str, str | None] | None = None) -> list[tuple[str, str]]:
    """(source, path) for every read that leaves the source's top-level folder.
    `texts` stands in for the files on disk: a text by path, or None for a file to leave out."""
    texts = texts or {}
    return sorted((src, path) for src in repo.files if readable(src)
                  for text in [texts[src] if src in texts else on_disk(src, repo)] if text is not None
                  for path in outside(text, src, repo))


def _inside_folder(inside_map: Mapping[str, Iterable[str]], top: str) -> dict[str, set[str]]:
    """`within` for a folder whose per-file inside reads are already known, read targets included."""
    found = {src: set(paths) for src, paths in inside_map.items() if folder(src) == top}
    return found | {path: set() for read in found.values() for path in read if path not in found}


def _split_reads(found: set[str], src: str, repo: Checkout) -> tuple[set[str], set[str]]:
    """One file's reads as (outside as `outside` spells them, inside as `inside` does), one parse."""
    outside_set = {path if path in repo.files else path + "/" for path in found if folder(path) != folder(src)}
    inside_set = {path for path in found if folder(path) == folder(src) and path != src
                  and path in repo.files and readable(path)}
    return outside_set, inside_set


def _base_reads(repo: Checkout, texts: Mapping[str, str | None]) -> tuple[list[tuple[str, str]], dict[str, set[str]]]:
    """Every readable file's crossings and inside reads, each file parsed once; `texts` as in `crossings`.

    Files with no text (a link, or gone) are in neither half, as in `crossings` and `within`."""
    crossed: list[tuple[str, str]] = []
    inside_map: dict[str, set[str]] = {}
    for src in sorted(repo.files):
        if not readable(src):
            continue
        text = texts[src] if src in texts else on_disk(src, repo)
        if text is None:
            continue
        outside_set, inside_set = _split_reads(reads(text, src, repo), src, repo)
        inside_map[src] = inside_set
        crossed.extend((src, path) for path in sorted(outside_set))
    return sorted(crossed), inside_map


def nccd_budget(budget: Path | None) -> tuple[float | None, dict[str, float]]:
    """The NCCD ceilings in the caller's budget file, read from disk and parsed by `budget_from_text`.
    The path is passed in, never spelled here: naming the caller's file would itself be a read of it, and
    this tool runs in any checkout. No path, no file or no keys, no ceilings."""
    if budget is None:
        return None, {}
    try:
        text = budget.read_text()
    except OSError:
        return None, {}
    return budget_from_text(text)


def _module_sha() -> str:
    """Sha256 of this file's bytes at import: any edit busts a stale base cache."""
    return _MODULE_SHA


def _cache_file(root: Path, base: str) -> tuple[Path, str] | None:
    """(cache path, `base`'s tree) under the git common dir, shared by every worktree of this repo."""
    tree_out, common_out = git(root, "rev-parse", f"{base}^{{tree}}"), git(root, "rev-parse", "--git-common-dir")
    if tree_out is None or common_out is None or not tree_out.strip() or not common_out.strip():
        return None
    common = Path(common_out.strip())
    if not common.is_absolute():
        common = root / common
    return common / "coupling-cache" / f"{tree_out.strip()}-v{READER_VERSION}-{_module_sha()[:16]}.json", tree_out.strip()


def _payload_digest(payload: Mapping[str, object]) -> str:
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _validated_payload(data: object, tree: str, before: Checkout) -> dict[str, Any] | None:
    """The payload in `data` if it is this reader's entry for `tree` and `before`'s files, else None."""
    if not isinstance(data, dict):
        return None
    payload = {key: data.get(key) for key in
               ("version", "module", "python", "base", "tree", "files", "crossings", "inside")}
    header = (payload["version"], payload["module"], payload["python"], payload["tree"], payload["files"])
    wanted = (READER_VERSION, _module_sha(), f"{sys.version_info[0]}.{sys.version_info[1]}", tree,
              sorted(before.files))
    if (header != wanted or not isinstance(payload["base"], str) or data.get("digest") != _payload_digest(payload)
            or not isinstance(payload["crossings"], list) or not isinstance(payload["inside"], dict)):
        return None
    return payload


def _is_crossing(pair: object, before: Checkout) -> bool:
    return (isinstance(pair, list) and len(pair) == 2 and all(isinstance(part, str) for part in pair)
            and pair[0] in before.files)


def _is_inside_entry(src: object, paths: object, before: Checkout) -> bool:
    return (isinstance(src, str) and src in before.files and isinstance(paths, list)
            and all(isinstance(part, str) for part in paths))


def _cache_maps(payload: Mapping[str, Any], before: Checkout) -> tuple[list[tuple[str, str]], dict[str, set[str]],
                                                                        dict[str, set[str]]] | None:
    """(crossings, per-source outside reads, inside reads) of a validated payload; None if malformed."""
    crossed: list[tuple[str, str]] = []
    outside_map: dict[str, set[str]] = collections.defaultdict(set)
    for pair in payload["crossings"]:
        if not _is_crossing(pair, before):
            return None
        crossed.append((pair[0], pair[1]))
        outside_map[pair[0]].add(pair[1])
    inside_map: dict[str, set[str]] = {}
    for src, paths in payload["inside"].items():
        if not _is_inside_entry(src, paths, before):
            return None
        inside_map[src] = set(paths)
    return crossed, outside_map, inside_map


def _cache_matches_changed(before: Checkout, old: Mapping[str, str | None], outside_map: Mapping[str, set[str]],
                           inside_map: Mapping[str, set[str]]) -> bool:
    """Whether the cache agrees with this run's base blobs for the files it changed."""
    for src, text in old.items():
        if src not in before.files or not readable(src):
            continue
        if text is None:
            if src in inside_map or src in outside_map:
                return False
            continue
        outside_set, inside_set = _split_reads(reads(text, src, before), src, before)
        if inside_map.get(src) != inside_set or outside_map.get(src, set()) != outside_set:
            return False
    return True


def _load_base_cache(root: Path, base: str, before: Checkout,
                     old: Mapping[str, str | None]) -> tuple[list[tuple[str, str]], dict[str, set[str]]] | None:
    """The cached base crossings and inside reads for `base`'s tree; None on any doubt, to recompute.

    A hit is rechecked against this run's base blobs for the files it changed: their reads must match
    the cache. A file this run did not change is trusted to the tree sha - its on-disk text is its
    base blob's, which is how the uncached fallback already reads it."""
    found = _cache_file(root, base)
    if found is None:
        return None
    path, tree = found
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    payload = _validated_payload(data, tree, before)
    if payload is None:
        return None
    maps = _cache_maps(payload, before)
    if maps is None:
        return None
    crossed, outside_map, inside_map = maps
    return (crossed, inside_map) if _cache_matches_changed(before, old, outside_map, inside_map) else None


def _store_base_cache(root: Path, base: str, before: Checkout, crossed: list[tuple[str, str]],
                      inside_map: Mapping[str, Iterable[str]]) -> None:
    """Write the base cache atomically (same-dir temp, rename); last writer wins, content deterministic.

    A cache that cannot be written must never fail the gate it exists to speed up, so OSError is dropped."""
    found = _cache_file(root, base)
    if found is None:
        return
    path, tree = found
    payload: dict[str, object] = {
        "version": READER_VERSION, "module": _module_sha(),
        "python": f"{sys.version_info[0]}.{sys.version_info[1]}", "base": str(base).strip(), "tree": tree,
        "files": sorted(before.files), "crossings": [list(pair) for pair in crossed],
        "inside": {src: sorted(paths) for src, paths in sorted(inside_map.items())},
    }
    tmp: Path | None = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        # Bound the cache: one file per (tree, reader) would otherwise grow with every base that moves.
        # Best effort only - a file another agent is reading unlinks cleanly under it on POSIX.
        for stale in path.parent.iterdir():
            with contextlib.suppress(OSError):
                age = time.time() - stale.stat().st_mtime
                if age > 86400 and (stale.suffix == ".tmp" or (stale.suffix == ".json" and age > 30 * 86400)):
                    stale.unlink(missing_ok=True)
        with tempfile.NamedTemporaryFile("w", dir=path.parent, prefix=f"{path.name}.", suffix=".tmp",
                                         delete=False) as handle:
            tmp = Path(handle.name)
            json.dump({**payload, "digest": _payload_digest(payload)}, handle, sort_keys=True,
                      separators=(",", ":"))
            handle.write("\n")
        with contextlib.suppress(OSError):  # the temp file is 0600; the cache names only tracked paths
            os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        if tmp is not None:
            with contextlib.suppress(OSError):
                tmp.unlink(missing_ok=True)


def staged(root: Path) -> list[Finding]:
    """What the index adds to the folder graph of HEAD; nothing in a repo with no commit to start from."""
    if git(root, "rev-parse", "--verify", "--quiet", "HEAD^{commit}") is None:
        return []
    # --no-renames: a moved file is a file removed and a file added, each judged where it is.
    fields = changes(root, "diff", "--cached", "--no-renames", "--name-status", "-z")
    old, new = changed(root, zip(fields[::2], fields[1::2], strict=False), "HEAD", "")
    return judged(checkout(root, "HEAD"), checkout(root), old, new)


def against(root: Path, base: str, budget: Path | None = None) -> tuple[list[Finding], tuple[int, float], tuple[int, float], dict[str, float], dict[str, float]]:
    """What the files on disk add to the folder graph of commit `base`, and (CCD, NCCD) then and now,
    repo-wide and for each folder the caller's budget file caps (none without one)."""
    fields = changes(root, "diff", "--no-renames", "--name-status", "-z", base)
    untracked = [path for path in changes(root, "ls-files", "-o", "--exclude-standard", "-z") if path]
    before, after = checkout(root, base), checkout(root, extra=untracked)
    old, new = changed(root, [*zip(fields[::2], fields[1::2], strict=False), *(("A", path) for path in untracked)], base, after)

    folder_caps = nccd_budget(budget)[1]
    # The base side depends only on `base`'s tree and this reader, so it is cached under the git common
    # dir and shared by worktrees; the after side is this checkout, parsed fresh every run.
    cached = _load_base_cache(root, base, before, old)
    if cached is None:
        base_crossings, base_inside = _base_reads(before, old)
        _store_base_cache(root, base, before, base_crossings, base_inside)
    else:
        base_crossings, base_inside = cached

    def measure(repo: Checkout, texts: Mapping[str, str | None],
                precomputed: list[tuple[str, str]] | None = None) -> tuple[int, float]:
        nodes = sorted({folder(path) for path in repo.files})
        total = ccd(graph(precomputed if precomputed is not None else crossings(repo, texts))[0], nodes)
        return total, total / tree_ccd(len(nodes))

    def measure_folders(repo: Checkout, texts: Mapping[str, str | None],
                        precomputed: Mapping[str, Iterable[str]] | None = None) -> dict[str, float]:
        found = {}
        for name in folder_caps:
            files = _inside_folder(precomputed, name) if precomputed is not None else within(repo, name, texts)
            if files:
                found[name] = ccd(files, sorted(files)) / tree_ccd(len(files))
        return found

    return (judged(before, after, old, new, base_crossings, base_inside),
            measure(before, old, base_crossings), measure(after, {}),
            measure_folders(before, old, base_inside), measure_folders(after, {}))


def edited(root: Path, paths: Iterable[str]) -> list[Finding]:
    """What the files at `paths`, as they are on disk, add to the graphs of HEAD; nothing without a HEAD.
    This runs after every edit, so it stops as soon as no file reads more than it did: one git call for a
    file that reads nothing, two for an edit that adds no read."""
    paths = [path for path in paths if readable(path)]
    if not paths:
        return []
    after = checkout(root, extra=paths)
    new = {path: text for path in paths if (text := on_disk(path, after)) is not None}
    now = {path: linked(text, path, after) for path, text in new.items()}
    old = {path: git(root, "show", f"HEAD:{path}") for path in new if now[path]}
    # A first look with one file list: the files of HEAD cost another call, and differ only by what is staged.
    if all(now[path] <= linked(text or "", path, after) for path, text in old.items()):
        return []
    before = checkout(root, "HEAD")
    if not before.files:
        return []
    old |= {path: git(root, "show", f"HEAD:{path}") for path in new if path not in old}
    return judged(before, after, old, new)


def print_cuts(drops: Mapping[tuple[str, str], int], weight: Mapping[tuple[str, str], int]) -> None:
    """The ten links whose cutting alone lowers CCD most, with the reads behind each, drop first."""
    print("CCD drop from cutting one link (drop, link, reads behind it):")
    for a, b in sorted(drops, key=lambda link: (-drops[link], weight[link], link))[:10]:
        print(f"  {drops[(a, b)]:3d}  {a} -> {b}  ({weight[(a, b)]})")


def advisory_report(repo: Checkout) -> dict[str, Any]:
    """A read-only explanation of graph risks, backed by reads the reader could resolve."""
    found = crossings(repo)
    links, _ = graph(found)
    nodes = sorted({folder(path) for path in repo.files})
    evidence: dict[tuple[str, str], dict[str, object]] = {}
    for src, target in found:
        pair = (folder(src), folder(target))
        source_text = on_disk(src, repo) or ""
        evidence.setdefault(pair, {"source": src, "line": line_of(source_text, target, src, repo), "target": target})
    findings = []
    for ring in cycles(links, nodes):
        edges = [evidence[(source, target)] for source in ring for target in sorted(links.get(source, set()))
                 if target in ring and (source, target) in evidence]
        findings.append({"kind": "cycle", "folders": ring, "evidence": edges,
                         "consequence": "Changes in these folders can propagate around the dependency loop.",
                         "next_step": "Move shared behavior into a lower-level folder, then make each folder depend on it."})
    unsupported = sorted(path for path in repo.files if Path(path).suffix not in ("", ".py", *SYNTAX))
    return {"coverage": {"status": "partial", "readers": "tracked paths resolved by coupling's language readers",
                          "unsupported_files": unsupported}, "findings": findings}


def print_advisory(report: Mapping[str, Any], as_json: bool) -> None:
    if as_json:
        print(json.dumps(report, sort_keys=True))
        return
    coverage = report["coverage"]
    print(f"coverage: partial ({len(coverage['unsupported_files'])} unsupported tracked files)")
    for item in report["findings"]:
        print(f"cycle group (folders that reach one another): {', '.join(item['folders'])}")
        for edge in item["evidence"]:
            print(f"  evidence: {edge['source']}:{edge['line']} reads {edge['target']}")
        print(f"  consequence: {item['consequence']}")
        print(f"  next step: {item['next_step']}")
    if not report["findings"]:
        print("no cycle findings in the reads this tool resolved")


def split_budget(argv: list[str]) -> tuple[Path | None, list[str]] | None:
    """`--budget PATH` (or `--budget=PATH`) out of `argv`, with what is left; None, with the reason
    printed, when the flag has no path or stands without --against or --packages, the modes that read one."""
    budget: Path | None = None
    rest: list[str] = []
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--budget" and index + 1 < len(argv):
            budget, index = Path(argv[index + 1]), index + 2
        elif arg.startswith("--budget="):
            budget, index = Path(arg.partition("=")[2]), index + 1
        elif arg == "--budget":
            print("coupling: --budget needs a path", file=sys.stderr)
            return None
        else:
            rest.append(arg)
            index += 1
    if budget is not None and rest[:1] not in (["--against"], ["--packages"]):
        print("coupling: --budget is only for --against or --packages", file=sys.stderr)
        return None
    return budget, rest


def run_against(root: Path, ref: str, budget: Path | None, budget_path: Path | None) -> int:
    """The --against gate: measures on both sides of the merge-base with `ref`, the findings, and the
    caller's ceilings when a budget path was passed (shown as passed, read from the root). A budget
    file that exists but carries no folder ceilings has retired them: exit 2 naming --packages, so
    a measurement-policy change cannot read as a silent pass. A missing file names no ceilings."""
    if budget_path is not None and budget_path.is_file():
        ceiling, caps = nccd_budget(budget_path)
        if ceiling is None and not caps:
            print(f"coupling: {budget}: folder ceilings retired (no max_nccd or [nccd_folders]); "
                  "use --packages --budget to enforce [nccd_packages]", file=sys.stderr)
            return 2
    base = git(root, "merge-base", ref, "HEAD")
    if base is None:
        print(f"coupling: no merge-base with {ref}", file=sys.stderr)
        return 2
    added, (was, was_n), (now, now_n), was_folders, now_folders = against(root, base.strip(), budget_path)
    print(f"CCD {was} -> {now}, NCCD {was_n:.2f} -> {now_n:.2f}")
    print("".join(f"{path}:{line}: {code} {message}\n" for path, line, code, message in added), end="")
    ceiling, caps = nccd_budget(budget_path)
    over = budget_problems(was_n, now_n, ceiling, was_folders, now_folders, caps, budget)
    print("".join(f"budget: {problem}\n" for problem in over), end="")
    rose = now_n > was_n + 1e-9 and any(code in ("tangle", "fan-out") for _, _, code, _ in added)
    return 1 if rose or over or any(code == "loop" for _, _, code, _ in added) else 0


def report_folder(repo: Checkout, name: str) -> int:
    """The within-folder report: its read graph, shape, cycles and cheapest cuts."""
    files = within(repo, name.rstrip("/") or ".")
    if not files:
        print(f"coupling: no source files in top-level folder {name}", file=sys.stderr)
        return 2
    total, tree = ccd(files, sorted(files)), tree_ccd(len(files))
    print(f"files {len(files)}, links {sum(map(len, files.values()))} (a tree has {len(files) - 1})")
    print(f"CCD {total}, balanced binary tree {tree:.0f}, NCCD {total / tree:.2f}")
    print("".join(f"cycle of {len(ring)}: {' '.join(ring)}\n" for ring in cycles(files, sorted(files))), end="")
    wide = sorted((src for src in files if len(files[src]) > 3), key=lambda src: (-len(files[src]), src))
    if wide:
        print("reads more than three: " + ", ".join(f"{src} {len(files[src])}" for src in wide))
    weight = {(a, b): 1 for a, links in files.items() for b in links}
    print_cuts(cuts(files, sorted(files)), weight)
    return 0


def _print_pkg_findings(found: Mapping[str, Any]) -> None:
    if found["undeclared"]:
        print("".join(f"undeclared: {a} -> {b}\n" for a, b in found["undeclared"]), end="")
    else:
        print("undeclared prod edges: none")
    if found["undeclared_dev"]:
        print("".join(f"undeclared-dev: {a} -> {b}\n" for a, b in found["undeclared_dev"]), end="")
    else:
        print("undeclared dev edges: none")
    if found["stale"]:
        print("".join(f"stale: {a} -> {b} ({kind})\n" for a, b, kind in found["stale"]), end="")
    else:
        print("stale declarations: none")
    print(f"unmanifested: {', '.join(found['unmanifested']) if found['unmanifested'] else 'none'}")
    if found["unresolved"]:
        print("".join(f"unresolved-load: {path}:{line}: {fragment}\n" for path, line, fragment in found["unresolved"]), end="")
    else:
        print("unresolved-load: none")


def report_packages(repo: Checkout, budget: Path | None = None) -> int:
    """The package-mode report: prod and dev graphs, shipped-file internal graphs per package,
    and the declaration findings (undeclared, undeclared dev, stale, unmanifested,
    unresolved-load). Exit 1 when the prod graph has a cycle or, when a budget file is passed,
    when measured prod NCCD is over its [nccd_packages] prod ceiling (compared at the 2dp the
    ceilings are written in, as `budget_problems` compares), a dev or internal cycle exists, a
    prod edge is undeclared or a prod declaration stale, or a shipped internal NCCD is over its
    package ceiling; 2 when that budget file cannot be read or parsed, or carries no prod
    ceiling at all: a budget passed to this mode is asked to enforce that ceiling, so its
    absence is an error, not a silent pass. Undeclared dev edges and stale dev declarations
    are reported, not enforced, in either mode."""
    prod_ceiling: float | None = None
    pkg_caps: dict[str, float] = {}
    if budget is not None:
        try:
            prod_ceiling, pkg_caps = budget_packages_from_text(budget.read_text())
        except (OSError, ValueError) as exc:
            print(f"coupling: {budget}: {exc}", file=sys.stderr)
            return 2
        if prod_ceiling is None:
            print(f"coupling: {budget}: no prod ceiling in [nccd_packages]; "
                  "--packages --budget requires a prod ceiling to enforce", file=sys.stderr)
            return 2
    found = package_report(repo)
    for label in ("prod", "dev"):
        graph_found = found[label]
        nodes = graph_found["nodes"]
        print(f"{label} packages {len(nodes)}, {label} links {len(graph_found['edges'])} (a tree has {max(len(nodes) - 1, 0)})") if label == "prod" else \
            print(f"dev packages {len(nodes)}, dev links {len(graph_found['edges'])}")
        print(f"{label} CCD {graph_found['ccd']}, balanced binary tree {graph_found['tree']:.0f}, NCCD {graph_found['nccd']:.2f}")
        if graph_found["cycles"]:
            print("".join(f"{label} cycle of {len(ring)}: {' '.join(ring)}\n" for ring in graph_found["cycles"]), end="")
        else:
            print(f"{label} cycles: none")
        for edge in graph_found["edges"]:
            readers = ", ".join(graph_found["sole"].get(f"{edge[0]} -> {edge[1]}", []))
            print(f"{label} edge {edge[0]} -> {edge[1]}: {readers}")
    for package in sorted(found["internal"]):
        info = found["internal"][package]
        rings = "; ".join(" ".join(ring) for ring in info["cycles"]) or "none"
        print(f"internal {package}: files {info['files']}, CCD {info['ccd']}, NCCD {info['nccd']:.2f}, cycles {rings}")
    _print_pkg_findings(found)
    failed = bool(found["prod"]["cycles"])
    if budget is not None and prod_ceiling is not None:
        problems = package_budget_problems(found, prod_ceiling, pkg_caps, budget)
        print("".join(f"{problem}\n" for problem in problems), end="")
        failed = failed or bool(problems)
    return 1 if failed else 0


def package_budget_problems(found: Mapping[str, Any], prod_ceiling: float, pkg_caps: Mapping[str, float],
                         budget: Path) -> list[str]:
    """Why a --packages --budget run fails beyond a prod cycle, one printed line each: prod NCCD
    over its ceiling, a dev or shipped internal cycle, an undeclared or stale prod declaration,
    a shipped internal NCCD over its cap (or a cap with no internal graph to check)."""
    problems: list[str] = []
    if round(found["prod"]["nccd"], 2) > prod_ceiling:
        problems.append(f"budget: prod NCCD {found['prod']['nccd']:.2f} > ceiling {prod_ceiling:g} in {budget}")
    for ring in found["dev"]["cycles"]:
        problems.append(f"budget: dev cycle of {len(ring)}: {' '.join(ring)}")
    for package in sorted(found["internal"]):
        for ring in found["internal"][package]["cycles"]:
            problems.append(f"budget: internal {package} cycle of {len(ring)}: {' '.join(ring)}")
    problems += [f"budget: undeclared prod edge {a} -> {b}" for a, b in found["undeclared"]]
    problems += [f"budget: stale prod declaration {a} -> {b}"
                 for a, b, kind in found["stale"] if kind == "prod"]
    for name, cap in sorted(pkg_caps.items()):
        info = found["internal"].get(name)
        if info is None:
            problems.append(f"budget: internal {name} ceiling {cap:g} in {budget} has no internal graph to check")
        elif round(info["nccd"], 2) > cap:
            problems.append(f"budget: internal {name} NCCD {info['nccd']:.2f} > ceiling {cap:g} in {budget}")
    return problems


def main(argv: list[str]) -> int:
    global GIT_TIMEOUT
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30,
                         check=False, env=_env())
    if top.returncode != 0:
        print("coupling: not inside a git checkout", file=sys.stderr)
        return 2
    root = Path(top.stdout.strip())
    # A relative --budget path is read from the checkout root, wherever this runs from.
    split = split_budget(argv)
    if split is None:
        return 2
    budget, argv = split
    budget_path = budget if budget is None or budget.is_absolute() else root / budget
    if argv in (["--advisory"], ["--advisory", "--json"]):
        print_advisory(advisory_report(checkout(root)), "--json" in argv)
        return 0
    if argv[:1] == ["--against"] and len(argv) == 2:
        GIT_TIMEOUT = GATE_TIMEOUT
        return run_against(root, argv[1], budget, budget_path)
    if argv == ["--packages"]:
        return report_packages(checkout(root), budget_path)
    if argv == ["--staged"]:
        loops = [finding for finding in staged(root) if finding[2] == "loop"]
        print("".join(f"{path}:{line}: {code} {message}\n" for path, line, code, message in loops), end="")
        return 1 if loops else 0
    repo = checkout(root)
    if len(argv) == 1:
        return report_folder(repo, argv[0])
    found = crossings(repo)
    if argv:
        print("".join(f"{src} -> {path}\n" for src, path in found if [folder(src), folder(path)] == argv[:2]), end="")
        return 0
    links, weight = graph(found)
    nodes = sorted({folder(path) for path in repo.files})
    total, tree = ccd(links, nodes), tree_ccd(len(nodes))
    print(f"folders {len(nodes)}, links {len(weight)} (a tree has {len(nodes) - 1})")
    print(f"CCD {total}, balanced binary tree {tree:.0f}, NCCD {total / tree:.2f}")
    for ring in cycles(links, nodes):
        order, up = way_out(ring, weight)
        freed = ccd({a: {b for b in links[a] if (a, b) not in up} for a in links}, nodes)
        print(f"cycle of {len(ring)}: {' '.join(ring)}")
        print(f"  out of it by moving {sum(weight[link] for link in up)} reads, for CCD {freed} and NCCD {freed / tree:.2f};"
              " the links that point up this order:")
        print(f"  {' > '.join(order)}")
        print("".join(f"    {a} -> {b}  ({weight[(a, b)]})\n" for a, b in sorted(up, key=lambda link: -weight[link])), end="")
    pairs = sorted(f"{a}-{b}" for a, b in weight if a < b and (b, a) in weight)
    print(f"two-way pairs {len(pairs)}: {' '.join(pairs)}")
    print("children: " + ", ".join(f"{a} {len(links[a])}" for a in sorted(links, key=lambda a: (-len(links[a]), a))))
    print_cuts(cuts(links, nodes), weight)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
