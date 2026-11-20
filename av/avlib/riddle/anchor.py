"""The note's words as av's page shows them, and where a quote stands in them.

A thought is about words of the note, and those are what the page shows, not the markdown source.
`shown` reads the HTML `avlib.render.render_markdown` wrote and `find` looks for a quote in what it
answered. Both are pure: the caller renders and hands the HTML in as a string.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser

# A block's `data-sourcepos`, as cmark-gfm writes it: <line>:<column>-<line>:<column>.
_PLACE = re.compile(r"(\d+):\d+-(\d+):(\d+)")
# What a quote copied from the markdown source holds and the page never shows as words: a fence
# line, a list number at the start of a line, and a link's address (its text is group 1).
# An address may hold one pair of brackets of its own, as a wiki link does.
_UNSHOWN = re.compile(r"^[ \t]*(?:```|~~~).*$|^[ \t]*\d+[.)][ \t]+|!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)", re.M)


@dataclass(frozen=True)
class Block:
    """One run of text of one block: the source lines the block names ("12", or "12-14") and its text."""

    lines: str
    text: str


@dataclass(frozen=True)
class Found:
    """Where a quote stands: the lines of the blocks it is in, and the quote as the note has it."""

    lines: str
    words: str


def _span(first: int, last: int) -> str:
    """Lines as a block names them: "12", or "12-14"."""
    return f"{first}" if first == last else f"{first}-{last}"


class _Page(HTMLParser):
    """Each run of text of the page, with the `data-sourcepos` of the nearest element above it.

    cmark-gfm closes every element it opens (`<br />`), so the open elements are a stack.
    """

    def __init__(self) -> None:
        super().__init__()
        self.above: list[str | None] = []  # the data-sourcepos of each open element
        self.text = ""
        self.runs: list[tuple[str | None, str]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        place = dict(attrs).get("data-sourcepos")
        if place is not None:
            # A nested block ends the run of the block around it, whose text after it is a new run.
            self._end_run()
        self.above.append(place)

    def handle_endtag(self, tag: str) -> None:
        if self.above[-1] is not None:
            self._end_run()
        self.above.pop()

    def handle_data(self, data: str) -> None:
        self.text += data

    def _end_run(self) -> None:
        nearest = next((place for place in reversed(self.above) if place is not None), None)
        self.runs.append((nearest, self.text))
        self.text = ""


def shown(html: str, after_line: int = 0) -> list[Block]:
    """The note's words in reading order, without the blocks that end at or before `after_line`.

    The caller passes the front matter's last line, since av renders the front matter as a code block.
    A run of white space alone is no block, and text under no element that names its lines is left out.
    """
    page = _Page()
    page.feed(html)
    page.close()
    blocks = []
    for place, text in page.runs:
        found = _PLACE.fullmatch(place or "")
        if not found or not text.strip():
            continue
        # A block that ends at column 0 ends with the line before (sourceLines in av/client/capture.js).
        first, last = int(found[1]), int(found[2]) - (found[3] == "0")
        if last > after_line:
            blocks.append(Block(_span(first, last), text))
    return blocks


def _lettered(text: str) -> list[tuple[str, int]]:
    """Each letter and digit of `text`, lower-cased, with where its character stands in `text`."""
    return [(low, at) for at, char in enumerate(text) for low in char.lower() if low.isalnum()]


def letters(text: str) -> str:
    """The letters and digits of `text`, lower-cased, and nothing else: what a quote is matched by."""
    return "".join(low for low, _ in _lettered(text))


def find(blocks: list[Block], quote: str, lines: str = "") -> Found | None:
    """Where the quote stands in the blocks, or None when it is not there.

    The match is by letters alone over the blocks in order: case, spacing and marks never decide, a
    quote may run from one block into the next. Prefer a match on the given lines, otherwise the
    first match. In either case prefer the quote as shown to one copied from markdown source.
    """
    # Each letter of the note in order: the block it is in, and where its character stands there.
    held = [(low, index, at) for index, block in enumerate(blocks) for low, at in _lettered(block.text)]
    note = "".join(low for low, _, _ in held)
    fallback = None
    for want in dict.fromkeys((letters(quote), letters(_UNSHOWN.sub(lambda found: found[1] or "", quote)))):
        first = note.find(want) if want else -1
        while first >= 0:
            match = _match(blocks, held, first, first + len(want) - 1)
            if not lines or match.lines == lines:
                return match
            if fallback is None:
                fallback = match
            first = note.find(want, first + 1)
    return fallback


def _match(blocks: list[Block], held: list[tuple[str, int, int]], first: int, last: int) -> Found:
    (_, start_block, start), (_, end_block, end) = held[first], held[last]
    touched = blocks[start_block : end_block + 1]
    # The note's own text from the first matched character to the last. Where the match crosses
    # blocks, one space stands between their parts, in place of any white space at their ends.
    # The end is cut first: with one block both cuts are of the same text.
    parts = [block.text for block in touched]
    parts[-1] = parts[-1][: end + 1]
    parts[0] = parts[0][start:]
    # From the block that starts first to the one that ends last, as the page names the lines of a
    # selection (sourceLines in av/client/capture.js): it shows a footnote at its end, and the file
    # has it higher up.
    named = [int(line) for block in touched for line in block.lines.split("-")]
    return Found(_span(min(named), max(named)), " ".join(part.strip() for part in parts))
