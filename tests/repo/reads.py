"""Which tracked paths a source file names: the reads behind tests/suites.toml, the folder seams and nccd.py.

A read is a tracked path the code anchors: a whole string or a bare word, or a path after a variable, a
`/` or a `..` (`$REPO/wsl/notify.sh`, `REPO .. "/wsl/notify.sh"`, `../harness/managed.json`). A path inside
a sentence, a comment or a docstring is a mention and is left out. A Python import from another directory
is a read too.
Read this way: Python, shell (a shebang or an rc name marks a file with no suffix), Lua, PowerShell,
JavaScript and TypeScript, and the JSON, TOML, YAML and tmux files that name paths as data.
Not seen: a path built at run time, a file reached through the link bootstrap installs
(`~/.local/bin/...`), a glob under a one-word dir (`wsl/*.py`), and prose (Markdown).
The test map keeps the wider `named`: there a mention still selects the test, which is the safe side.

`python3 -B tests/repo/reads.py` lists every read that crosses a top-level folder.
"""

import ast
import collections
import functools
import itertools
import posixpath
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


def imported(path: str) -> set[str]:
    """The tracked modules a Python file imports from another directory; a same-directory module wins the
    name, as it does on sys.path."""
    return {MODULES[name] for name in imports(path)
            if name in MODULES and name not in sys.stdlib_module_names
            and Path(path).with_name(f"{name}.py").as_posix() not in FILES}


def folder(path: str) -> str:
    """The top-level folder of a tracked path; `.` for a file at the checkout root."""
    return path.split("/", 1)[0] if "/" in path else "."


def is_test(path: str) -> bool:
    """A test or a skill's eval fixture, which no other code depends on."""
    name = Path(path).name
    return (bool({"tests", "evals"} & set(Path(path).parts[:-1])) or name.endswith("_test.py")
            or name.startswith(("test_", "test.", "test-")) or ".test." in name)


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


def tracked(path: str, src: str, rooted: bool) -> str | None:
    """The tracked file or dir that `path`, spelled in `src`, names."""
    parts = path.split("/")
    if not set(parts) - {".", ".."}:  # `..` alone is Lua's concatenation, `.` the shell's source
        return None
    if ".." in parts or parts[0] == ".":
        # From the source's own directory; else what follows the last `..`, from the checkout
        # (wezterm/lib/panes.lua climbs out of the config dir its folder is linked into).
        own = posixpath.normpath(posixpath.join(posixpath.dirname(src), path))
        rest = "/".join(parts[len(parts) - parts[::-1].index(".."):] if ".." in parts else parts[1:])
        return next((p for p in (own, rest) if p in FILES or p in DIRS), None)
    # A one-segment dir (git, lib, zsh) is as often a command or a word, and a root-level file needs a
    # spelling from the root: a bare README.md or AGENTS.md is as often in a home or a temp repo.
    if (path in DIRS and "/" in path) or (path in FILES and ("/" in path or rooted)):
        return path
    return None


def spelled(text: str, src: str, bare: bool = False, at_root: bool = False) -> Iterator[str]:
    """The tracked paths one string or piece of code anchors; `bare` is code outside a string, where every
    word stands alone, and `at_root` a string that starts at the checkout."""
    whole = text.strip().rstrip("/\\*")  # `wezterm/lib/**` and `obsidian/plugins/` name the directory
    for match in ANCHORED.finditer(text):
        lead, path = match.group(1) or "", re.sub(r"[/\\]+", "/", match.group(2))
        start = at_root and match.start() == 0
        if lead or bare or start or match.group(0) == whole:
            found = tracked(AT_CHECKOUT.get(lead, "") + path, src, start or lead in AT_CHECKOUT)
            if found:
                yield found


def anchored(text: str, src: str) -> set[str]:
    """The tracked paths the text of source `src` anchors, as the module docstring defines it."""
    if src.endswith(".py"):
        return {p for piece, at_root in strings(ast.parse(text)) for p in spelled(piece, src, at_root=at_root)}
    syntax = marks(src, text)
    return {p for piece, bare in spans(text, *syntax) for p in spelled(piece, src, bare)} if syntax else set()


@functools.cache
def reads(path: str) -> frozenset[str]:
    """The tracked paths a source reads; a directory ends in `/` and stands for all it holds."""
    file = REPO / path
    if Path(path).suffix not in ("", ".py", *SYNTAX) or file.is_symlink() or not file.is_file():
        return frozenset()
    found = anchored(file.read_text(errors="replace"), path) | (imported(path) if path.endswith(".py") else set())
    return frozenset(p if p in FILES else p + "/" for p in found)


def crossings() -> list[tuple[str, str]]:
    """(source, path) for every read by non-test code that leaves the source's top-level folder."""
    return sorted((src, path) for src in TRACKED if not is_test(src)
                  for path in reads(src) if folder(path) != folder(src))


if __name__ == "__main__":
    for src, path in crossings():
        print(src, path)
