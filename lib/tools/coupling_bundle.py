#!/usr/bin/env python3
"""Bundle chapters and authored modules into their single-file packets (``coupling.py`` by default).

Chapters are concatenation fragments in one namespace, never imported standalone: the header chapter
owns the shebang, docstring, ``__future__``, imports and shared types/constants, and the bundler
reads an explicit ordered chapter list as bytes, refuses a top-level name two chapters both define,
and joins the chapters deterministically (no timestamp, no path, no host bytes). Consumers never run
this script; the packet they copy alone is the only coupling code that ships.

A module preset (``edit_check_pkg/``) instead authors real modules importing each other explicitly:
the bundler strips the imports the shared packet namespace makes redundant (see ``bundle``) and
joins the module bodies the same way, so the modules are the source of truth and the packet a
regenerated artifact. Run a module only through the packet, or as ``python -m <package>.<module>``
with the tools directory on ``sys.path``; running a module file directly fails its relative imports.

Run inside ``lib/tools``'s checkout:
python3 -B coupling_bundle.py           regenerate ``coupling.py`` from ``coupling_src/``
python3 -B coupling_bundle.py --check   exit 1 when the packet is stale against its chapters

``--src DIR``, ``--packet PATH`` and ``--chapters a,b,c`` bundle another packet the same way;
with no options the coupling packet above is the default, so its hook entry is unchanged.
"""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterable, Iterator, Sequence
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC_DIR = HERE / "coupling_src"
PACKET_PATH = HERE / "coupling.py"
CHAPTER_NAMES = (
    "header.pyfrag",
    "reader.pyfrag",
    "graph.pyfrag",
    "judged.pyfrag",
    "adapter.pyfrag",
    "cache.pyfrag",
    "entry.pyfrag",
)
IMPACT_CHAPTER_NAMES = (
    "header.pyfrag",
    "lines.pyfrag",
    "verdicts.pyfrag",
    "store.pyfrag",
    "tracing.pyfrag",
    "preflight.pyfrag",
    "entry.pyfrag",
)
EDIT_CHECK_MODULE_NAMES = (
    "header.py",
    "paths.py",
    "tools.py",
    "process.py",
    "argv.py",
    "scan.py",
    "moved.py",
    "entry.py",
)
# The known packets' source orders, by source directory name: an explicit --chapters overrides.
CHAPTER_PRESETS = {"coupling_src": CHAPTER_NAMES, "impact_src": IMPACT_CHAPTER_NAMES,
                   "edit_check_pkg": EDIT_CHECK_MODULE_NAMES}
# Presets whose sources are authored modules to import standalone, not chapters: bundling strips
# their redundant imports (see bundle) instead of concatenating them verbatim.
MODULE_PRESET_DIRS = frozenset({"edit_check_pkg"})


class BundleError(Exception):
    """Chapters that cannot form one packet: a duplicate top-level name, or no chapters at all."""


