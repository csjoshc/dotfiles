#!/usr/bin/env python3
"""Folder coupling of a git checkout: which top-level folder reads which, and how far that is from a tree.

A read is a tracked path the code anchors: a whole string or a bare word, or a path after a variable, a
`/` or a `..` (`$REPO/wsl/notify.sh`, `REPO .. "/wsl/notify.sh"`, `../harness/managed.json`). A path inside
a sentence, a comment or a docstring is a mention and is left out. A Python import from another directory
is a read too.
Read this way: Python, shell (a shebang or an rc name marks a file with no suffix), Lua, PowerShell,
JavaScript and TypeScript, and the JSON, TOML, YAML and tmux files that name paths as data.
Not seen: a path built at run time, a file reached through an installed link (`~/.local/bin/...`), a glob
under a one-word dir (`wsl/*.py`), prose (Markdown), and what a test reads, since no code depends on a test.

The measure is Lakos's (Large-Scale C++ Software Design, 1996, chapter 4), with a top-level folder as his
component; `.` is the files at the checkout root. CCD (cumulative component dependency) is, for each
folder, itself plus every folder it reaches, summed: what a test of each folder brings along. NCCD is CCD
over the CCD of a balanced binary tree with as many folders, (N+1)*log2(N+1) - N. About 1.0 is a tree,
under it is flatter, over it is more tangled, and a cycle costs most: every folder on it brings all the
others. Nothing is stored: compare a run on a branch with a run on main.

Run inside the checkout:
python3 -B coupling.py        the measure, each cycle with the cheapest way out of it, and the links whose
                              removal lowers CCD most
python3 -B coupling.py A B    the reads behind the link from folder A to folder B
"""
from __future__ import annotations

import ast
import collections
import itertools
import math
import posixpath
import re
import subprocess
import sys
from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

# Variables that hold the checkout. A root-level file needs one before it: a bare README.md or AGENTS.md
# is as often in a home or a temp repo.
AT_CHECKOUT = ("$REPO/", "$repo/")
# The line and block comment of each kind of source the token reader takes; JSON has neither. `#{` is a
# tmux format and `${x#y}` a shell expansion, so a `#` opens a comment only before a space or a `!`.
HASH = r"#(?=[\s!]|$)"
SYNTAX: dict[str, tuple[str | None, str | None]] = {
    **dict.fromkeys((".sh", ".bash", ".zsh", ".toml", ".yaml", ".yml", ".conf"), (HASH, None)),
    **dict.fromkeys((".ps1", ".psm1"), (HASH, r"<#.*?#>")),
    **dict.fromkeys((".js", ".mjs", ".cjs", ".ts", ".tsx"), ("//", r"/\*.*?\*/")),
    ".lua": ("--", None),
    ".json": (None, None),
}
RC_NAMES = {"zshrc", "zprofile", "zshenv", "bashrc"}
QUOTED = re.compile(r'"((?:[^"\\]|\\.)*)"|\'([^\']*)\'')
# A path and what anchors it: a variable (`$REPO/`, `${repo}/`, `$env:HOME\`), the end of an expansion or
# a placeholder (`}/`, `)/`), or a bare separator after a concatenation.
ANCHORED = re.compile(r"(\$\{?[\w:]+\}?[/\\]+|[})\]][/\\]+|[/\\]+)?([\w.-]+(?:[/\\]+[\w.-]+)*)")

Graph = Mapping[str, set[str]]


@dataclass(frozen=True)
class Checkout:
    """A checkout's tracked files, the directories that hold them, and each Python module one file alone names
    (two files share `conftest` or `run`, so those name neither)."""
    root: Path
    files: frozenset[str]
    dirs: frozenset[str]
    modules: Mapping[str, str]


def checkout(root: Path) -> Checkout:
    tracked = subprocess.run(["git", "-C", str(root), "ls-files"], capture_output=True, text=True, timeout=30,
                             check=True).stdout.splitlines()
    stems = collections.Counter(Path(p).stem for p in tracked if p.endswith(".py"))
    return Checkout(root, frozenset(tracked), frozenset(d.as_posix() for p in tracked for d in Path(p).parents) - {"."},
                    {Path(p).stem: p for p in tracked if p.endswith(".py") and stems[Path(p).stem] == 1})


def folder(path: str) -> str:
    """The top-level folder of a tracked path; `.` for a file at the checkout root."""
    return path.split("/", 1)[0] if "/" in path else "."


def is_test(path: str) -> bool:
    """A test or a skill's eval fixture, which no other code depends on."""
    name = Path(path).name
    return (bool({"tests", "evals"} & set(Path(path).parts[:-1])) or name.endswith("_test.py")
            or name.startswith(("test_", "test.", "test-")) or ".test." in name)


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


def imports(tree: ast.Module) -> list[str]:
    """The module names the code imports, as written."""
    names = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.append(node.module)
    return names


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
        # A same-directory module wins the name, as it does on sys.path.
        return found | {repo.modules[name] for name in imports(tree)
                        if name in repo.modules and name not in sys.stdlib_module_names
                        and Path(src).with_name(f"{name}.py").as_posix() not in repo.files}
    syntax = marks(src, text)
    return {p for piece, bare in spans(text, *syntax) for p in spelled(piece, src, repo, bare)} if syntax else set()


def source(path: str, repo: Checkout) -> str | None:
    """The text of a file the reader takes; None for a test, a link and any other kind of file."""
    file = repo.root / path
    if is_test(path) or Path(path).suffix not in ("", ".py", *SYNTAX) or file.is_symlink() or not file.is_file():
        return None
    return file.read_text(errors="replace")


def crossings(repo: Checkout) -> list[tuple[str, str]]:
    """(source, path) for every read by non-test code that leaves the source's top-level folder; a
    directory ends in `/` and stands for all it holds."""
    return sorted((src, path if path in repo.files else path + "/") for src in repo.files
                  if (text := source(src, repo)) is not None
                  for path in reads(text, src, repo) if folder(path) != folder(src))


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


def main(argv: list[str]) -> int:
    top = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=30, check=False)
    if top.returncode != 0:
        print("coupling: not inside a git checkout", file=sys.stderr)
        return 2
    repo = checkout(Path(top.stdout.strip()))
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
    print("CCD drop from cutting one link (drop, link, reads behind it):")
    drops = cuts(links, nodes)
    for a, b in sorted(drops, key=lambda link: (-drops[link], weight[link], link))[:10]:
        print(f"  {drops[(a, b)]:3d}  {a} -> {b}  ({weight[(a, b)]})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
