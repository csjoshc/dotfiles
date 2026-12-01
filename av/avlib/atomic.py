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


def drop(name: str | Path, folder: int | None = None) -> None:
    """Remove a temporary file, if it is there; with `folder`, the directory it was made in held open, the
    entry of its base name there, so one whose directory was renamed meanwhile is still found. Whatever stops
    the removal must not hide why the write failed."""
    with contextlib.suppress(OSError):
        if folder is None:
            os.unlink(name)
        else:
            os.unlink(os.path.basename(name), dir_fd=folder)
