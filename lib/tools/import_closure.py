#!/usr/bin/env python3
"""Import closure of each test tree: what its tests pull in from the package, against a base commit.

A test file's imports are followed through the checkout's own modules (an import of a package is the
file it names). Resolution is textual, as coupling's is: it is not a sys.path, so a module a test
reaches only by adding a directory to sys.path at run time is not seen. The closure counts every
package module a test tree reaches, not just the ones it names. Only module-scope imports count: a
function-local import runs when the function does, not when the module loads. Test modules are
followed but not counted, so a shared test helper still contributes what it reads. A package
`__init__.py` whose module-scope pass finds no imports counts no module either, for the same reason:
its docstring pulls nothing in, so moving its code into a submodule is not growth by construction.

A test tree is a directory holding test files, discovered from the tracked tree: nothing is listed
here, and a new suite is measured as soon as it exists. Its closure is compared, by how many modules
it reaches, with the same tree at the merge-base of the base commit and HEAD, read through git and
never checked out. A tree fails when it reaches more modules than the base does; a rename that keeps
the count is not growth, and only the failure message names the modules gained. The union over every
tree is judged the same way, which a test moved between trees cannot lower. A tree that is new since
the base has no baseline to grow from and is only reported.

  python3 -B import_closure.py                 every test tree against origin/main
  python3 -B import_closure.py --staged        only the trees the index can move (pre-commit)
  python3 -B import_closure.py --base REF      against another commit

Exit 1 when a closure grew, 2 when the checkout cannot be read. When the base commit is missing
(offline, or a shallow clone without it) the check prints a warning and passes: a hook that cannot
see the baseline must not block a commit, as coupling's gate does.

The hook at commit judges the index against HEAD, the way coupling --staged does, so a commit may not
grow a closure. There is deliberately no pre-push hook: the measure is an absolute per-tree count, so
a stack whose parent refactors grew closures is red against origin/main until it merges, and a gate
that blocks its own introduction cannot land. --base origin/main stays available for a manual run,
and the backstop can be wired once the stack lands. The parsed imports of each file text are cached
in the git directory, keyed by content, so a later run parses only what changed: the first run of
this repo takes about two seconds, the runs after it well under one.
"""
from __future__ import annotations

import ast
import hashlib
import json
import os
import posixpath
import sys
from collections.abc import Iterable, Iterator, Mapping
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import coupling

Texts = Mapping[str, str | None]
Spellings = tuple[tuple[str, int], ...]
# The package modules reached from one test tree, by path.
Closure = frozenset[str]
# The union over every test tree, under a key no directory can have.
ALL = "<all>"
# The key for test files at the checkout root, whose directory is the empty string.
ROOT = "<root>"
CACHE = "import-closure-cache.json"


def test_dirs(files: Iterable[str]) -> list[str]:
    """Every directory holding a Python test file, sorted: the test trees, discovered, never listed."""
    return sorted({posixpath.dirname(path) for path in files if path.endswith(".py") and coupling.is_test(path)})


def members(directory: str, files: Iterable[str]) -> set[str]:
    """The test files directly in `directory`."""
    return {path for path in files
            if path.endswith(".py") and coupling.is_test(path) and posixpath.dirname(path) == directory}


