"""Markdown rendering via cmark-gfm (Brewfile). Raw HTML stays escaped — a rendered
doc can be read by the agent's audience but its markup never runs in the page. Each block says which
lines of the file it is from (`data-sourcepos`), and a comment on it names them (av/client/capture.js)."""

from __future__ import annotations

import re
import shutil
import subprocess
import urllib.parse
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path

EXTENSIONS = ("table", "strikethrough", "autolink", "tasklist", "footnotes")
# YAML front matter (docs/, SKILL.md): markdown alone reads its closing --- as a heading underline.
# A byte-order mark may stand before the first ---: a reader skips it, and so does this one (the
# caller that keeps the bytes writes the BOM back; setup.py takes it off the matched text).
FRONT_MATTER = re.compile(rb"\A(?:\xef\xbb\xbf)?---[ \t]*\r?\n(.*?)^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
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


# --- the files a page shows, and when a change to them has settled -----------------------------
#
# A page is watched by its own file, the local assets it declares, and the asset copies kept beside
# it, each by its own mtime: a change is attributed to the page that reads it, and a page beside it
# is left alone. A directory's total would reload every page of a shared directory for any file in
# it. A page's reload waits until its files are still, so a burst of writes is one reload. Build
# directories below a page are not watched: their churn is the build's, not a change to the page.


@dataclass
class Watch:
    """What is kept of one page: each file it shows with the mtime last seen, and whether a change
    is waiting for a quiet round to be sent as one reload."""

    files: dict[Path, float] = field(default_factory=dict)
    changed: bool = False
    quiet: int = 0  # rounds since a file last moved


# What a page may load beside itself, by the tag and attribute that name it: the files a page is
# watched by, besides its own. A page is not watched by its whole directory, so a file another page
# writes beside it is no change to this one.
_ASSET_REFS = {
    ("script", "src"), ("link", "href"), ("img", "src"), ("source", "src"), ("video", "src"),
    ("video", "poster"), ("audio", "src"), ("iframe", "src"), ("object", "data"), ("embed", "src"),
}
# Bytes of a page read to find what it loads: markup, and the files it names are near the head.
_ASSET_SCAN = 1 << 20
# Directory names whose files a build wrote: a page shows its sources, and a rebuild of these is no
# change to what it shows. A page's own file is watched wherever it is; these are below it.
BUILD_DIRS = frozenset({"build", "dist", "node_modules", "__pycache__", "target", "out", "coverage"})
# Rounds a page's files must be still before its one reload is sent: a burst of writes is one reload.
RELOAD_QUIET_ROUNDS = 1


class _Refs(HTMLParser):
    """The files an HTML page names in the tags that load one, as written."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.found: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if value and (tag, name) in _ASSET_REFS:
                self.found.append(value)


def _generated(path: Path, root: Path) -> bool:
    """Whether `path` is under a build directory below `root`: what a build wrote, not a source."""
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return False  # outside the page's directory: nothing of the page's is built there
    return any(part in BUILD_DIRS for part in parts[:-1])


def _declared(path: Path) -> list[Path]:
    """The files beside `path` that it loads, as it names them: local and not under a build
    directory, whose churn is the build's and not the page's."""
    try:
        with path.open(errors="replace") as f:
            text = f.read(_ASSET_SCAN)
    except OSError:
        return []
    refs = _Refs()
    try:
        refs.feed(text)
        refs.close()
    except Exception:
        pass  # a half-written page still declares what was read
    found: list[Path] = []
    for ref in refs.found:
        parts = urllib.parse.urlsplit(ref.strip())
        if parts.scheme or parts.netloc or not parts.path:
            continue  # another origin, or a data:, javascript: or mailto: URL
        target = (path.parent / urllib.parse.unquote(parts.path)).resolve()
        if target != path and not _generated(target, path.parent):
            found.append(target)
    return found


def showing(path: Path) -> dict[Path, float]:
    """The files a page shows, each with its mtime: its own, the ones it declares, and the asset
    copies kept beside it under its own name (a diff page copies a binary there for its link)."""
    files = [path, *_declared(path), *(copy for copy in path.parent.glob(f"{path.stem}-asset-*") if copy.is_file())]
    shown: dict[Path, float] = {}
    for file in files:
        try:
            shown[file] = file.stat().st_mtime
        except OSError:
            continue  # a declared file that is not there: nothing to watch, and no change to tell
    return shown


def moved(watch: Watch, files: dict[Path, float]) -> bool:
    """Whether a file the page shows moved since the watch last saw it. The first sight of a file
    only records it -- a page still being learned is no change to tell of -- and a file no longer
    shown is a change too. `watch.files` is left holding just what is shown."""
    moved = False
    for path, mtime in files.items():
        seen = watch.files.get(path)
        if seen is None:
            watch.files[path] = mtime
        elif seen != mtime:
            watch.files[path] = mtime
            moved = True
    for gone in watch.files.keys() - files.keys():
        del watch.files[gone]
        moved = True
    return moved


def due(watch: Watch, files: dict[Path, float]) -> bool:
    """Note the files a page shows, and answer whether its one reload is due: a change came, and its
    files have been still for RELOAD_QUIET_ROUNDS rounds since."""
    if moved(watch, files):
        watch.changed, watch.quiet = True, 0
    elif watch.changed:
        watch.quiet += 1
    if not watch.changed or watch.quiet < RELOAD_QUIET_ROUNDS:
        return False
    watch.changed = False
    return True
