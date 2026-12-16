"""The edit routes of a markdown doc's page: its source, a save of one block, and the `doc` event.

A doc page's URL can write its file. The shell handler lets a request in (shell.py: the page's signed id,
its host, and that the page's own shell made it); here the file is the one the page's row names, never
one a request names, and it is read and written through edit.py alone.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import Any

from avlib import core, deliver, edit, registry, render, subjects
from avlib.riddle import setup as riddle_setup
from avlib.routes import riddle, riddle_sent

# A save's `lines` ("<n>" or "<n>-<m>", counted from 1, nine digits at most) and its `rev`, as edit.py reads
# them: checked here too, so a body edit.py would refuse is refused before the file is looked at.
_SPAN = re.compile(r"([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?")
_REV = re.compile(r"[0-9a-fA-F]{64}")

# The revision of the render each page was last sent, by page id, while this process runs: "" for a render
# that is of no revision. `_SENDING` guards `_SENT` and per-page sequence numbers alone — never the
# render itself — so rendering one doc never blocks saving or publishing another, and a slower render
# that finishes after a newer publish for the same page never overwrites it.
_SENT: dict[str, str] = {}
_STARTED: dict[str, int] = {}
_SENT_SEQ: dict[str, int] = {}
_SENDING = threading.Lock()

# What each save's id was answered, by file, while this process runs (#538): a post whose answer never
# reached the page is sent again as it was, and its id answers the first result instead of writing again.
# An id is kept for a short window, and a file keeps a bounded count of them.
_SAVED: dict[Path, dict[str, tuple[float, dict[str, Any] | core.Refused]]] = {}
_IDS = threading.Lock()
_ID_HELD = 300.0  # seconds a save's answer is remembered
_ID_KEPT = 128  # per file
_PAGES_KEPT = 4096  # page ids whose render and sequence are remembered
_FILES_KEPT = 1024  # paths whose save answers are remembered


def _trim(mapping: dict[str, Any], keep: int, served: set[str]) -> None:
    """Drop the ids of pages av no longer serves, then the oldest, until `keep` are left: a page id
    outlives its page in a long run, and a dict of them must not."""
    if len(mapping) <= keep:
        return
    for page_id in list(mapping):
        if len(mapping) <= keep:
            return
        if page_id not in served:
            del mapping[page_id]
    for page_id in list(mapping)[: len(mapping) - keep]:
        del mapping[page_id]


def _doc(row: str) -> Path:
    """The file a doc page's row names. Raises ValueError for a page of any other kind: an HTML page, a
    board, a diff or an app has no source to edit."""
    subject = subjects.read(row)
    if not isinstance(subject, subjects.File) or render.kind_of(Path(subject.path)) != "doc":
        raise core.Refused("only a markdown doc is edited from its page")
    return Path(subject.path)


def source(row: str) -> dict[str, Any]:
    """What `GET source` answers for the row of a doc page: the file's canonical path, and its text, its
    revision, whether it may be edited and why not, all from one read, and the file's `history` of restore
    points when it has any. Refuses 404 for a row that is no markdown doc: the page has no such route."""
    try:
        path = _doc(row)
    except core.Refused as e:
        raise core.Refused(str(e), status=404) from e
    points = edit.history(path)
    return {"path": str(path), **edit.read(path), **({"history": points} if points else {})}


def _block(body: dict[str, Any]) -> tuple[str, str, str, str]:
    """(lines, was, text, rev) of a save's body, each a string of the shape edit.put_block takes. Raises
    core.Refused for any other body, in words the page shows after "Not saved:"."""
    for name in ("lines", "was", "text", "rev"):
        if not isinstance(body.get(name), str):
            raise core.Refused(f"a save needs {name} as text")
    lines, was, text, rev = body["lines"], body["was"], body["text"], body["rev"]
    span = _SPAN.fullmatch(lines)
    if not span or int(span[2] or span[1]) < int(span[1]):
        raise core.Refused("lines must name one line or a span of lines, as 6 or 6-7")
    if not was and span[2] not in (None, span[1]):
        raise core.Refused("a save with no old text adds its text before one line, and lines names a span")
    if not _REV.fullmatch(rev):
        raise core.Refused("rev must be the revision the page drew, in 64 hex digits")
    try:
        for sent in (was, text):
            sent.encode()
    except UnicodeEncodeError:
        raise core.Refused("the text holds a character no file can hold") from None
    # edit._lines raises a plain ValueError for these, which the shared handler now answers 500.
    if any("\r" in sent or sent.startswith("\ufeff") for sent in (was, text)):
        raise core.Refused("the text must end its lines in LF alone and not start with U+FEFF")
    return lines, was, text, rev


def _action(body: dict[str, Any]) -> tuple[tuple[str, str, str, str] | None, tuple[str, str] | None]:
    """(block, point) of a save's body: the block edit.put_block takes, or the restore point and the
    revision the page drew. Raises core.Refused for a body that is neither."""
    named = body.get("restore")
    if named is None:
        return _block(body), None
    if not isinstance(named, str):
        raise core.Refused("a restore names a restore point as text")
    rev = body.get("rev")
    if not isinstance(rev, str) or not _REV.fullmatch(rev):
        raise core.Refused("rev must be the revision the page drew, in 64 hex digits")
    return None, (named, rev.lower())


def _saved(
    path: Path, block: tuple[str, str, str, str] | None, point: tuple[str, str] | None
) -> dict[str, Any]:
    """What a save writes: its block through edit.put_block, or a restore point through edit.restore once
    the file still has the revision the page drew."""
    if point is not None:
        name, drawn = point
        return edit.restore(path, name, drawn)
    assert block is not None
    return edit.put_block(path, *block)


def save(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST save`: put one block of the doc that the page's row names, and answer what edit.put_block
    answers, unchanged. The body is {lines, was, text, rev}, with an empty `was` and one line number to
    add text before that line; it may carry `id`, which the page made for this save: a repeat of one the
    route answered is answered that answer again, without writing. A body with `restore`, the name of a
    point of the file's history, and `rev`, the revision the page drew, puts that point back through the
    same save path instead, and the file is refused as changed when it no longer has that revision.
    Nothing else in it is read, and nothing in it names the file. Raises core.Refused, before the file
    is looked at, for a row that is no markdown doc and for a malformed body. The answer does not wait
    on the open pages: a publish that fails is the watcher's to make again."""
    path = _doc(row)
    block, point = _action(body)
    sent = body.get("id")
    if sent is not None and not isinstance(sent, str):
        raise core.Refused("a save's id, when it carries one, is text")
    answered = _remembered(path, sent)
    if answered is not None:
        return answered
    result: dict[str, Any] | core.Refused
    try:
        answer = _saved(path, block, point)
        _told(path, row)
        if answer["ok"] is not True:
            raise core.Refused(answer["said"], changed=answer["changed"])
        result = answer
    except core.Refused as refused:
        result = refused
    _keep(path, sent, result)
    if isinstance(result, core.Refused):
        raise result
    return result


