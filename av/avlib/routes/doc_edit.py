"""Source and block saves for the signed page of a Markdown document."""

import re
from pathlib import Path

from avlib import edit, render, subjects


def _doc(row: str) -> Path:
    subject = subjects.read(row)
    if not isinstance(subject, subjects.File) or render.kind_of(Path(subject.path)) != 'doc':
        raise ValueError('only a Markdown document can be edited')
    return Path(subject.path)


def source(row: str) -> dict:
    """Return a render and source from the same revision, or refuse a moving file."""
    path = _doc(row)
    before = edit.read(path)
    if before['text'] is None:
        return before
    for _ in range(3):
        html = render.render_markdown(path)
        after = edit.read(path)
        if before['rev'] == after['rev']:
            return {**after, 'html': html}
        before = after
        if before['text'] is None:
            return before
    raise ValueError('the document changed while it was read; try again')


def save(row: str, body: dict) -> dict:
    path = _doc(row)
    for name in ("lines", "was", "text", "rev"):
        if not isinstance(body.get(name), str):
            raise ValueError("a block save needs lines, was, text and rev as text")
    lines, was, text, rev = (body[name] for name in ("lines", "was", "text", "rev"))
    span = re.fullmatch(r"([1-9][0-9]{0,8})(?:-([1-9][0-9]{0,8}))?", lines)
    if not span or int(span[2] or span[1]) < int(span[1]):
        raise ValueError("lines must name one line or a span of lines")
    if not was and span[2] not in (None, span[1]):
        raise ValueError("an insertion must name one line")
    if not re.fullmatch(r"[0-9a-fA-F]{64}", rev):
        raise ValueError("rev must be a document revision")
    return edit.put_block(path, lines, was, text, rev)
