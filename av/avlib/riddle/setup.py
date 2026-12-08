"""The setup of a riddle note, the `riddle:` block of its front matter: whether a note has one,
what it says, the front matter with one key set, and adding the block to a plain note.

No YAML is parsed. The plain shape is the whole grammar: a line `riddle:` with nothing after the
colon, then lines of two spaces, a key, a colon and a one-line value, with blank lines and comment
lines among them, up to the next line at column 0. A value is bare, in single quotes (two of them
are one inside) or in double quotes (a backslash escapes a double quote and itself, nothing else).
A block of any other shape reads as not editable, and the owner edits the front matter in the note.
Nothing here reads or writes a file: `block` answers the save that adds one, which the route makes
through `avlib.edit.put_block`, the doc-save guards being the only write path.
The defaults of persona, voice and eagerness are fresh: nothing in the repo defined them before.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NamedTuple

from avlib.render import FRONT_MATTER
from avlib.riddle.checks import Refused

KEYS = ("goal", "tell", "persona", "voice", "eagerness")
# What the page shows for a key the note leaves out: the riddle agent's defaults. The note's own
# value, when it has one, is the effective one.
DEFAULTS = {
    "persona": "a careful engineer",
    "voice": "plain and direct",
    "eagerness": "when it matters",
}
_LONGEST = 500  # the characters one value may hold

# The key at column 0. `riddle:x` is a word to YAML, not a key.
_RIDDLE = re.compile(r"riddle:(?:[ \t].*)?")
# A line of the block: two spaces, a key, a colon, then nothing or a space and a value.
_ENTRY = re.compile(r"  (\w[^:]*):(?:[ \t]+(.*))?")
# A list item. `---` is not one.
_ITEM = re.compile(r" *-(?:[ \t]|$)")
# A value in quotes: group 1 is what double quotes hold, group 2 what single quotes hold.
_QUOTED = re.compile(r'"((?:[^"\\]|\\["\\])*)"' "|" r"'((?:[^']|'')*)'")
# Where a comment starts in a value's text outside its quotes.
_COMMENT = re.compile(r"(?:^|[ \t])#")
# A value written without quotes: nothing in it opens a quote, a comment, a list or a mapping to a YAML reader.
_BARE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9 _.,'()/-]*[A-Za-z0-9_.,'()/-])?")
# What a YAML reader refuses anywhere in a document, in quotes too: a control character other than a tab,
# half a surrogate pair, which no file holds, U+FFFE and U+FFFF. One in a value would cost the note every
# key of its front matter in any reader but this one.
_UNREADABLE = re.compile(r"[^\t\x20-\x7e\x85\xa0-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_SHAPE = "a setup line is not two spaces, a key, a colon and a one-line value"


@dataclass(frozen=True)
class Setup:
    """A note's setup as it stands, and what a save of it is handed."""

    values: dict[str, str]  # the keys of KEYS the block has, each as the owner means it: quotes taken off
    editable: bool  # the block is the plain shape
    why: str  # when it is not, one sentence saying what is in the way
    lines: str  # the front matter's lines: "1-6"
    front: str  # the front matter as it stands in the file: LF line ends, and none after the closing ---


class _Block(NamedTuple):
    last: int  # the index of the block's last line: a new key's line goes after it
    at: dict[str, int]  # the index of the line of each key of KEYS the block has
    values: dict[str, str]  # what each of those keys says
    why: str  # "" for the plain shape, else the first thing in the way


def is_riddle(note: bytes) -> bool:
    """The note is UTF-8 text with front matter, and in it a key `riddle` at column 0. This is the
    one test of a riddle note: a note of other bytes is none, since every act refuses it."""
    try:
        note.decode()
    except UnicodeDecodeError:
        return False
    return read(note) is not None


def read(note: bytes) -> Setup | None:
    """The note's setup, or None when the note is not a riddle note."""
    front = _front(note)
    if front is None or (block := _block(front.split("\n"))) is None:
        return None
    return Setup(block.values, not block.why, block.why, f"1-{body_line(note)}", front)


def body_line(note: bytes) -> int:
    """The line number of the front matter's closing `---`, or 0 with no front matter."""
    front = _front(note)
    return 0 if front is None else front.count("\n") + 1


def with_key(front: str, key: str, value: str) -> str:
    """`front` with that one key of the block set, and every other byte as it was. An empty value
    takes the key's line away; a key the block lacks gets a line after the block's last."""
    if key not in KEYS:
        raise Refused(f"setup has no key {key}")
    if "\n" in value or "\r" in value:
        raise Refused("a setup value is one line")
    if _UNREADABLE.search(value):
        raise Refused("a setup value holds a character a YAML reader refuses")
    if len(value) > _LONGEST:
        raise Refused(f"a setup value holds at most {_LONGEST} characters")
    lines = front.split("\n")
    block = _block(lines)
    if block is None:
        raise Refused("the front matter has no riddle: block")
    if block.why:
        raise Refused(block.why)
    line = [f"  {key}: {_written(value)}"] if value else []
    if key in block.at:
        lines[block.at[key] : block.at[key] + 1] = line
    else:
        lines[block.last + 1 : block.last + 1] = line
    return "\n".join(lines)


