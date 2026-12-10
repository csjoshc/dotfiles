#!/usr/bin/env python3
"""Bundle the coupling chapter fragments into the single-file packet at ``coupling.py``.

Chapters are concatenation fragments in one namespace, never imported standalone: the header chapter
owns the shebang, docstring, ``__future__``, imports and shared types/constants, and the bundler
reads an explicit ordered chapter list as bytes, refuses a top-level name two chapters both define,
and joins the chapters deterministically (no timestamp, no path, no host bytes). Consumers never run
this script; the packet they copy alone is the only coupling code that ships.

Run inside ``lib/tools``'s checkout:
python3 -B coupling_bundle.py           regenerate ``coupling.py`` from ``coupling_src/``
python3 -B coupling_bundle.py --check   exit 1 when the packet is stale against its chapters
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


def bundle(chapters: Iterable[bytes | str]) -> bytes:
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
        compile(bundled, "coupling.py", "exec")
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


def main(argv: list[str]) -> int:
    """Regenerate the packet, or with ``--check`` only report whether it is stale."""
    check = argv == ["--check"]
    if argv and not check:
        print("coupling_bundle: usage: coupling_bundle.py [--check]", file=sys.stderr)
        return 2
    try:
        bundled = bundle(read_chapters())
    except (BundleError, OSError) as exc:
        print(f"coupling_bundle: {exc}", file=sys.stderr)
        return 1
    if check:
        try:
            current = _read_bytes(PACKET_PATH)
        except (OSError, BundleError):
            current = None
        if current != bundled:
            print("coupling_bundle: coupling.py is stale against its chapters; "
                  "regenerate it with python3 -B lib/tools/coupling_bundle.py", file=sys.stderr)
            return 1
        return 0
    _write_bytes(PACKET_PATH, bundled)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
