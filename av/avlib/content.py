"""The content host's decisions, as plain functions: which page a Host header names, and where the
bridge tag goes in a document. No socket and no registry read here; the listener that calls them is
in routes/frame.py.

An HTML page runs scripts of its own, and so does a running app, so each gets a hostname of its own,
`<page id>.localhost`: an origin and a cookie jar no other page shares. Its shell is that hostname on
the shell port and its content, for a frame to load, is the same hostname on the content port: the
HTML file's directory, or the app's answers (transport.py). A markdown doc runs no script and stays
on 127.0.0.1."""

from __future__ import annotations

import re
from html import escape
from pathlib import Path

from avlib import core, doc_css, render, subjects

# The path prefix the content port keeps for av's client files. It wins over a file of the same name
# in a page's directory.
PREFIX = "/__av/"
# A module: the bridge imports the capture functions the shell uses. A module runs once the document
# is parsed, in document order with the page's own modules, so the tag's place puts it first of those.
# The tag carries the stylesheet of what the bridge draws over the page, with the palette's colours:
# a frame reads no stylesheet of the shell, and no client file holds a colour.
BRIDGE_TAG = (
    f'<script type="module" src="{PREFIX}bridge.js" data-av-marks="{escape(doc_css.marks_style())}"></script>'
).encode()

# What may come before a document's first script and still decide where the tag goes: a comment, which
# is skipped, then the doctype and the html and head tags. A quoted attribute value may hold a `>`.
# A closer is optional so that an opener with none matches too, and ends the search: left to fail, the
# search would start again at each later opener and read to the end of the document every time.
# What a tag holds is read possessively (`++`, `*+`): nothing read is ever given back, so the search
# keeps no way back to it. Kept, that was 150 bytes of memory for each byte of a tag.
_BEFORE_SCRIPTS = re.compile(
    rb"<!--(?:.*?-->)?|<(!doctype|html|head|script)(?=[\s/>])(?:[^>\"']++|\"[^\"]*+\"|'[^']*+')*+>?",
    re.IGNORECASE | re.DOTALL,
)


def is_html(path: Path) -> bool:
    """Whether a file is an HTML page by the rule `av page` uses."""
    try:
        return render.kind_of(path) == "page"
    except ValueError:  # neither markdown nor HTML
        return False


def framed(subject: subjects.Subject) -> bool:
    """Whether a subject is shown in a frame: an app, or an HTML file. Only such a subject has a
    hostname."""
    return isinstance(subject, subjects.App) or is_html(Path(subject.path))


def hostname(page_id: str) -> str:
    return f"{page_id}.localhost"


def named_page(host: str, pages: dict[str, str], port: int) -> str | None:
    """The id of the framed page a Host header names, given the registry's page id -> subject and the
    port the request came in on. Only `<page id>.localhost:<port>`, to the letter, names a page. The id
    cannot be guessed, so this is the content port's access check as well as its routing."""
    page_id = host.partition(".")[0]
    subject = pages.get(page_id)
    if subject is None or not framed(subjects.read(subject)) or host != f"{hostname(page_id)}:{port}":
        return None
    return page_id


def shell_host(page_id: str, subject: str) -> str:
    """host:port of a page's shell, the one address its routes on the shell port answer under: the
    page's own hostname for an HTML page or an app, 127.0.0.1 for a markdown doc."""
    host = hostname(page_id) if framed(subjects.read(subject)) else core.HOST
    return f"{host}:{core.page_port()}"


def page_url(page_id: str, subject: str) -> str:
    """The address a link to `page_id`'s page carries: its shell's own route."""
    return f"http://{shell_host(page_id, subject)}/p/{core.sign(page_id)}/"


def scan_head(prefix: bytes, final: bool) -> tuple[int | None, int]:
    """Where the bridge tag goes in `prefix`, and the last safe point before it. The second value is
    the end of the last closed doctype or html tag, or 0. `prefix` is all there is when `final`, or
    the start of a document still coming when not: the first value is then None while a later byte
    could still move the place, which is whenever no certain head or script has been seen."""
    at = 0
    for found in _BEFORE_SCRIPTS.finditer(prefix):
        name = (found.group(1) or b"").lower()
        closed = prefix.endswith(b">", found.start(), found.end())
        if name == b"script":
            # The delimiter after the name is already seen, so the name itself is certain.
            return at, at
        if not closed:
            # A token that could still close - or be swallowed by an earlier one that does.
            return (at, at) if final else (None, at)
        if name:
            at = found.end()
        if name == b"head":
            return at, at
    return (at, at) if final else (None, at)


def add_bridge(document: bytes) -> bytes:
    """The document with the bridge tag ahead of every script of the page: after the head tag, else
    after the html tag, else at the start. A doctype stays ahead of it, since anything before a doctype
    puts the page in quirks mode. The search stops at the page's first script, so the tag is never put
    after one or inside one. It stops as well at a comment that never closes, and at a doctype or an
    html, head or script tag that never closes: a browser reads the rest of the document as part of it,
    so the tag goes where the search had got to, and the document is read once whatever it holds. Bytes
    in and out: a document can declare any encoding, and its tag names are ASCII bytes in every one a
    browser reads but UTF-16, which is not handled."""
    at, _ = scan_head(document, True)
    assert at is not None  # a final scan always decides
    return document[:at] + BRIDGE_TAG + document[at:]
