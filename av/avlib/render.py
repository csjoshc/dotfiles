"""Markdown rendering via cmark-gfm (Brewfile). Raw HTML stays escaped — a rendered
doc can be read by the agent's audience but its markup never runs in the page. Each block says which
lines of the file it is from (`data-sourcepos`), and a comment on it names them (av/client/capture.js)."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

EXTENSIONS = ("table", "strikethrough", "autolink", "tasklist", "footnotes")
# YAML front matter (docs/, SKILL.md): markdown alone reads its closing --- as a heading underline.
FRONT_MATTER = re.compile(rb"\A---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
# What the front matter is folded under. The summary is page chrome: its words are in no block and
# no quote of the page holds them (avlib.riddle.anchor, shownText in av/client/capture.js).
FOLD = '<details class="av-front"><summary data-av-chrome>Front matter</summary>'


def kind_of(path: Path) -> str:
    if path.suffix.lower() in (".html", ".htm"):
        return "page"
    if path.suffix.lower() in (".md", ".markdown", ".mdown", ".txt"):
        return "doc"
    raise ValueError(f"av: {path} is neither markdown nor html")


# The generation stamp of a diff page, in its subtitle: when the builder made it, and the two SHAs
# it read (diff.py). A comment made on the page carries it, and a send after a rebuild is refused.
GENERATION = re.compile(r"generated \d{4}-\d\d-\d\d \d\d:\d\d · HEAD (?:[0-9a-f]+|none) · base (?:[0-9a-f]+|none)")
# Whether each page followed is a diff page, by page id: its file is read once, and kept.
_DIFFS: dict[str, bool] = {}


def diff_generation(path: Path) -> str:
    """The generation stamp of the diff page at `path`, or "" when the file is no diff page."""
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return ""
    found = GENERATION.search(text)
    return found.group(0) if found else ""


def watched(page_id: str, path: Path) -> Path:
    """What the watch follows for a page: a diff page's own file, which a rebuild rewrites alone, or
    any other page's directory. A page's file is read once to tell which, and kept."""
    if page_id not in _DIFFS:
        _DIFFS[page_id] = bool(diff_generation(path))
    return path if _DIFFS[page_id] else path.parent


def render_markdown(path: Path) -> str:
    return render_bytes(path.read_bytes())


def render_bytes(text: bytes) -> str:
    if front := FRONT_MATTER.match(text):
        # A fence longer than any run of backticks in the block, so none of them can close it.
        fence = b"`" * max([3, *(len(run) + 1 for run in re.findall(rb"`+", front[1]))])
        # The block takes the lines the front matter had, so every line after it keeps its number.
        text = b"%s yaml\n%s%s\n%s" % (fence, front[1], fence, text[front.end():])
        html = _cmark(text)
        # Folded under a small disclosure: the page opens on the doc's words, and the block, opened,
        # still names its lines. It is the first block cmark-gfm writes, and a fence holds no `</pre>`.
        close = html.find("</pre>\n")
        if html.startswith("<pre") and close >= 0:
            end = close + len("</pre>\n")
            return f"{FOLD}\n{html[:end]}</details>\n{html[end:]}"
        return html
    return _cmark(text)


def render_text(text: str) -> str:
    """`render_bytes` for a string, with no front matter to lift: a bead's description or notes, whose
    leading `---` is a heading's underline, never a document's."""
    return _cmark(text.encode())


def _cmark(text: bytes) -> str:
    cmark = shutil.which("cmark-gfm")
    if not cmark:
        raise RuntimeError("cmark-gfm not found (brew install cmark-gfm on the Mac, apt install cmark-gfm on Linux)")
    args = [cmark, "--sourcepos", *(x for e in EXTENSIONS for x in ("-e", e))]
    # A cmark that hangs would hold every doc save's answer and the watch, which wait on it.
    try:
        out = subprocess.run(args, input=text, capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        raise RuntimeError("cmark-gfm did not answer within 10 s") from None
    if out.returncode:
        said = out.stderr.decode(errors="replace").strip()
        raise RuntimeError(f"cmark-gfm exited {out.returncode}: {said or 'it said nothing'}")
    return out.stdout.decode()
