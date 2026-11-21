"""The note's words as av's page shows them, and where a quote stands in them.

A thought is about words of the note, and those are what the page shows, not the markdown source.
`shown` reads the HTML `avlib.render.render_bytes` wrote and `find` looks for a quote in what it
answered. Both are pure: the caller renders and hands the HTML in as a string.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from html.parser import HTMLParser

# A block's `data-sourcepos`, as cmark-gfm writes it: <line>:<column>-<line>:<column>.
_PLACE = re.compile(r"(\d+):\d+-(\d+):(\d+)")
# What a quote copied from the markdown source holds and the page never shows as words: a fence
# line, a list number at the start of a line, and a link's address (its text is group 1).
# An address may hold one pair of brackets of its own, as a wiki link does.
_UNSHOWN = re.compile(r"^[ \t]*(?:```|~~~).*$|^[ \t]*\d+[.)][ \t]+|!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)", re.M)
# The first number of lines as a thought has them, "12" or "12-14". One of ten digits or more is the
# line of no note and is not read: `int` refuses a number of thousands of digits.
_FIRST_LINE = re.compile(r"[0-9]{1,9}(?![0-9])")
# White space as Unicode lists it (White_Space), written out so that the page's rule names the same
# characters (SPACE in av/client/riddle/lib/quote.js): `str.isspace` takes four controls more.
_SPACE = re.compile(r"[\t-\r \x85\xa0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]")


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


def shown(html: str, after_line: int = 0) -> Blocks:
    """The note's words in reading order, without the blocks that end at or before `after_line`.

    The caller passes the front matter's last line, since av renders the front matter as a code block.
    A run of white space alone is no block, and text under no element that names its lines is left out.
    The answer is the list of the blocks, and it holds their letters for every `find` in it.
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
    return Blocks(blocks)


def _lettered(text: str) -> list[tuple[str, int]]:
    """Each letter and digit of `text`, lower-cased, with where its character stands in `text`."""
    return [(low, at) for at, char in enumerate(text) for low in char.lower() if low.isalnum()]


def _written(text: str) -> list[tuple[str, int]]:
    """Each character of `text` that is no white space, as it is, with where it stands in `text`."""
    return [(char, at) for at, char in enumerate(text) if not _SPACE.match(char)]


def letters(text: str) -> str:
    """The letters and digits of `text`, lower-cased, and nothing else: what a quote is matched by."""
    return "".join(low for low, _ in _lettered(text))


def _wanted(quote: str) -> tuple[str, bool]:
    """What a quote is matched by, and whether that is its letters.

    A quote with no letter or digit (a passage of emoji, a line of symbols) is matched by every
    character of it that is no white space, each as it is.
    """
    lettered = letters(quote)
    return (lettered, True) if lettered else ("".join(char for char, _ in _written(quote)), False)


class Blocks(list[Block]):
    """The blocks of a note with their letters, built once for every quote looked for in them.

    It reads as the list of its blocks. The letters are of the blocks it was made of, so it is not
    changed after: `find` builds them for any other list.
    """

    def __init__(self, blocks: Iterable[Block] = ()) -> None:
        super().__init__(blocks)
        # Each letter of the note in order: the block it is in, and where its character stands there.
        self.held = [(low, index, at) for index, block in enumerate(self) for low, at in _lettered(block.text)]
        self.letters = "".join(low for low, _, _ in self.held)

    @cached_property
    def written(self) -> tuple[list[tuple[str, int, int]], str]:
        """As `held` and `letters`, of every character that is no white space.

        Built for the first quote that has no letter: few notes are asked for one.
        """
        held = [(char, index, at) for index, block in enumerate(self) for char, at in _written(block.text)]
        return held, "".join(char for char, _, _ in held)


def find(blocks: list[Block], quote: str, lines: str = "") -> Found | None:
    """Where the quote stands in the blocks, or None when it is not there.

    The match is by letters alone over the blocks in order: case, spacing and marks never decide, a
    quote may run from one block into the next. A quote with no letter is matched by its characters
    that are no white space (`_wanted`). A match on exactly the given lines wins, for the
    quote as shown and then for the quote read as markdown source. With none there, the match whose
    first line is nearest the first line given wins, and the earlier one in the note when two are as
    near: among the matches of the quote as shown, and among those of the quote read as source only
    when it is nowhere as shown. With no lines, or none whose first number can be read, the first
    match wins.
    """
    note = blocks if isinstance(blocks, Blocks) else Blocks(blocks)
    given = _FIRST_LINE.match(lines)
    nearest = None
    readings = (quote, _UNSHOWN.sub(lambda found: found[1] or "", quote))
    for want, by_letters in dict.fromkeys(_wanted(reading) for reading in readings):
        if not want:  # a reading of white space alone, or of nothing, stands nowhere
            continue
        held, string = (note.held, note.letters) if by_letters else note.written
        others = []  # the matches of this reading of the quote, none of them on the given lines
        first = string.find(want)
        while first >= 0:
            match = _match(note, held[first], held[first + len(want) - 1])
            if not given or match.lines == lines:
                return match
            others.append(match)
            first = string.find(want, first + 1)
        if given and others and nearest is None:
            nearest = _nearest(others, int(given[0]))
    return nearest


def _nearest(matches: list[Found], line: int) -> Found:
    """The match whose first line is nearest `line`: the first of them when two are as near."""
    return min(matches, key=lambda match: abs(int(match.lines.partition("-")[0]) - line))


def _with_marks(text: str, end: int) -> int:
    """Where what ends at `end` in `text` ends once the combining marks that follow it are taken.

    The page's rule takes the same ones (`withMarks` in av/client/riddle/lib/quote.js).
    """
    while end < len(text) and unicodedata.category(text[end]).startswith("M"):
        end += 1
    return end


def _match(note: Blocks, first: tuple[str, int, int], last: tuple[str, int, int]) -> Found:
    """The words from one matched character to another, each as `Blocks` holds it, and their lines."""
    (_, start_block, start), (_, end_block, end) = first, last
    touched = note[start_block : end_block + 1]
    # The note's own text from the first matched character to the last, with the combining marks
    # that follow the last one: an accent written after its letter is no letter, and is part of it.
    # Where the match crosses blocks, one space stands between their parts, in place of any white
    # space at their ends. The end is cut first: with one block both cuts are of the same text.
    parts = [block.text for block in touched]
    parts[-1] = parts[-1][: _with_marks(parts[-1], end + 1)]
    parts[0] = parts[0][start:]
    # From the block that starts first to the one that ends last, as the page names the lines of a
    # selection (sourceLines in av/client/capture.js): it shows a footnote at its end, and the file
    # has it higher up.
    named = [int(line) for block in touched for line in block.lines.split("-")]
    return Found(_span(min(named), max(named)), " ".join(part.strip() for part in parts))
