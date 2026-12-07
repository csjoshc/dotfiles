"""Reads a doc for editing and writes one block of it: the one module that writes a file a page shows.

A save is checked against what the page saw: it carries the revision the page drew, and a block is written
where its old text stands, and nowhere when that cannot be told. In a file that changed since the page drew
it, text that already stands at its lines, or around its old text where that is found, is this save, landed
before, and nothing is written: the file's final line ending counts there as a blank last line. No lines are
removed from such a file, where an identical block may have moved up into their place.

With no other writer, a save sent again writes nothing. With another writer, before the first send or between
two sends, the cases above make the common shapes land once. Beyond them no promise is made, because the file
is the only state.

A refused save changes nothing on disk. The path is checked to name a regular file and to be its own real
path before it is read and again right before the rename, and the rename replaces the path itself, so what a
link at the path names is never written. Before the first write of a file in a server run its bytes are
copied under the state directory, and never through a link there.

The module knows no page and no route: `path` is a file's canonical path. A line ends at CRLF, at a lone CR
or at LF alone, as cmark-gfm counts lines. A block's text is its lines joined by LF.
"""

from __future__ import annotations

import codecs
import contextlib
import errno
import hashlib
import os
import re
import stat
import threading
import weakref
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import atomic, core

# CRLF first: it ends in LF too.
_ENDS = (b"\r\n", b"\n", b"\r")
_SPAN = re.compile(r"([1-9][0-9]*)(?:-([1-9][0-9]*))?")
_REV = re.compile(r"[0-9a-fA-F]{64}")
_COPY = re.compile(r"[0-9a-f]{16}-.+", re.DOTALL)

# Held for a moment: to find a path's lock, and to change what stands under backups/, so that a sweep
# cannot delete a copy a save has just put at its name.
_GUARD = threading.Lock()


class _PathLock:
    """A path's lock, held weakly by `_LOCKS`: a long run saves many paths, and an idle one leaves the map.
    A save keeps the holder on its stack while it holds the lock, so the entry cannot go under it."""

    __slots__ = ("lock", "__weakref__")

    def __init__(self) -> None:
        self.lock = threading.Lock()

    def __enter__(self) -> None:
        self.lock.acquire()

    def __exit__(self, *exc: object) -> None:
        self.lock.release()


_LOCKS: weakref.WeakValueDictionary[Path, _PathLock] = weakref.WeakValueDictionary()
# The names of the copies this server run has made and no sweep has deleted since: a new process, or a reload
# of this module, starts with none. A name and not the doc's path, so the sweep can take one back.
_COPIED: set[str] = set()


class _Gone(Exception):
    """Nothing is at the path."""


class _Link(Exception):
    """The path fails the check of the path: it is a link or a folder now, or lies under a folder that is a link."""


class _Unreadable(Exception):
    """The file, or a directory above it, gives no permission to read it."""


@dataclass(frozen=True)
class _File:
    """A file split into its lines and their endings, as `_parts` reads them."""

    bare: list[bytes]
    ends: list[bytes]


@dataclass(frozen=True)
class _Edit:
    """One save as `put_block` parsed it: the lines it names, its old text and its new text."""

    first: int
    last: int
    was: list[bytes]
    text: list[bytes]


def read(path: Path) -> dict[str, Any]:
    """A doc as its page takes it, all from one read: `text` with LF line ends and no byte-order mark, `rev`
    (the SHA-256 of the bytes the text came from), `editable`, and `why` when it is not. A path that is gone,
    that fails the check of the path, or that gives no permission to read it, is answered with no text and
    no revision, never raised for."""
    try:
        data, _ = _load(path)
        why = "read-only on disk" if _read_only(path) else ""
    except _Gone:
        return {"text": None, "rev": "", "editable": False, "why": "gone from disk"}
    except _Link:
        return {"text": None, "rev": "", "editable": False, "why": "a link or a folder now"}
    except _Unreadable:
        return {"text": None, "rev": "", "editable": False, "why": "read-only on disk"}
    rev = hashlib.sha256(data).hexdigest()
    text = _decoded(data)
    if text is None:
        return {"text": None, "rev": rev, "editable": False, "why": "not UTF-8"}
    return {"text": text.replace("\r\n", "\n").replace("\r", "\n"), "rev": rev, "editable": not why, "why": why}