def _told(path: Path, row: str) -> None:
    """Send the pages open on the doc of `row` the render of `path` after a write. A file that is
    gone, is a folder now or is not UTF-8 has no render: its pages are sent nothing, and the answer
    of the write still reaches the page that made it. Anything else is printed, and the watcher
    publishes it."""
    try:
        _publish([page_id for page_id, held in registry.load_pages().items() if held == row], path)
    except (OSError, UnicodeDecodeError):
        pass
    except Exception as error:
        print(f"av: the pages of {path} were not sent it after a save: {error!r}", flush=True)


def _drawn(path: Path, rev: str) -> dict[str, Any]:
    """The note as the page drew it, from one read. Refuses a note that may not be edited, and one
    whose bytes are no longer the revision the page drew, before anything is computed of it."""
    found = edit.read(path)
    if not found["editable"]:
        raise core.Refused(f"{path.name}: {found['why']}")
    if found["rev"] != rev:
        raise core.Refused(f"{path.name} changed since the page drew it: reload the page", kind="stale")
    if found["text"] is None:
        raise core.Refused(f"{path.name}: {found['why']}")
    return found


def _block_saved(path: Path, lines: str, was: str, text: str, rev: str) -> dict[str, Any]:
    """A block save of `text` at `lines`, where `was` stood, against the drawn `rev`. A refusal
    leaves as one, with the kind a revision's change has."""
    answer = edit.put_block(path, lines, was, text, rev)
    if answer["ok"] is not True:
        raise core.Refused(answer["said"], changed=answer["changed"])
    return answer