def shown(note: bytes) -> dict[str, Any] | None:
    """The setup as a page is sent it: its values, whether it may be edited and why not, and the
    defaults of the keys that have one. None for a note that is no riddle note."""
    found = read(note)
    if found is None:
        return None
    return {"values": found.values, "editable": found.editable, "why": found.why, "defaults": DEFAULTS}


def block(text: str) -> tuple[str, str, str]:
    """The block save that gives a plain note a `riddle:` block: (lines, was, text), as
    `avlib.edit.put_block` takes them, with `was` empty and the text inserted before one line.

    A note with no front matter gets `---`, `riddle:` and `---` before its first line; one with
    front matter and no block gets `riddle:` before the closing line. The block's defaults are
    not written: the page shows them for the keys the note leaves out. `text` is LF lines with no
    byte-order mark, as `avlib.edit.read` answers it. A note that is already a riddle note is
    refused."""
    raw = text.encode()
    if read(raw) is not None:
        raise Refused("the note is already a riddle note")
    closing = body_line(raw)
    return (str(closing), "", "riddle:") if closing else ("1", "", "---\nriddle:\n---")


def _front(note: bytes) -> str | None:
    """The front matter from its first `---` to its closing `---`, each line ended by LF and none
    after the last, or None with no front matter. A byte-order mark before it is no part of it:
    the match may hold one (render.FRONT_MATTER), and the file keeps it when a save writes."""
    found = FRONT_MATTER.match(note)
    if not found:
        return None
    # Bytes that are not UTF-8 read as U+FFFD, so such a note still reads and no call here raises.
    # A lone CR ends a line too, as it does for the renderer that numbers the note's lines.
    text = re.sub(r"\r\n?", "\n", found[0].decode("utf-8", "replace"))
    return text.removeprefix("\ufeff").removesuffix("\n")


def _block(lines: list[str]) -> _Block | None:
    """The block in the front matter's `lines`, or None when no line is the `riddle:` key."""
    starts = [at for at, line in enumerate(lines) if _RIDDLE.fullmatch(line)]
    if not starts:
        return None
    start = last = starts[0]
    at_key: dict[str, int] = {}
    values: dict[str, str] = {}
    wrong = [] if lines[start].rstrip(" \t") == "riddle:" else ["something follows riddle: on its line"]
    if len(starts) > 1:
        wrong.append("the front matter has more than one riddle: block")
    for at, line in _inside(lines, start):
        last = at
        if line.lstrip(" \t").startswith("#"):
            continue
        try:
            key, value = _entry(line)
        except Refused as refusal:
            wrong.append(str(refusal))
            continue
        if key in KEYS:  # any other key is left alone
            if key in at_key:
                wrong.append(f"the setup has more than one {key} line")
            at_key[key], values[key] = at, value
    return _Block(last, at_key, values, wrong[0] if wrong else "")


def _inside(lines: list[str], start: int) -> Iterator[tuple[int, str]]:
    """The lines under the `riddle:` line at `start`, each with its index, up to the next key at
    column 0. A blank line and a comment at column 0 are passed over: neither ends the block for a
    YAML reader, and neither is its last line. A list item at column 0 is the block's, as YAML has it."""
    for at in range(start + 1, len(lines)):
        line = lines[at]
        if not line.strip(" \t") or line.startswith("#"):
            continue
        if line[0] not in " \t" and not _ITEM.match(line):
            return
        yield at, line


def _entry(line: str) -> tuple[str, str]:
    """The key and the value of one line of the block, or Refused with what about it is not plain."""
    if line.startswith("   "):
        raise Refused("a setup line is indented deeper than two spaces")
    if _ITEM.match(line):
        raise Refused("a setup line is a list item")
    entry = _ENTRY.fullmatch(line)
    if not entry:
        raise Refused(_SHAPE)
    return entry[1].rstrip(" \t"), _value((entry[2] or "").rstrip(" \t"))


def _value(written: str) -> str:
    """What a value says: its text when bare, and what its quotes hold when quoted."""
    if written[:1] in ("|", ">"):
        raise Refused("a setup value is a block scalar (| or >)")
    quoted = _QUOTED.match(written)
    if written[:1] in ('"', "'") and not quoted:
        raise Refused(_SHAPE)  # a quote that does not close on its line, or an escape the plain shape lacks
    after = written[quoted.end() :] if quoted else written
    if _COMMENT.search(after):
        raise Refused("a comment follows a setup value")
    if not quoted:
        return written
    if after:
        raise Refused(_SHAPE)
    if quoted[1] is not None:
        return re.sub(r"\\(.)", r"\1", quoted[1])
    return quoted[2].replace("''", "'")


def _written(value: str) -> str:
    """A value as its line holds it: as it is when bare, else in double quotes."""
    if _BARE.fullmatch(value):
        return value
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'
