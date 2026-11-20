"""A note and its thoughts as Markdown, for the owner to take out of av.

The note is exported as it is, front matter included. With thoughts asked for, it ends in one line
end, then an empty line, a rule, and each thought that is not dismissed, in the file's order: its
quote as a block quote (a thought on the whole note has none), then each message by who spoke. A
picture cannot be exported as Markdown, so a sketch a message of riddle's carries goes out as its
title and data in text; a drawing goes out as its steps' captions. An answer that holds thoughts
ends in one line end.

Nothing is escaped and nothing is mutated: `markdown` reads plain dicts of a thoughts file,
version 1, and answers a string.
"""

import re
import xml.etree.ElementTree as ET
from typing import Any

_KINDS = {"chart": "Chart", "flow": "Flow", "compare": "Compare", "stack": "Stack"}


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
            parts.append("\n".join(f"> {line}" for line in re.split(r"\r\n?|\n", quote)))
        for message in thought.get("messages", []):
            by = "riddle" if message.get("by") == "riddle" else "You"
            parts.append(f"**{by}:** {message['text']}")
            if by == "riddle" and message.get("sketch") is not None:
                parts.append(_sketch(message["sketch"]))
    if not parts:
        return note
    # Line ends come off the note, LF or CRLF, and off the last part: one stands before the empty
    # line and the rule, and exactly one ends the answer.
    answer = note.rstrip("\r\n") + "\n\n---" + "".join(f"\n\n{part}" for part in parts)
    return answer.rstrip("\r\n") + "\n"


def _sketch(sketch: dict[str, Any]) -> str:
    """A sketch as text: a title line, then its data in the form its kind carries."""
    kind = sketch["kind"]
    if kind == "drawing":
        return _drawing(sketch.get("svg", ""))
    lines = [_titled(_KINDS[kind], sketch)]
    if kind == "chart":
        unit = f" {sketch['unit']}" if sketch.get("unit") else ""
        lines += [f"- {p['label']}: {p['value']}{unit}" for p in sketch.get("points", [])]
    elif kind == "flow":
        lines += [f"{n}. {step}" for n, step in enumerate(sketch.get("steps", []), 1)]
    elif kind == "compare":
        lines += [f"- {c['label']}: {'; '.join(str(i) for i in c.get('items', []))}"
                  for c in sketch.get("columns", [])]
    else:  # stack
        lines += [f"- {f['call']}" + (f" returns {f['returns']}" if "returns" in f else "")
                  for f in sketch.get("frames", [])]
    return "\n".join(lines)


def _titled(name: str, sketch: dict[str, Any]) -> str:
    """`Name: <title>` with a title, `Name` without one."""
    return f"{name}: {sketch['title']}" if sketch.get("title") else name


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
    lines += [f"{step}. {caption}" for step, caption in sorted(captions.items())]
    return "\n".join(lines)