def put_block(path: Path, lines: str, was: str, text: str, rev: str) -> dict[str, Any]:
    """Put `text` where a block's old text `was` stands. `lines` is "<n>" or "<n>-<m>", the block's first and
    last line counted from 1; an empty `was` with one line number adds `text` before that line; empty `text`
    removes the lines. `rev` is the revision of the file as the page drew it: a file that still has it is
    what the page showed, and one that has another changed since, by this save landing earlier or by
    another writer, and no lines are removed from it. Answers {"ok": True, "lines", "rev"}, where `lines`
    names the lines the text now stands on, or {"ok": False, "changed", "said"}: a refusal, which changes
    nothing on disk. Raises ValueError for `lines` of any other shape, and for a `rev` that is not 64 hex
    digits."""
    first, last = _span(lines)
    drawn = _drawn(rev)
    edit = _Edit(first, last, _lines(was), _lines(text))
    with _lock(path):
        try:
            return _save(path, edit, drawn)
        except _Gone:
            return _refused(f"{path.name} is gone from disk")
        except _Link:
            return _refused(f"{path.name} is now a link or a folder")
        except _Unreadable:
            return _refused("read-only on disk")
        except _ChangedDuringSave:
            return _refused("the file changed while saving", changed=True)
        except OSError as error:
            return _refused(f"{path.name} could not be written: {error.strerror or error}")


def sweep_copies(before: float) -> int:
    """Delete each copy whose modification time is older than `before`, a time in seconds since the epoch,
    and answer how many went. Only a name of a copy's shape is deleted, only in a directory that is no link,
    and nothing is raised: the caller sweeps every hour, whether or not a save ever made the directory."""
    try:
        copies = _copies()
        if not stat.S_ISDIR(os.lstat(copies).st_mode):
            return 0
        with os.scandir(copies) as found:
            listed = list(found)
    except OSError:
        return 0
    return sum(_swept(copy, before) for copy in listed)


def _swept(copy: os.DirEntry[str], before: float) -> bool:
    if not _COPY.fullmatch(copy.name):
        return False
    # Under the guard, the time read and the file deleted are one file's: a save may put a new copy at this
    # name.
    with _GUARD, contextlib.suppress(OSError):
        if copy.is_file(follow_symlinks=False) and copy.stat(follow_symlinks=False).st_mtime < before:
            os.unlink(copy.path)
            _COPIED.discard(copy.name)  # the next save of that file in this run keeps a copy again
            return True
    return False


def _span(lines: str) -> tuple[int, int]:
    """The first and last line that "<n>" or "<n>-<m>" names, counted from 1, as the page writes them."""
    found = _SPAN.fullmatch(lines)
    if not found:
        raise ValueError(f"lines names no span: {lines!r}")
    first, last = int(found[1]), int(found[2] or found[1])
    if last < first:
        raise ValueError(f"lines ends before it starts: {lines!r}")
    return first, last


def _drawn(rev: str) -> str:
    """A revision as `read` answers it: 64 hex digits, here in lower case."""
    if not _REV.fullmatch(rev):
        raise ValueError(f"rev is not 64 hex digits: {rev!r}")
    return rev.lower()


def _lines(text: str) -> list[bytes]:
    """The lines of a block's text: "a\\nb" is two, a final LF is one more that is blank, and "" is none."""
    if "\r" in text or text.startswith("\ufeff"):
        raise ValueError("block text must use LF line endings and cannot start with U+FEFF")
    return text.encode().split(b"\n") if text else []


def _lock(path: Path) -> _PathLock:
    """The one lock of a path, held for a save's read, check and write; forgotten once no save holds it."""
    with _GUARD:
        found = _LOCKS.get(path)
        if found is None:
            found = _LOCKS[path] = _PathLock()
        return found


def _refused(said: str, changed: bool = False) -> dict[str, Any]:
    return {"ok": False, "changed": changed, "said": said}


