"""The thoughts file of a note: where it is, reading it, and writing it whole under one lock a note.

The file is JSON beside the note, and only the av server writes it. This module does not know what
a thought is: what may be stored is the caller's to say, through the `change` it hands `write`.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib.riddle import checks

# One lock a thoughts file, by the file's resolved path: what is written is what is locked.
# A thread lock is enough: the av server is the one process that writes the file.
_LOCKS: dict[Path, threading.Lock] = {}
_MAKING = threading.Lock()  # held only while a file's lock is looked up or made


def _lock(file: Path) -> threading.Lock:
    with _MAKING:
        return _LOCKS.setdefault(file.resolve(), threading.Lock())


def path(note: Path) -> Path:
    """`plan.md` has `plan.md.riddle.json` beside it: the whole name, so `plan.txt` has a file of its own."""
    return note.with_name(f"{note.name}.riddle.json")


def read(note: Path) -> tuple[Any, str]:
    """The stored JSON and its revision: the SHA-256 of the file's bytes, in hex. (None, "") with no file."""
    file = path(note)
    try:
        raw = file.read_bytes()
    except FileNotFoundError:
        return None, ""
    try:
        return json.loads(raw), hashlib.sha256(raw).hexdigest()
    except (ValueError, RecursionError) as err:
        # Bytes that are not text raise a ValueError too; JSON nested deeper than the parser goes, a RecursionError.
        raise checks.Refused(f"{file.name} is not a file av wrote ({err}): move it aside") from err


def write(note: Path, change: Callable[[Any], Any], rev: str | None = None) -> tuple[Any, str]:
    """One change, whole or not at all: `change` is handed what is stored (None with no file) and
    what it answers is stored. Answers what is stored and its revision.

    With `rev`, a file that is not at that revision is refused: a page's press is on what the
    owner saw. The note's lock is held from the read to the write, so `change` must not write
    the same note.
    """
    file = path(note)
    with _lock(file):
        stored, at = read(note)
        if rev is not None and rev != at:
            raise checks.Refused("the thoughts changed since the page read them")
        answer = change(stored)
        new = (json.dumps(answer, indent=1, ensure_ascii=False, allow_nan=False) + "\n").encode()
        now = hashlib.sha256(new).hexdigest()
        # The bytes decide, not `answer == stored`: a change may edit what it was handed.
        if now != at:
            # A reader sees the old file or the new one. The part is a dot-file: av neither
            # serves nor watches one, so no page sees it.
            fd, part = tempfile.mkstemp(prefix=".riddle-", dir=file.parent)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(new)
                os.replace(part, file)
            finally:
                Path(part).unlink(missing_ok=True)
        return answer, now
