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
from collections.abc import Iterable, Sequence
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


def _top_level_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                names.update(child.id for child in ast.walk(target) if isinstance(child, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Import):
            names.update(alias.asname or alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            names.update(alias.asname or alias.name for alias in node.names)
    return names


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
        for name in sorted(_top_level_names(tree)):
            if name in seen and seen[name] != index:
                raise BundleError(f"duplicate top-level definition {name!r} in chapters {seen[name]} and {index}")
            seen[name] = index
        chunks.append(chunk)
    if not chunks:
        raise BundleError("no chapters to bundle")
    return b"\n\n\n".join(chunk.rstrip(b"\n") for chunk in chunks) + b"\n"


def _read_bytes(path: Path) -> bytes:
    """A file's bytes read with ``newline=""``: no host translation, then encoded back unchanged."""
    with path.open(encoding="utf-8", newline="") as handle:
        return handle.read().encode()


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
        except OSError:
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