def _save(path: Path, edit: _Edit, drawn: str) -> dict[str, Any]:
    """A save, under the lock of its path. Raises what the path has become (_Gone, _Link, _Unreadable), or
    the OSError of a write the system refused."""
    data, mode = _load(path)
    if _decoded(data) is None:
        return _refused("not UTF-8")
    if _read_only(path):
        return _refused("read-only on disk")
    body = data.removeprefix(codecs.BOM_UTF8)
    file = _File(*_parts(body))
    place = _place(file, edit, fresh=hashlib.sha256(data).hexdigest() == drawn)
    if place is None:
        return _refused("the lines changed on disk", changed=True)
    at, count = place
    after = data[: len(data) - len(body)] + _spliced(file.bare, file.ends, at, count, edit.text)
    if after != data:
        _write(path, data, after, mode)
    return {"ok": True, "lines": _name(at + 1, len(edit.text)), "rev": hashlib.sha256(after).hexdigest()}


def _check(path: Path) -> None:
    """The check of the path: it names a regular file and is its own real path. Each half is needed: a link to
    itself is its own real path, and a file under a directory that is now a link is a regular file."""
    try:
        found = os.lstat(path)
    except OSError as error:
        raise _told(error) from None
    if not stat.S_ISREG(found.st_mode) or os.path.realpath(path) != os.fspath(path):
        raise _Link


def _told(error: OSError) -> Exception:
    """What the system's refusal to look at a path, or to open it, says of the path."""
    if isinstance(error, (FileNotFoundError, NotADirectoryError)):
        return _Gone()
    if error.errno == errno.ELOOP:  # a link where no link is followed, or a directory above that links to itself
        return _Link()
    if isinstance(error, PermissionError):
        return _Unreadable()
    return error


def _load(path: Path) -> tuple[bytes, int]:
    """The file's bytes and its mode, from one open file, read only while the path passes the check of the
    path. The file is opened with no link followed and judged by its descriptor, so a link put at the path
    after the check is not read through; the check after the read does the same for a directory above."""
    _check(path)
    try:
        # O_NONBLOCK: a pipe put at the path must not hold the read.
        opened = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError as error:
        raise _told(error) from None
    try:
        found = os.fstat(opened)
        if not stat.S_ISREG(found.st_mode):
            raise _Link
        with open(opened, "rb", closefd=False) as file:
            data = file.read()
    finally:
        os.close(opened)
    _check(path)
    return data, stat.S_IMODE(found.st_mode)


def _decoded(data: bytes) -> str | None:
    """A file's text without its byte-order mark, or None for bytes that are not UTF-8."""
    try:
        return data.removeprefix(codecs.BOM_UTF8).decode()
    except UnicodeDecodeError:
        return None


def _read_only(path: Path) -> bool:
    """Whether the file or its directory gives no permission to write. The file's own permission too: a rename
    replaces a file without it when its directory allows writing. The system says the same of a path that
    went, or became a link, since it was read, so that is told apart, and raised."""
    if os.access(path, os.W_OK) and os.access(path.parent, os.W_OK):
        return False
    _check(path)
    return True


def _parts(body: bytes) -> tuple[list[bytes], list[bytes]]:
    """A file's lines without their endings, and the ending of each. bytes.splitlines breaks at CRLF, at a lone
    CR and at LF alone, as cmark-gfm counts lines; str.splitlines would also break at U+2028 and a form feed."""
    bare, ends = [], []
    for row in body.splitlines(keepends=True):
        end = next((end for end in _ENDS if row.endswith(end)), b"")
        bare.append(row[: len(row) - len(end)])
        ends.append(end)
    return bare, ends


def _place(file: _File, edit: _Edit, fresh: bool) -> tuple[int, int] | None:
    """Where a save puts its text: the index of its first line and how many lines it takes the place of, or
    None for a save refused as changed. `fresh` says the file is what the page drew. Text that is put in its
    own place, or no text in the place of no line, writes nothing."""
    at = edit.first - 1
    if not edit.was and edit.first == edit.last:
        return _added(file.bare, file.ends, at, edit.text, fresh)
    stands = edit.last - at == len(edit.was) and file.bare[at : edit.last] == edit.was
    if fresh:
        return (at, len(edit.was)) if stands else None
    return _in_a_changed_file(file, edit)