def discover(path: Path, rev: str) -> dict[str, Any]:
    """Give a plain note a `riddle:` block, as the block save the page's drawn revision guards."""
    found = _drawn(path, rev)
    return _block_saved(path, *riddle_setup.block(found["text"]), rev)


def set_key(path: Path, key: str, value: str, rev: str) -> dict[str, Any]:
    """Set one key of a riddle note's setup, as a block save of its front matter against the
    drawn revision. Refuses a note that is no riddle note and a block av cannot edit."""
    found = _drawn(path, rev)
    held = riddle_setup.read(found["text"].encode())
    if held is None:
        raise core.Refused(f"{path.name} is not a riddle note: its front matter has no riddle: block")
    if not held.editable:
        raise core.Refused(held.why)
    return _block_saved(path, held.lines, held.front, riddle_setup.with_key(held.front, key, value), rev)


def setup(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST setup`: add a `riddle:` block to a plain note (`{rev}`), or set one key of a riddle
    note's setup (`{rev, key, value}`), through `edit.put_block` at the revision the page drew.
    The body names no file: the page's row does. Answers the save and the setup as it reads after
    it. Raises core.Refused for a row that is no markdown doc, a malformed body, and a save the
    guards refuse; the setup itself words what it cannot read or write."""
    path = _doc(row)
    rev = body.get("rev")
    if not isinstance(rev, str) or not _REV.fullmatch(rev):
        raise core.Refused("a setup save needs rev, the revision the page drew, in 64 hex digits")
    if "key" in body:
        key, value = body.get("key"), body.get("value")
        if not isinstance(key, str) or not isinstance(value, str):
            raise core.Refused("a setup edit is key and value, both text")
        answer = set_key(path, key, value, rev)
    else:
        answer = discover(path, rev)
    _told(path, row)
    return {**answer, "setup": riddle_setup.shown(path.read_bytes())}


def _remembered(path: Path, sent: str | None) -> dict[str, Any] | None:
    """The answer a save under the id `sent` was given before, or None when there is none. A first
    result that was a refusal is raised again, as it was."""
    if sent is None:
        return None
    with _IDS:
        remembered = _SAVED.get(path, {}).get(sent)
    if remembered is None:
        return None
    result = remembered[1]
    if isinstance(result, core.Refused):
        raise result
    return dict(result)


def _keep(path: Path, sent: str | None, result: dict[str, Any] | core.Refused) -> None:
    """Remember what a save under the id `sent` was answered, dropping what the window let go."""
    if sent is None:
        return
    now = time.monotonic()
    with _IDS:
        kept = _SAVED.setdefault(path, {})
        for old_id in [i for i, (at, _) in kept.items() if now - at > _ID_HELD]:
            del kept[old_id]
        kept[sent] = (now, result)
        while len(kept) > _ID_KEPT:
            del kept[next(iter(kept))]
        if len(_SAVED) > _FILES_KEPT:
            for old in [p for p, answers in _SAVED.items() if p != path and not answers]:
                del _SAVED[old]
            for old in list(_SAVED):
                if len(_SAVED) <= _FILES_KEPT:
                    break
                if old != path:
                    del _SAVED[old]


def _shown(path: Path, html: str, read: dict[str, Any]) -> dict[str, Any]:
    """The `doc` event's body: the render, the read, and the file's restore points when it has any,
    so an open box hears of a point a save has just kept."""
    points = edit.history(path)
    return {"html": html, **read, **({"history": points} if points else {})}


def drawn(path: Path) -> tuple[dict[str, Any], str]:
    """What a `doc` event holds, and the revision its render is of. The event holds the doc's render, and
    its text, its revision, whether it may be edited and why not, and its restore points when it has any.
    The render reads the file itself, so the file is read before and after it, and the render is of a
    revision when both reads have that one. A file written at every try is not waited out: the third
    render is answered with the read that followed it, and is of no revision, "", as is the render of a
    doc that has none. Raises what the render raises."""
    read = edit.read(path)
    for _ in range(3):
        before = read
        html = render.render_markdown(path)
        read = edit.read(path)
        if read["rev"] == before["rev"]:
            return _shown(path, html, read), read["rev"]
    return _shown(path, html, read), ""


def _deliver_riddle(page_ids: list[str], seqs: dict[str, int], event: dict[str, Any]) -> None:
    served = set(registry.load_pages())
    with _SENDING:
        for page_id in page_ids:
            if seqs[page_id] < _SENT_SEQ.get(page_id, 0):
                continue
            _SENT.pop(page_id, None)
            _SENT_SEQ[page_id] = seqs[page_id]
            deliver.publish(core.sign(page_id), "doc", event)
        _trim(_SENT, _PAGES_KEPT, served)
        _trim(_SENT_SEQ, _PAGES_KEPT, served)


def _publish(page_ids: list[str], path: Path, replay: bool = False) -> None:
    """Render `path` once outside `_SENDING` and deliver one `doc` event to each page in `page_ids`
    that has not already been sent this revision (or a newer publish). A `replay` marks the event as
    the snapshot a reconnecting stream is sent: the page draws it only if its stream had dropped, so
    the plain branch passes its `_SENT` dedupe and records nothing as sent -- a first-connect page
    drops a replay by design, and marking it sent would dedupe away the live publish of that same
    revision. Live publishes keep the dedupe as they were."""
    if not page_ids:
        return
    served = set(registry.load_pages())
    with _SENDING:
        seqs: dict[str, int] = {}
        for page_id in page_ids:
            seq = _STARTED.get(page_id, 0) + 1
            _STARTED[page_id] = seq
            seqs[page_id] = seq
        _trim(_STARTED, _PAGES_KEPT, served)
    raw = path.read_bytes()
    if riddle_sent.layout(raw) == "riddle" and riddle.tell_doc_event(
        path, lambda event: _deliver_riddle(page_ids, seqs, {**event, "replay": True} if replay else event), raw=raw
    ):
        return
    shown, rendered = drawn(path)
    event = {**shown, "layout": "plain", **({"replay": True} if replay else {})}
    with _SENDING:
        for page_id in page_ids:
            if seqs[page_id] < _SENT_SEQ.get(page_id, 0):
                continue
            _SENT_SEQ[page_id] = seqs[page_id]
            if replay or not rendered or _SENT.get(page_id) != rendered:
                if not replay:
                    _SENT[page_id] = rendered
                deliver.publish(core.sign(page_id), "doc", event)
        _trim(_SENT, _PAGES_KEPT, served)
        _trim(_SENT_SEQ, _PAGES_KEPT, served)


def publish(page_id: str, path: Path) -> None:
    """Send a page one `doc` event for the doc at `path`, unless it was last sent the render of the revision
    the file has now: a save's route and the watcher both call this for one write, and a file's time can
    change with its bytes as they were. A render that is of no revision is sent at every call: nothing says
    that the page has it, so a doc with no revision is drawn at each change the watcher sees, and a render
    that never settled is made again at the next."""
    _publish([page_id], path)


def replay(page_id: str, row: str) -> None:
    """Send a page that has just connected the doc its row names as it is now, marked `replay`, so a
    page whose stream dropped draws the current text and layout in place (shell.js gates it like the
    thoughts replay). A page of any other kind is sent nothing, and a render that fails is printed,
    as `_told` prints one: the stream itself carries on without it."""
    try:
        _publish([page_id], _doc(row), replay=True)
    except core.Refused:
        return
    except Exception as error:
        print(f"av: the doc of {row} was not sent on reconnect: {error!r}", flush=True)