def _direct_names(node: ast.stmt) -> list[str]:
    """Names one simple statement defines at module level. Star imports define none here: the names
    they bring in are not tracked, so two star imports never read as duplicates of each other."""
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
        return [node.name]
    if isinstance(node, ast.Assign):
        return [child.id for target in node.targets for child in ast.walk(target) if isinstance(child, ast.Name)]
    if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
        return [node.target.id]
    if isinstance(node, ast.Import):
        return [alias.asname or alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        return [alias.asname or alias.name for alias in node.names if alias.name != "*"]
    return []


def _child_bodies(node: ast.stmt) -> Iterator[list[ast.stmt]]:
    """Statement lists nested directly in a compound statement: branches, loops, handlers, cases."""
    for field in ("body", "orelse", "finalbody"):
        if body := getattr(node, field, None):
            yield body
    for handler in getattr(node, "handlers", []):
        yield handler.body
    for case in getattr(node, "cases", []):
        yield case.body


def _all_names(stmts: Iterable[ast.stmt], out: set[str] | None = None) -> set[str]:
    """Every module-level name defined in `stmts`, recursing into compound bodies (if/try/loops/with)
    but never into function or class bodies, whose names are not packet-level definitions."""
    if out is None:
        out = set()
    for node in stmts:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            out.add(node.name)
            continue
        out.update(_direct_names(node))
        targets = [getattr(node, "target", None)] + [i.optional_vars for i in getattr(node, "items", [])]
        for target in targets:
            if target is not None:
                out.update(child.id for child in ast.walk(target) if isinstance(child, ast.Name))
        for body in _child_bodies(node):
            _all_names(body, out)
    return out


def _unconditional_duplicates(stmts: Iterable[ast.stmt]) -> list[str]:
    """Names defined twice in one unconditional sequence. Alternative branches (try/except fallback,
    if/else) may each define the same name once: branch names merge into the sequence afterwards."""
    seen: set[str] = set()
    duplicates: list[str] = []
    compound = (ast.If, ast.Try, ast.For, ast.AsyncFor, ast.While, ast.With, ast.AsyncWith,
                ast.Match, getattr(ast, "TryStar", ast.Try))
    for node in stmts:
        if isinstance(node, compound):
            for name in sorted(_all_names([node])):
                if name in seen:
                    duplicates.append(name)
                seen.add(name)
            continue
        for name in _direct_names(node):
            if name in seen:
                duplicates.append(name)
            seen.add(name)
    return duplicates


def _import_names(node: ast.stmt) -> list[str]:
    """Names one top-level import statement binds; a star import binds none here, as in _direct_names."""
    if isinstance(node, ast.Import):
        return [alias.asname or alias.name.split(".")[0] for alias in node.names]
    if isinstance(node, ast.ImportFrom):
        return [alias.asname or alias.name for alias in node.names if alias.name != "*"]
    return []


def _is_all_assignment(node: ast.stmt) -> bool:
    """Whether node is a top-level ``__all__`` assignment, plain or annotated."""
    if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
        return node.targets[0].id == "__all__"
    return isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "__all__"


def _is_intra_import(node: ast.stmt, package: str) -> bool:
    """Whether node imports from `package` itself, by relative or absolute spelling."""
    if isinstance(node, ast.ImportFrom):
        return node.level > 0 or node.module == package or (node.module or "").startswith(f"{package}.")
    return isinstance(node, ast.Import) and any(
        alias.name == package or alias.name.startswith(f"{package}.") for alias in node.names)


def _strip_module_imports(text: str, bound: set[str], package: str, first: bool, index: int) -> str:
    """`text` with the top-level imports the packet's shared namespace makes redundant removed.

    Import resolution, in module order: a ``__future__`` import after the first module, an
    intra-package import of a name an earlier module defines, and a plain import whose every bound
    name an earlier module already bound are stripped whole (their lines go, trailing comment and
    all, and leading blank lines a stripped head import leaves behind go with them). Everything else
    is kept verbatim, so a later module's new stdlib import still lands in the packet. Limits, each
    refused or kept rather than guessed: an intra-package import is stripped whole or not at all -
    no aliasing, no importing a submodule itself, and a name no earlier module defines is an error,
    which is what keeps the module graph acyclic in preset order; a plain import is stripped only
    when every name it binds is already bound, so split it per name to strip part of it; star
    imports are untracked, as for chapters. A top-level ``__all__`` assignment is stripped too: it
    declares a module's re-exports for standalone importers (the header's shared imports among
    them), while the packet is a program reached by running it, never by star import. In module
    form a from-import binds the object, so a patch point lives in the importing module's
    namespace, where the packet's shared globals are the patch surface copied-alone consumers
    test against.
    """
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return text  # bundle() names the parse error with its chapter index
    strip: set[int] = set()
    for node in tree.body:
        if (span := _module_strip_span(node, bound, package, first, index)) is not None:
            strip.update(span)
    if not strip:
        return text
    kept = [line for number, line in enumerate(text.splitlines(keepends=True), 1) if number not in strip]
    stripped = "".join(kept)
    return stripped.lstrip("\n") if 1 in strip else stripped


def _module_strip_span(node: ast.stmt, bound: set[str], package: str, first: bool, index: int) -> range | None:
    """The lines of `node` module-mode bundling strips, or None to keep the statement verbatim.

    An intra-package import of a name no earlier module defines raises instead of returning a
    span: keeping it would emit a relative import into the single-file packet.
    """
    span = range(node.lineno, (node.end_lineno or node.lineno) + 1)
    if _is_all_assignment(node):
        return span
    if not isinstance(node, (ast.Import, ast.ImportFrom)):
        return None
    if isinstance(node, ast.ImportFrom) and node.module == "__future__":
        return None if first else span
    names = _import_names(node)
    if _is_intra_import(node, package):
        missing = [name for name in names if name not in bound]
        if missing:
            raise BundleError(f"module {index} imports {missing[0]!r} from {package!r}, "
                              "which no earlier module defines: module order must stay acyclic")
        return span
    return span if names and all(name in bound for name in names) else None


def bundle(chapters: Iterable[bytes | str], packet_name: str = "coupling.py", *,
           module_package: str | None = None) -> bytes:
    """The packet bytes for `chapters`, in order, without writing anything.

    Pure and deterministic: each chapter keeps its own bytes apart from trailing newlines, chapters
    join with two blank lines, and the packet ends with one newline. A top-level name defined by two
    chapters is an error naming the duplicate, never silent last-wins. With `module_package` the
    sources are authored modules and `_strip_module_imports` resolves their imports against the
    names earlier modules bound, in the given order.
    """
    chunks: list[bytes] = []
    seen: dict[str, int] = {}
    for index, chapter in enumerate(chapters):
        chunk = chapter.encode() if isinstance(chapter, str) else bytes(chapter)
        if module_package is not None:
            try:
                text = _strip_module_imports(chunk.decode(), set(seen), module_package, index == 0, index)
            except UnicodeDecodeError as exc:
                raise BundleError(f"chapter {index} does not parse: {exc}") from exc
            chunk = text.encode()
        try:
            tree = ast.parse(chunk.decode())
        except (SyntaxError, UnicodeDecodeError) as exc:
            raise BundleError(f"chapter {index} does not parse: {exc}") from exc
        repeated = _unconditional_duplicates(tree.body)
        if repeated:
            raise BundleError(f"duplicate top-level definition {repeated[0]!r} in chapter {index}")
        for name in sorted(_all_names(tree.body)):
            if name in seen:
                raise BundleError(f"duplicate top-level definition {name!r} in chapters {seen[name]} and {index}")
            seen[name] = index
        chunks.append(chunk)
    if not chunks:
        raise BundleError("no chapters to bundle")
    bundled = b"\n\n\n".join(chunk.rstrip(b"\n") for chunk in chunks) + b"\n"
    try:
        compile(bundled, packet_name, "exec")
    except SyntaxError as exc:
        raise BundleError(f"bundled packet does not compile: {exc}") from exc
    return bundled


def _read_bytes(path: Path) -> bytes:
    """A file's bytes read with ``newline=""``: no host translation, then encoded back unchanged."""
    try:
        with path.open(encoding="utf-8", newline="") as handle:
            return handle.read().encode()
    except UnicodeDecodeError as exc:
        raise BundleError(f"{path.name}: not valid UTF-8: {exc}") from exc


def _write_bytes(path: Path, data: bytes) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        handle.write(data.decode())


def read_chapters(src_dir: Path = SRC_DIR, names: Sequence[str] = CHAPTER_NAMES) -> list[bytes]:
    """Each chapter's bytes, in the bundler's fixed order."""
    return [_read_bytes(src_dir / name) for name in names]


def _chapter_names(src_dir: Path, explicit: str | None) -> tuple[str, ...]:
    """The chapter order for `src_dir`: `--chapters` when given, else the known packet's preset
    for that directory name. Explicit names take `.pyfrag` in a chapter directory and `.py` in a
    module preset directory, the suffix each preset's files carry."""
    if explicit is not None:
        suffix = ".py" if src_dir.name in MODULE_PRESET_DIRS else ".pyfrag"
        return tuple(name.strip() if name.strip().endswith(suffix) else f"{name.strip()}{suffix}"
                     for name in explicit.split(",") if name.strip())
    if preset := CHAPTER_PRESETS.get(src_dir.name):
        return preset
    # No silent alphabetical fallback: a renamed copy of a known chapter set would bundle in the
    # wrong order (header/entry aside, middle order is load-bearing), so unknown dirs must say.
    raise BundleError(f"unknown chapter directory {src_dir.name}: pass --chapters explicitly")


def _taken_value(argv: list[str], index: int, seen: set[str]) -> tuple[str, str, int] | None:
    """One `--option value` / `--option=value` pair taken at `index`, recorded in `seen`; None on a
    missing, empty, flag-like or duplicate option."""
    option, separator, value = argv[index].partition("=")
    if option in seen:
        return None
    seen.add(option)
    if not separator:
        index += 1
        if index >= len(argv):
            return None
        value = argv[index]
    if not value or value.startswith("-"):
        return None
    return option, value, index


def _parse(argv: list[str]) -> tuple[bool, Path, Path, str | None] | None:
    """`--check` plus optional `--src`/`--packet`/`--chapters` (space or `=` form); None on any other shape,
    with the coupling paths as defaults so a plain `--check` is the original invocation."""
    check, src_dir, packet, chapters = False, SRC_DIR, PACKET_PATH, None
    seen: set[str] = set()
    index = 0
    while index < len(argv):
        arg = argv[index]
        if arg == "--check" and not check:
            check = True
        elif arg in ("--src", "--packet", "--chapters") or any(arg.startswith(f"{opt}=") for opt in ("--src", "--packet", "--chapters")):
            taken = _taken_value(argv, index, seen)
            if taken is None:
                return None
            option, value, index = taken
            if option == "--src":
                src_dir = Path(value)
            elif option == "--packet":
                packet = Path(value)
            else:
                chapters = value
        else:
            return None
        index += 1
    # A non-default source must name its packet: defaulting it would silently overwrite coupling.py.
    if src_dir != SRC_DIR and "--packet" not in seen:
        return None
    return check, src_dir, packet, chapters


def main(argv: list[str]) -> int:
    """Regenerate the packet, or with ``--check`` only report whether it is stale."""
    parsed = _parse(argv)
    if parsed is None:
        print("coupling_bundle: usage: coupling_bundle.py [--check] [--src DIR] [--packet PATH] "
              "[--chapters a,b,c]", file=sys.stderr)
        return 2
    check, src_dir, packet, chapters_arg = parsed
    module_package = src_dir.name if src_dir.name in MODULE_PRESET_DIRS else None
    try:
        names = _chapter_names(src_dir, chapters_arg)
        bundled = bundle(read_chapters(src_dir, names), packet_name=packet.name, module_package=module_package)
    except (BundleError, OSError) as exc:
        print(f"coupling_bundle: {exc}", file=sys.stderr)
        return 1
    if check:
        try:
            current = _read_bytes(packet)
        except (OSError, BundleError):
            current = None
        if current != bundled:
            if src_dir == SRC_DIR and packet == PACKET_PATH and chapters_arg is None:
                print("coupling_bundle: coupling.py is stale against its chapters; "
                      "regenerate it with python3 -B lib/tools/coupling_bundle.py", file=sys.stderr)
            else:
                chapters = f" --chapters {chapters_arg}" if chapters_arg is not None else ""
                source = "modules" if module_package else "chapters"
                print(f"coupling_bundle: {packet.name} is stale against its {source}; "
                      f"regenerate it with python3 -B lib/tools/coupling_bundle.py "
                      f"--src {src_dir} --packet {packet}{chapters}", file=sys.stderr)
            return 1
        return 0
    _write_bytes(packet, bundled)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