def _added(bare: list[bytes], ends: list[bytes], at: int, text: list[bytes], fresh: bool) -> tuple[int, int] | None:
    """The insert form: the text goes before a line, from the first to one past the last. In a file that
    changed since the page drew it, text that already stands there was added by this save sent before."""
    if not text:
        return 0, 0
    if not fresh and _holds(bare, ends, at, text):
        return at, len(text)
    return (at, 0) if at <= len(bare) else None


def _in_a_changed_file(file: _File, edit: _Edit) -> tuple[int, int] | None:
    """A save against a file that changed since the page drew it, by the first case that applies. The order
    is what keeps a save that landed, and is sent again after a lost answer, from being written twice: text
    that already stands at its lines, or around its old text where that is found, is that save. No removal is
    written here: lines are removed only from the file the page showed."""
    at = edit.first - 1
    stands = edit.last - at == len(edit.was) and file.bare[at : edit.last] == edit.was
    if edit.text and _holds(file.bare, file.ends, at, edit.text):
        return at, len(edit.text)
    if not edit.text:
        # Old text that is gone from its lines is this removal, landed before. Old text that stands there may
        # be an identical block that moved up into its place, so it is refused. No other place is searched.
        return None if stands else (0, 0)
    place = (at, len(edit.was)) if stands else _elsewhere(file.bare, edit.was)
    if place:
        # The save landed here before, and its old text still stands inside it: at its start, its end or the
        # middle. So the text is looked for around the old text, at the save's own lines as at another place.
        for above in range(min(place[0], max(len(edit.text) - len(edit.was), 0)) + 1):
            if _holds(file.bare, file.ends, place[0] - above, edit.text):
                return place[0] - above, len(edit.text)
    return place


def _holds(bare: list[bytes], ends: list[bytes], at: int, text: list[bytes]) -> bool:
    """Whether a save's text already stands at `at`. The file's final line ending counts as a blank last line
    here: text that ends with a blank line, put as the last lines of a file with no final newline, was written
    as that ending, and sent again it must be found."""
    seen = bare + [b""] if ends and ends[-1] else bare
    return seen[at : at + len(text)] == text


def _elsewhere(bare: list[bytes], was: list[bytes]) -> tuple[int, int] | None:
    """The one place where the old text stands, when its lines no longer hold it. No line stands at no place."""
    count = len(was)
    places = [i for i in range(len(bare) - count + 1) if bare[i : i + count] == was] if was else []
    return (places[0], count) if len(places) == 1 else None


def _spliced(bare: list[bytes], ends: list[bytes], at: int, count: int, text: list[bytes]) -> bytes:
    """The file's bytes, after its byte-order mark, with `text` in the place of the `count` lines at `at`."""
    if at + count > len(bare):
        # The place takes in the blank last line that the final line ending counts as. With that line, and
        # no final newline, the file is the same bytes.
        bare, ends = bare + [b""], ends + [b""]
    rows = zip(bare[:at] + text + bare[at + count :], _endings(ends, at, count, len(text)), strict=True)
    joined = bytearray()
    previous = b""
    for line, end in rows:
        # Without this separator the two surviving endings reparse as a single CRLF.
        if previous == b"\r" and not line and end == b"\n":
            joined.extend(b"\n")
        joined.extend(line)
        joined.extend(end)
        previous = end
    return bytes(joined)


def _endings(ends: list[bytes], at: int, count: int, new: int) -> list[bytes]:
    """The ending of every line once `new` lines stand in the place of the `count` lines at `at`. A line keeps
    the ending its place had. A new line takes the ending of the line above it, of the line below it when it
    is the first line, and LF when the file has no line ending at all. The final newline or its absence is the
    file's: without one, the last line has no ending, whichever line that now is."""
    full = ends
    if ends and not ends[-1]:
        # Lines added after a last line with no ending give it one, by the rule for a new line.
        full = ends[:-1] + [ends[-2] if len(ends) > 1 else b"\n"]
    below = full[at + count] if at + count < len(full) else b"\n"
    above = full[at - 1] if at else below
    written = []
    for index in range(new):
        above = full[at + index] if index < count else above
        written.append(above)
    after = full[:at] + written + full[at + count :]
    if ends and not ends[-1] and after:
        after[-1] = b""
    return after