def scoped(tree: ast.Module) -> Iterator[ast.AST]:
    """Every node that runs when the module loads: a function body does not, a class body does."""
    stack: list[ast.AST] = list(tree.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        yield node
        stack.extend(ast.iter_child_nodes(node))


def spellings(tree: ast.Module) -> Spellings:
    """The module-scope imports of a module as (dotted name, relative level): text only, so a file has
    the same ones on either side of the base, and resolving them against a checkout comes later."""
    found: list[tuple[str, int]] = []
    for node in scoped(tree):
        if isinstance(node, ast.Import):
            found += [(alias.name, 0) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            # `from pkg import name` can reach pkg/name.py and is always pkg itself, so both are counted.
            found += [(name, node.level) for alias in node.names
                      for name in (f"{module}.{alias.name}".lstrip("."), module)]
    return tuple(found)


def digest(text: str) -> str:
    # A cache fingerprint, never a security hash.
    return hashlib.sha1(text.encode("utf-8", "surrogatepass"), usedforsecurity=False).hexdigest()


def cache_file(root: Path) -> Path | None:
    """Where parsed imports are kept: the git directory, shared by a checkout's worktrees."""
    git_dir = coupling.git(root, "rev-parse", "--git-common-dir")
    return None if git_dir is None else (root / git_dir.strip() / CACHE).resolve()


def read_cache(path: Path | None) -> dict[str, list]:
    try:
        data = json.loads(path.read_text()) if path else {}
    except (OSError, ValueError):
        return {}
    # The format may change; a cache from another version is ignored and written again.
    if not isinstance(data, dict) or data.get("version") != 1:
        return {}
    imports = data.get("imports", {})
    return imports if isinstance(imports, dict) else {}


def write_cache(path: Path | None, imports: Mapping[str, list]) -> None:
    """Atomically, and silently: a read-only checkout still checks, it just parses again next time."""
    if path is None:
        return
    try:
        temporary = path.with_suffix(f".{os.getpid()}.tmp")
        temporary.write_text(json.dumps({"version": 1, "imports": imports}, sort_keys=True))
        temporary.replace(path)
    except OSError:
        pass


def prefetch(texts: Iterable[str | None], cached: dict[str, list]) -> dict[str, Spellings]:
    """The module-scope imports of each distinct text, from the cache when it has them."""
    raw: dict[str, Spellings] = {}
    for text in dict.fromkeys(text for text in texts if text is not None):
        key = digest(text)
        if key not in cached:
            try:
                cached[key] = [[name, level] for name, level in spellings(ast.parse(text))]
            except SyntaxError:  # an edit in progress: nothing can be said about it yet
                cached[key] = []
        raw[text] = tuple((name, level) for name, level in cached[key])
    return raw


class Parsed:
    """Module-scope imports by file, resolved against one checkout."""

    def __init__(self, texts: Texts, repo: coupling.Checkout, raw: Mapping[str, Spellings]) -> None:
        self.texts, self.repo, self.raw = texts, repo, raw
        self.by_file: dict[str, set[str]] = {}
        self.lookup: dict[tuple[str, str, int], str | None] = {}
        self.inits: dict[str, bool] = {}

    def of(self, src: str) -> set[str]:
        if src not in self.by_file:
            text = self.texts.get(src)
            self.by_file[src] = set() if text is None else self.resolve(src, self.raw.get(text, ()))
        return self.by_file[src]

    def named(self, name: str, base: str, level: int) -> str | None:
        # Many files in one directory import the same names, so one lookup serves them all.
        key = (name, base, level)
        if key not in self.lookup:
            self.lookup[key] = coupling.module_file(name, base, bool(level), self.repo)
        return self.lookup[key]

    def resolve(self, src: str, names: Iterable[tuple[str, int]]) -> set[str]:
        here = posixpath.dirname(src)
        found = set()
        for name, level in names:
            base = posixpath.normpath(posixpath.join(here, *[".."] * (level - 1))) if level else here
            if path := self.named(name, base, level):
                found.add(path)
                found.update(self.packages(path))
        return found

    def packages(self, path: str) -> set[str]:
        """The `__init__.py` of each folder above a module: `import a.b` runs a's package too, so
        growth there belongs to the importing tree's closure."""
        found = set()
        folder = posixpath.dirname(path)
        while folder:
            init = posixpath.join(folder, "__init__.py")
            if init in self.repo.files:
                found.add(init)
            folder = posixpath.dirname(folder)
        return found

    def importless_init(self, path: str) -> bool:
        """Whether a package init pulls nothing in: a module-scope pass over it finds no imports.

        A text that does not parse counts as today, because nothing can be said about it yet."""
        if posixpath.basename(path) != "__init__.py":
            return False
        if path not in self.inits:
            text = self.texts.get(path)
            try:
                self.inits[path] = text is not None and not spellings(ast.parse(text))
            except SyntaxError:
                self.inits[path] = False
        return self.inits[path]


def closure(starts: Iterable[str], parsed: Parsed) -> Closure:
    """Every package module reachable from `starts`, following imports through test modules too.

    An importless package init is reached but contributes no module, as the module docstring says."""
    seen: set[str] = set()
    stack = list(starts)
    while stack:
        src = stack.pop()
        if src in seen:
            continue
        seen.add(src)
        stack.extend(sorted(parsed.of(src) - seen))
    return frozenset(path for path in seen
                     if not coupling.is_test(path) and not parsed.importless_init(path))


def measure(files: Iterable[str], parsed: Parsed) -> dict[str, Closure]:
    """Each test tree's closure, and the union of them all under ALL."""
    files = list(files)
    found = {directory or ROOT: closure(members(directory, files), parsed) for directory in test_dirs(files)}
    found[ALL] = frozenset().union(*found.values())
    return found


def widest(*counted: Mapping[str, Closure]) -> dict[str, Closure]:
    """The union of each tree's closures across baselines: a merge may reach what either side reached."""
    found: dict[str, set[str]] = {}
    for base in counted:
        for name, reached in base.items():
            found.setdefault(name, set()).update(reached)
    return {name: frozenset(reached) for name, reached in found.items()}


def findings(now: Mapping[str, Closure], base: Mapping[str, Closure], only: set[str] | None = None) -> list[str]:
    """Why a closure grew, one line per tree; empty when each is at or below the base. Growth is a
    larger count, not a different set: a rename keeps the count and is not growth. `only` limits the
    trees judged to those a change can move."""
    problems: list[str] = []
    for name in sorted(now):
        if name not in base or (only is not None and name not in only):
            continue
        if len(now[name]) > len(base[name]):
            grew = sorted(now[name] - base[name])
            shown = ", ".join(grew[:5]) + (f", and {len(grew) - 5} more" if len(grew) > 5 else "")
            label = "all test trees" if name == ALL else f"{name or ROOT}/"
            problems.append(f"{label}: {len(base[name])} -> {len(now[name])}, grew by {len(now[name]) - len(base[name])}: {shown}")
    return problems


def moved(now: Mapping[str, Closure], base: Mapping[str, Closure], changed: Iterable[str],
          now_files: Iterable[str], base_files: Iterable[str]) -> set[str]:
    """The trees a change can move: one whose test files it touches, or one that reaches a changed
    module before or after. A tree none of these is near cannot have a different closure."""
    changed = set(changed)
    now_files, base_files = set(now_files), set(base_files)
    touched = {posixpath.dirname(path) or ROOT for path in changed
               if path.endswith(".py") and path in now_files | base_files and coupling.is_test(path)}
    found = {name for name in now if name != ALL and (name in touched
             or changed & (now.get(name, frozenset()) | base.get(name, frozenset())))}
    return found | {ALL} if found else set()


def texts_at(root: Path, repo: coupling.Checkout, ref: str | None = None, staged: bool = False) -> dict[str, str | None]:
    """The text of each Python file of `repo`, from commit `ref`, the index, or the working tree."""
    names = sorted(path for path in repo.files if path.endswith(".py"))
    if ref is None and not staged:
        return {path: coupling.on_disk(path, repo) for path in names}
    specs = [f"{ref}:{path}" if ref else f":{path}" for path in names]
    found = coupling.blobs(root, specs)
    return {path: found[spec] for path, spec in zip(names, specs, strict=True)}


def base_texts(root: Path, base: coupling.Checkout, base_ref: str, now: Mapping[str, str | None],
               staged: bool = False) -> dict[str, str | None]:
    """The base side's texts, reusing the current side's for every file the change did not touch: one
    git read of the changed files instead of the whole tree. `staged` compares the index to the base,
    as the hook at commit does."""
    diff = ["diff"] + (["--cached"] if staged else []) + ["--no-renames", "--name-only", "-z", base_ref, "--", "*.py"]
    changed = set((coupling.git(root, *diff) or "").split("\0"))
    names = sorted(path for path in base.files if path.endswith(".py") and (path not in now or path in changed))
    found = coupling.blobs(root, [f"{base_ref}:{path}" for path in names])
    texts: dict[str, str | None] = {}
    for path in base.files:
        if path.endswith(".py"):
            texts[path] = found[f"{base_ref}:{path}"] if path in changed or path not in now else now[path]
    return texts


def check(root: Path, base_ref: str, staged: bool = False) -> int:
    """Compare test trees with `base_ref`; the exit status the hook reports. The baseline is the
    merge-base with HEAD, as coupling and the push gate measure, so a base that has moved on does not
    count another branch's work as this one's."""
    found_base = coupling.git(root, "merge-base", base_ref, "HEAD")
    if found_base is None:
        print(f"import closure: no {base_ref} commit to measure against (offline?); skipping", file=sys.stderr)
        return 0
    base_commit = found_base.strip()
    now_repo, base_repo = coupling.checkout(root), coupling.checkout(root, base_commit)
    now_texts = texts_at(root, now_repo, staged=staged)
    base_side = base_texts(root, base_repo, base_commit, now_texts, staged=staged)
    # A merge may reach what either parent reached, so it is judged against both: what it reaches
    # beyond their union is growth it introduced. HEAD alone would count the merged branch's work.
    other_commit = ((coupling.git(root, "rev-parse", "-q", "--verify", "MERGE_HEAD") or "").strip()
                    if staged else "")
    other_repo = coupling.checkout(root, other_commit) if other_commit else None
    other_texts = base_texts(root, other_repo, other_commit, now_texts, staged=True) if other_repo else {}
    path = cache_file(root)
    cached = read_cache(path)
    raw = prefetch([*now_texts.values(), *base_side.values(), *other_texts.values()], cached)
    now = measure(now_repo.files, Parsed(now_texts, now_repo, raw))
    base = measure(base_repo.files, Parsed(base_side, base_repo, raw))
    if other_repo:
        base = widest(base, measure(other_repo.files, Parsed(other_texts, other_repo, raw)))
    write_cache(path, cached)
    only = None
    if staged:
        changed = (coupling.git(root, "diff", "--cached", "--no-renames", "--name-only", "-z") or "").split("\0")
        only = moved(now, base, [name for name in changed if name], now_repo.files, base_repo.files)
    problems = findings(now, base, only)
    where = f"{base_ref} ({base_commit[:8]})" + (f" and its other parent ({other_commit[:8]})" if other_repo else "")
    for name in sorted(now):
        if name != ALL and name not in base and (only is None or name in only):
            print(f"import closure: {name}/ is new since {where}; no baseline to grow from")
    judged = len(only - {ALL}) if only is not None else len(now) - 1
    print(f"import closure: {judged} test trees judged, {len(now[ALL])} package modules reached, against {where}")
    for problem in problems:
        print(f"import closure: FAIL {problem}")
    if not problems:
        print("import closure: no test tree reaches more than on the base")
    return 1 if problems else 0


def main(argv: list[str]) -> int:
    args = list(argv)
    staged = "--staged" in args
    if staged:
        args.remove("--staged")
    ref = "origin/main"
    if args[:1] == ["--base"] and len(args) == 2:
        ref = args[1]
    elif args:
        print("usage: import_closure.py [--staged] [--base REF]", file=sys.stderr)
        return 2
    top = coupling.git(Path.cwd(), "rev-parse", "--show-toplevel")
    if top is None:
        print("import closure: not inside a git checkout", file=sys.stderr)
        return 2
    return check(Path(top.strip()), ref, staged)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
