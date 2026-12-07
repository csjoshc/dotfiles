"""The thoughts file of a note: where it is, reading it, and writing it whole under one lock a note.

The file is JSON beside the note, and only the av server writes it. This module does not know what
a thought is: what may be stored is the caller's to say, through the `change` it hands `write`.
"""

from __future__ import annotations

import fcntl
import hashlib
import json
import os
import threading
import unicodedata
import weakref
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avlib import atomic
from avlib.riddle import checks


# One lock a thoughts file, by what a volume takes for one file, not by how its path is spelled:
# the folder's device and inode, and the file's name folded for case and for Unicode form. A volume
# that ignores case has `plan.md` and `Plan.md` for one file, and a resolved path keeps them two.
# On a volume that tells case apart, two files whose names differ only by case share a lock, which
# costs a wait and nothing else.
# It keeps the threads of one process apart, and one process is not every writer: a server whose
# code changed serves until the next one says it serves (avlib/restart.py), so two av processes
# may write one note. A write holds the lock on the note's folder too, which they share.
class _NoteLock:
    """A thoughts file's lock, held weakly by `_LOCKS`: a long run writes many notes, and an idle one leaves
    the map. A write keeps the holder on its stack while it holds the lock."""

    __slots__ = ("lock", "__weakref__")

    def __init__(self) -> None:
        self.lock = threading.RLock()

    def __enter__(self) -> None:
        self.lock.acquire()

    def __exit__(self, *exc: object) -> None:
        self.lock.release()


_LOCKS: weakref.WeakValueDictionary[tuple[int, int, str], _NoteLock] = weakref.WeakValueDictionary()
_MAKING = threading.Lock()  # held only while a lock is looked up or made


def folded(name: str) -> str:
    """A name as a volume that ignores case and Unicode form compares it. Unicode's match without
    case: one form, the case folded, and the form again, since folding takes a few letters out of it."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", name).casefold())


def _locks(file: Path) -> tuple[_NoteLock, _Folder]:
    folder = os.stat(file.parent)  # with no folder this raises, as taking the folder's lock would
    name = folded(file.name)
    with _MAKING:
        key = folder.st_dev, folder.st_ino
        return _LOCKS.setdefault((*key, name), _NoteLock()), _FOLDERS.setdefault(key, _Folder())


@contextmanager
def transaction(note: Path) -> Iterator[None]:
    """Order a note write with the page event or delivery published for it.

    Store writes take this lock too, so callers can keep the event that follows a write ordered
    without learning the lock implementation. Nested writes in the same thread are supported.
    """
    with _locks(path(note))[0]:
        yield


class _Folder:
    """The lock two processes share: an exclusive flock on a note's folder, which needs no file made
    for it. The thoughts file would not do: every write puts a new file under its name.

    This process holds it once for all the writes it has under way in the folder, since flock keeps
    two descriptors of one process apart as well: with a descriptor a write, two notes of one folder
    would wait on each other. So between processes a note is one lock however its name is spelled,
    as it is between threads (`_locks`).
    """

    def __init__(self) -> None:
        self.gate = threading.Lock()  # held while `writes` changes, and while the first write waits for the flock
        self.writes = 0  # the writes of this process that are between their read and their replace
        self.held = -1  # the folder's descriptor, open while `writes` is not 0


_FOLDERS: weakref.WeakValueDictionary[tuple[int, int], _Folder] = weakref.WeakValueDictionary()

# The note whose `change` this thread is running, if any: a write from inside one is refused (`write`).
_CHANGING = threading.local()


@contextmanager
def _folder_lock(folder: Path, mine: _Folder) -> Iterator[None]:
    """Around one write: no other process writes in `folder` meanwhile, however the write ends."""
    with mine.gate:
        if not mine.writes:
            mine.held = os.open(folder, os.O_RDONLY)
            try:
                fcntl.flock(mine.held, fcntl.LOCK_EX)
            except BaseException:
                os.close(mine.held)
                raise
        mine.writes += 1
    try:
        yield
    finally:
        with mine.gate:
            mine.writes -= 1
            if not mine.writes:
                os.close(mine.held)  # which lets go of the lock


def path(note: Path) -> Path:
    """`plan.md` has `plan.md.riddle.json` beside it: the whole name, so `plan.txt` has a file of its own."""
    return note.with_name(f"{note.name}.riddle.json")


@contextmanager
def locked(note: Path) -> Iterator[None]:
    """The note's lock and its folder's, held together as a write holds them.

    A caller that reads the thoughts file and replaces it as one step needs both: the first keeps
    this process's threads apart, the second every other process. Both are reentrant here, so a
    `write` inside is a nested write, not a deadlock.
    """
    file = path(note)
    lock, folder = _locks(file)
    with lock, _folder_lock(file.parent, folder):
        yield


def set_aside(note: Path) -> Path | None:
    """Move the thoughts file beside itself under a backup name, and answer that path, or None.

    The backup keeps the whole name and a UTC time, so a second one of the same second is told
    apart. It is done under `locked`, so no other process writes or makes a backup meanwhile: the
    name is chosen and taken in one step.
    """
    file = path(note)
    with locked(note):
        try:
            file.stat()
        except FileNotFoundError:
            return None
        stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup = file.with_name(f"{file.name}.{stamp}.backup")
        number = 1
        while backup.exists():
            backup = file.with_name(f"{file.name}.{stamp}-{number}.backup")
            number += 1
        os.replace(file, backup)
        return backup


def _foreign(file: Path, why: object) -> checks.Refused:
    return checks.Refused(f"{file.name} is not a file av wrote ({why}): move it aside", checks.FOREIGN)


def read(note: Path) -> tuple[Any, str]:
    """The stored JSON and its revision: the SHA-256 of the file's bytes, in hex. (None, "") with no file.

    None always means there is no file: one that holds null is refused as a file av did not write.
    """
    file = path(note)
    try:
        raw = file.read_bytes()
    except FileNotFoundError:
        return None, ""
    try:
        stored = json.loads(raw)
    except (ValueError, RecursionError) as err:
        # Bytes that are not text raise a ValueError too; JSON nested deeper than the parser goes, a RecursionError.
        raise _foreign(file, err) from err
    if stored is None:
        raise _foreign(file, "a thoughts file must be an object")
    return stored, hashlib.sha256(raw).hexdigest()


def revision(note: Path) -> str:
    """The thoughts file's revision as `read` answers it, without reading what it holds: "" with no file."""
    try:
        raw = path(note).read_bytes()
    except FileNotFoundError:
        return ""
    return hashlib.sha256(raw).hexdigest()


