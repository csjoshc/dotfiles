"""A note and its thoughts as Markdown, for the owner to take out of av.

The note is exported as it is, front matter included. With thoughts asked for, it ends in one line
end, then an empty line, a rule, and each thought that is not dismissed, in the file's order: its
quote as a block quote (a thought on the whole note has none), then each message by who spoke. A
picture cannot be exported as Markdown, so a sketch a message of riddle's carries goes out as its
title and data in text; a drawing goes out as its steps' captions. An answer that holds thoughts
ends in one line end.

On the page a thought's text is plain text, so every text of the thoughts file (a message, a
quote, a sketch's strings, a drawing's captions) is written for a CommonMark or GFM reader to show
its characters as they are. Left as it is, the agent's words would be live markup wherever the
owner pastes the export. A character that would start markup gets a backslash, and more get one
than any one place needs: a backslash before a mark that needed none still shows the mark. A
line's first blank goes out as its entity, and a blank is what the renderer takes for one. Behind a
space or a tab a line is a code block where a block starts. cmark-gfm also takes U+000B and U+000C
for blanks before the second row of a table, where a form feed and `-` under a line of text would
be a table. A text's lines that hold something go out with a hard line break between two, so a
message stays one paragraph and no line of it starts a block. A quote keeps its lines, each after
`> `.

A reader may still turn a bare address into a link by itself. That is accepted, since the address
reads the same as text: an e-mail address under GFM is one. cmark-gfm finds `scheme://` and `www.`
in the source, though, and would show the backslashes inside such an address, so those two starts
are escaped too.

Nothing is mutated: `markdown` reads plain dicts of a thoughts file, version 1, and answers a
string.
"""

import re
import xml.etree.ElementTree as ET
from typing import Any

_KINDS = {"chart": "Chart", "flow": "Flow", "compare": "Compare", "stack": "Stack"}

_LINE_END = re.compile(r"\r\n?|\n")
# Live wherever it stands: an escape, a code span or fence, emphasis, a link, HTML, an entity, a
# strikethrough, a table cell, and what starts a bare address (`://`, `www.`).
_MARK = re.compile(r"[\\`*_\[\]<&~|]|:(?=//)|(?<=www)\.", re.IGNORECASE)
# Live where a line starts: a numbered item (`3.5` is none), a bullet, a rule, a setext underline,
# a heading, a block quote, a table's second row. The match ends where the backslash goes.
_START = re.compile(r"^(?:\d+(?=[.)](?:[ \t]|$))|(?=[-+=#>:]))")


def markdown(note: str, thoughts: list[dict], with_thoughts: bool) -> str:
    """The note alone, or the note, a rule, and each thought that is not dismissed."""
    if not with_thoughts:
        return note
    parts = []
    for thought in thoughts:
        if thought.get("state") == "dismissed":
            continue
        quote = thought.get("quote")
        if quote:
            parts.append("\n".join(f"> {_line(line)}" for line in _LINE_END.split(quote)))
        for message in thought.get("messages", []):
            by = "riddle" if message.get("by") == "riddle" else "You"
            parts.append(f"**{by}:** {_plain(message['text'])}")
            if by == "riddle" and message.get("sketch") is not None:
                parts.append(_sketch(message["sketch"]))
    if not parts:
        return note
    # Line ends come off the note, LF or CRLF, and off the last part: one stands before the empty
    # line and the rule, and exactly one ends the answer.
    answer = note.rstrip("\r\n") + "\n\n---" + "".join(f"\n\n{part}" for part in parts)
    return answer.rstrip("\r\n") + "\n"


def _plain(text: str) -> str:
    """`text` as one paragraph's lines: those that hold something, a hard line break between two."""
    return "\\\n".join(_line(line) for line in _LINE_END.split(text) if line.strip(" \t"))


def _line(line: str) -> str:
    """One line of a text, written so that no mark in it is live and it starts no block."""
    line = _MARK.sub(r"\\\g<0>", line)
    if line.strip(" \t") and line[0] in " \t\x0b\x0c":
        # Behind a blank it is a code block where a block starts, or a table's second row. A reader
        # shows the entity as the blank, and no block starts with one.
        return f"&#{ord(line[0])};{line[1:]}"
    return _START.sub(r"\g<0>\\", line)


def _sketch(sketch: dict[str, Any]) -> str:
    """A sketch as text: a title line, then its data in the form its kind carries."""
    kind = sketch["kind"]
    if kind == "drawing":
        return _drawing(sketch.get("svg", ""))
    lines = [_titled(_KINDS[kind], sketch)]
    if kind == "chart":
        unit = f" {_plain(sketch['unit'])}" if sketch.get("unit") else ""
        lines += [f"- {_plain(p['label'])}: {p['value']}{unit}" for p in sketch.get("points", [])]
    elif kind == "flow":
        lines += [f"{n}. {_plain(step)}" for n, step in enumerate(sketch.get("steps", []), 1)]
    elif kind == "compare":
        lines += [f"- {_plain(c['label'])}: {'; '.join(_plain(str(i)) for i in c.get('items', []))}"
                  for c in sketch.get("columns", [])]
    else:  # stack
        lines += [f"- {_plain(f['call'])}"
                  + (f" returns {_plain(f['returns'])}" if "returns" in f else "")
                  for f in sketch.get("frames", [])]
    return "\n".join(lines)


def _titled(name: str, sketch: dict[str, Any]) -> str:
    """`Name: <title>` with a title, `Name` without one."""
    return f"{name}: {_plain(sketch['title'])}" if sketch.get("title") else name


def _drawing(svg: str) -> str:
    """`Drawing`, then one numbered line for each step; `Drawing` alone with no step.

    A step is a number that one or more elements carry as `data-step`. Its caption is the first
    `data-caption` that is not empty among them, in the order of the SVG.
    """
    lines = ["Drawing"]
    captions: dict[int, str] = {}
    for el in ET.fromstring(svg).iter():
        if "data-step" in el.attrib:
            step = int(el.attrib["data-step"])
            captions[step] = captions.get(step) or el.attrib.get("data-caption", "")
    lines += [f"{step}. {_plain(caption)}" for step, caption in sorted(captions.items())]
    return "\n".join(lines)