def _name(first: int, count: int) -> str:
    """The lines a text stands on, as the page names them: "6", "6-7", or "" for no line."""
    if count < 2:
        return str(first) if count else ""
    return f"{first}-{first + count - 1}"


def _write(path: Path, old: bytes, new: bytes, mode: int) -> None:
    """Replace the file's bytes by a rename, so a reader sees the old bytes whole or the new bytes whole. The
    rename replaces the path itself, never what a link names. What refuses the write is raised, after the
    temporary file and the copy are removed by the names they were made under. The temporary file is removed
    in the directory it was made in, held open, so one renamed during the save keeps none."""
    folder = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        staged = atomic.staged(path, new, mode)
        try:
            with _copy_kept(path, old):
                # Recheck after staging and backup creation so intervening external edits are not overwritten.
                current, current_mode = _load(path)
                if current != old:
                    raise _ChangedDuringSave
                if current_mode != mode:
                    os.chmod(staged, current_mode)
                _copy_metadata(path, staged)
                os.replace(staged, path)
        except (FileNotFoundError, NotADirectoryError):
            atomic.drop(staged, folder)
            _check(path)
            raise
        except BaseException:
            atomic.drop(staged, folder)
            raise
    finally:
        os.close(folder)


class _ChangedDuringSave(Exception):
    """The file changed after the save was planned."""


def _copy_metadata(source: Path, staged: Path) -> None:
    """Preserve extended attributes when the platform exposes xattr operations."""
    listxattr = getattr(os, "listxattr", None)
    getxattr = getattr(os, "getxattr", None)
    setxattr = getattr(os, "setxattr", None)
    if listxattr is None or getxattr is None or setxattr is None:
        return
    for name in listxattr(source, follow_symlinks=False):
        value = getxattr(source, name, follow_symlinks=False)
        setxattr(staged, name, value, follow_symlinks=False)


@contextlib.contextmanager
def _copy_kept(path: Path, old: bytes) -> Iterator[None]:
    """Around the first write of a file in this run: the copy of its bytes stands at its name before the
    write, and is taken back when the write is refused, so that a refused save makes none."""
    if _copy_name(path) in _COPIED:
        yield
        return
    copy = _copy_path(path)
    try:
        with open(copy, "rb", opener=_open_copy) as previous:
            metadata = os.fstat(previous.fileno())
            if not stat.S_ISREG(metadata.st_mode):
                raise OSError(errno.EINVAL, "previous backup is not a regular file")
            earlier: bytes | None = previous.read()
    except FileNotFoundError:
        earlier = None
    _put(copy, old)
    try:
        yield
    except BaseException:
        if earlier is None:
            atomic.drop(copy)
        else:
            # Whatever stops the return of the earlier copy must not hide why the save was refused.
            with contextlib.suppress(OSError):
                _put(copy, earlier, times=(metadata.st_atime_ns, metadata.st_mtime_ns))
        raise
    _COPIED.add(copy.name)


def _open_copy(name: str, flags: int) -> int:
    return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK)


def _copies() -> Path:
    return core.state_dir() / "backups"


def _copy_path(path: Path) -> Path:
    """Where the copy of a file's bytes is kept, in a directory this makes: one copy a file, keyed by its path.
    A link that stands where the directory would is refused as a file there is: no copy goes through a link."""
    copies = _copies()
    try:
        copies.mkdir(mode=0o700)
    except FileExistsError:
        if not stat.S_ISDIR(os.lstat(copies).st_mode):
            raise
    return copies / _copy_name(path)


def _copy_name(path: Path) -> str:
    return f"{hashlib.sha256(os.fsencode(path)).hexdigest()[:16]}-{path.name}"


def _put(copy: Path, data: bytes, *, times: tuple[int, int] | None = None) -> None:
    """Put `data` at a copy's name, whole, with mode 0600."""
    staged = atomic.staged(copy, data, 0o600)
    try:
        if times is not None:
            os.utime(staged, ns=times)
        with _GUARD:
            os.replace(staged, copy)
    except BaseException:
        atomic.drop(staged)
        raise