def write(note: Path, change: Callable[[Any], Any], rev: str | None = None) -> tuple[Any, str]:
    """One change, whole or not at all: `change` is handed what is stored, or None, which always
    means there is no file, and what it answers is stored. Answers what is stored and its revision.

    With `rev`, a file that is not at that revision is refused: a page's press is on what the
    owner saw. A `change` that answers None is the caller's mistake, a TypeError, and nothing is
    written: stored, it would be a file the next read refuses.

    The note's lock and its folder's are held from the read to the write, so `change` must not
    write any note through this module: a concurrent process can hold the folder the nested
    write needs while it waits for this folder. A write from inside a `change` on its thread
    raises RuntimeError before it takes a lock, and the outer write then fails the same way.

    A write that puts a file in place leaves it its owner's alone to read and write (0600),
    whatever mode a file of that name had. One that changes nothing writes nothing, and the file
    keeps its mode.
    """
    file = path(note)
    changing = getattr(_CHANGING, "file", None)
    if changing is not None:
        raise RuntimeError(f"the change for {changing.name} wrote {file.name}: a change must not write a note")
    # The folder's lock inside the note's: a write that waits for a thread of its own process
    # holds nothing another process waits for.
    lock, folder = _locks(file)
    with lock, _folder_lock(file.parent, folder):
        stored, at = read(note)
        if rev is not None and rev != at:
            raise checks.Refused("the thoughts changed since the page read them", checks.STALE)
        _CHANGING.file = file
        try:
            answer = change(stored)
        finally:
            _CHANGING.file = None
        if answer is None:
            raise TypeError("a change must answer what to store, and None says there is no file")
        new = (json.dumps(answer, indent=1, ensure_ascii=False, allow_nan=False) + "\n").encode()
        now = hashlib.sha256(new).hexdigest()
        # The bytes decide, not `answer == stored`: a change may edit what it was handed.
        if now != at:
            atomic.write(file, new)
        return answer, now
