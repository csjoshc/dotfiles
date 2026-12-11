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
python3 -B coupling.py --staged  the loops the index adds to HEAD (pre-commit)
python3 -B coupling.py --against REF [--budget PATH]
                                 CCD and NCCD at the merge-base with REF and now, and what the change
                                 adds; exit 1 on a new loop, between folders or inside one, or when NCCD rose
                                 and a new link (a tangle or a fan-out) has no `link-ok:` reason (pre-push).
                                 PATH is the caller's NCCD ceiling file, read only when passed (this repo's
                                 pre-push hook passes its own); without it there are no ceilings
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
    return (bool({"tests", "evals"} & set(Path(path).parts[:-1])) or name.endswith("_test.py")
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
    printed, when the flag has no path or stands without --against, the only mode that reads one."""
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
    if budget is not None and rest[:1] != ["--against"]:
        print("coupling: --budget is only for --against", file=sys.stderr)
        return None
    return budget, rest


def run_against(root: Path, ref: str, budget: Path | None, budget_path: Path | None) -> int:
    """The --against gate: measures on both sides of the merge-base with `ref`, the findings, and the
    caller's ceilings when a budget path was passed (shown as passed, read from the root)."""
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
