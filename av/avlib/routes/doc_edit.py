"""The edit routes of a markdown doc's page: its source, a save of one block, and the `doc` event.

A doc page's URL can write its file. The shell handler lets a request in (shell.py: the page's signed id,
its host, and that the page's own shell made it); here the file is the one the page's row names, never
one a request names, and it is read and written through edit.py alone.
"""

from __future__ import annotations

import contextlib
import re
import threading
from pathlib import Path
from typing import Any

from avlib import core, deliver, edit, registry, render, subjects

# A save's `lines` ("<n>" or "<n>-<m>", counted from 1, nine digits at most) and its `rev`, as edit.py reads
# them: checked here too, so a body edit.py would refuse is refused before the file is looked at.
_SPAN = re.compile(r"([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?")
_REV = re.compile(r"[0-9a-fA-F]{64}")

# The revision each page was last sent, by page id, while this process runs. The lock is held from a draw to
# its send, so a save's publish and the watcher's are one event for one write, sent in the order drawn.
_SENT: dict[str, str] = {}
_SENDING = threading.Lock()


def _doc(row: str) -> Path:
    """The file a doc page's row names. Raises ValueError for a page of any other kind: an HTML page, a
    board, a diff or an app has no source to edit."""
    subject = subjects.read(row)
    if not isinstance(subject, subjects.File) or render.kind_of(Path(subject.path)) != "doc":
        raise ValueError("only a markdown doc is edited from its page")
    return Path(subject.path)


def source(row: str) -> dict[str, Any]:
    """What `GET source` answers for the row of a doc page: the file's canonical path, and its text, its
    revision, whether it may be edited and why not, all from one read. Raises ValueError for a row that is
    no markdown doc."""
    path = _doc(row)
    return {"path": str(path), **edit.read(path)}


def _block(body: dict[str, Any]) -> tuple[str, str, str, str]:
    """(lines, was, text, rev) of a save's body, each a string of the shape edit.put_block takes. Raises
    ValueError for any other body, in words the page shows after "Not saved:"."""
    for name in ("lines", "was", "text", "rev"):
        if not isinstance(body.get(name), str):
            raise ValueError(f"a save needs {name} as text")
    lines, was, text, rev = body["lines"], body["was"], body["text"], body["rev"]
    span = _SPAN.fullmatch(lines)
    if not span or int(span[2] or span[1]) < int(span[1]):
        raise ValueError("lines must name one line or a span of lines, as 6 or 6-7")
    if not was and span[2] not in (None, span[1]):
        raise ValueError("a save with no old text adds its text before one line, and lines names a span")
    if not _REV.fullmatch(rev):
        raise ValueError("rev must be the revision the page drew, in 64 hex digits")
    try:
        for sent in (was, text):
            sent.encode()
    except UnicodeEncodeError:
        raise ValueError("the text holds a character no file can hold") from None
    return lines, was, text, rev


def save(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST save`: put one block of the doc that the page's row names, and answer what edit.put_block
    answers, unchanged. The body is {lines, was, text, rev}, with an empty `was` and one line number to
    add text before that line; nothing else in it is read, and nothing in it names the file. Raises
    ValueError, before the file is looked at, for a row that is no markdown doc and for a malformed body."""
    path = _doc(row)
    answer = edit.put_block(path, *_block(body))
    # A file that is gone, is a folder now or is not UTF-8 has no render. Its pages are sent nothing, and
    # the answer, which says so, still reaches the page that saved.
    with contextlib.suppress(OSError, UnicodeDecodeError):
        for page_id, held in registry.load_pages().items():
            if held == row:
                publish(page_id, path)
    return answer


def drawn(path: Path) -> dict[str, Any]:
    """What a `doc` event holds: the doc's render, and its text, its revision, whether it may be edited and
    why not, all of the same bytes. The render reads the file itself, so the file is read before and after
    it, and the render stands when both reads have one revision. A file written at every try is not waited
    out: the third render is answered with the read that followed it. Raises what the render raises."""
    read = edit.read(path)
    for _ in range(3):
        before = read
        html = render.render_markdown(path)
        read = edit.read(path)
        if read["rev"] == before["rev"]:
            break
    return {"html": html, **read}


def publish(page_id: str, path: Path) -> None:
    """Send a page one `doc` event for the doc at `path`, unless it was last sent the revision the file has
    now: a save's route and the watcher both call this for one write, and a file's time can change with
    its bytes as they were."""
    with _SENDING:
        shown = drawn(path)
        if _SENT.get(page_id) != shown["rev"]:
            _SENT[page_id] = shown["rev"]
            deliver.publish(core.sign(page_id), "doc", shown)
