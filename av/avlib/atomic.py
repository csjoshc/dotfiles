"""A file written whole: a reader of its path sees the old bytes or the new ones, never part of them.

The one way av writes a file another thread or process may read meanwhile. Each write stages its bytes
in a temporary file of its own beside the target and renames it over: a shared temporary name (`.tmp`)
let one writer swap another's half-written file away, as two board writers once did. The temporary
file is a dot-file, which av neither serves nor watches, so no page sees it.
"""

from __future__ import annotations

import contextlib
import os
import tempfile
from collections.abc import Callable
from pathlib import Path


def staged(target: Path, data: bytes | str, mode: int = 0o600) -> Path:
    """A temporary file beside `target` holding `data` with `mode`, for the caller to rename or link
    over it; one that fails is removed. Text is written as UTF-8."""
    handle, name = tempfile.mkstemp(prefix=f".{target.name}.", suffix=".av-tmp", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as out:
            out.write(data.encode() if isinstance(data, str) else data)
            os.fchmod(handle, mode)
    except BaseException:
        drop(name)
        raise
    return Path(name)


def write(path: Path, data: bytes | str, mode: int = 0o600) -> None:
    """Put `data` at `path` whole, with `mode`. What refuses the write is raised, its temporary file gone."""
    part = staged(path, data, mode)
    try:
        os.replace(part, path)
    except BaseException:
        drop(part)
        raise


def _valid_text(path: Path, valid: Callable[[str], bool]) -> str:
    """The stripped text `path` holds when `valid` accepts it, else ""."""
    try:
        held = path.read_text().strip()
    except (OSError, ValueError):
        return ""
    return held if valid(held) else ""


def create(path: Path, data: str | Callable[[], str], valid: Callable[[str], bool], mode: int = 0o600) -> str:
    """Return the valid text `path` holds, else create it atomically with `data` and `mode`.
    Uses `os.link` so two concurrent first callers agree on the first winner; replaces an existing
    file only when its contents fail `valid`. Returns the stripped text read back from `path` (or ""
    if `path` still holds no valid value)."""
    if held := _valid_text(path, valid):
        return held
    made = data() if callable(data) else data
    part = staged(path, made, mode)
    try:
        os.link(part, path)
    except FileExistsError:
        if not _valid_text(path, valid):
            os.replace(part, path)
    finally:
        drop(part)
    return _valid_text(path, valid)


def drop(name: str | Path, folder: int | None = None) -> None:
    """Remove a temporary file, if it is there; with `folder`, the directory it was made in held open, the
    entry of its base name there, so one whose directory was renamed meanwhile is still found. Whatever stops
    the removal must not hide why the write failed."""
    with contextlib.suppress(OSError):
        if folder is None:
            os.unlink(name)
        else:
            os.unlink(os.path.basename(name), dir_fd=folder)
