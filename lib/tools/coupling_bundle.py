#!/usr/bin/env python3
"""Bundle chapter fragments into their single-file packets (``coupling.py`` by default).

Chapters are concatenation fragments in one namespace, never imported standalone: the header chapter
owns the shebang, docstring, ``__future__``, imports and shared types/constants, and the bundler
reads an explicit ordered chapter list as bytes, refuses a top-level name two chapters both define,
and joins the chapters deterministically (no timestamp, no path, no host bytes). Consumers never run
this script; the packet they copy alone is the only coupling code that ships.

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
EDIT_CHECK_CHAPTER_NAMES = (
    "header.pyfrag",
    "paths.pyfrag",
    "tools.pyfrag",
    "process.pyfrag",
    "argv.pyfrag",
    "scan.pyfrag",
    "moved.pyfrag",
    "entry.pyfrag",
)
# The known packets' chapter orders, by source directory name: an explicit --chapters overrides.
CHAPTER_PRESETS = {"coupling_src": CHAPTER_NAMES, "impact_src": IMPACT_CHAPTER_NAMES,
                   "edit_check_src": EDIT_CHECK_CHAPTER_NAMES}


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


def bundle(chapters: Iterable[bytes | str], packet_name: str = "coupling.py") -> bytes:
    """The packet bytes for `chapters`, in order, without writing anything.

    Pure and deterministic: each chapter keeps its own bytes apart from trailing newlines, chapters
    join with two blank lines, and the packet ends with one newline. A top-level name defined by two
    chapters is an error naming the duplicate, never silent last-wins.
    """
    chunks: list[bytes] = []
    seen: dict[str, int] = {}
    for index, chapter in enumerate(chapters):
        chunk = chapter.encode() if isinstance(chapter, str) else bytes(chapter)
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
    for that directory name, else the directory's fragments with header first and entry last."""
    if explicit is not None:
        return tuple(name.strip() if name.strip().endswith(".pyfrag") else f"{name.strip()}.pyfrag"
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
    try:
        names = _chapter_names(src_dir, chapters_arg)
        bundled = bundle(read_chapters(src_dir, names), packet_name=packet.name)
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
                print(f"coupling_bundle: {packet.name} is stale against its chapters; "
                      f"regenerate it with python3 -B lib/tools/coupling_bundle.py "
                      f"--src {src_dir} --packet {packet}{chapters}", file=sys.stderr)
            return 1
        return 0
    _write_bytes(packet, bundled)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
