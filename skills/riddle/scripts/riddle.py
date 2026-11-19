#!/usr/bin/env python3
"""Keeps a note's riddle thoughts beside it and writes the page that shows them under the note.

The note stays as its writer typed it. `<note>.riddle.json` holds the thoughts and
`<note>.riddle.html` is the page `av page` opens: it reads the note and the thoughts each time it
loads, so an edit to either shows at the next reload.
"""

from __future__ import annotations

import argparse
import html
import json
import math
import os
import re
import sys
import xml.etree.ElementTree as ET
from collections.abc import Callable
from pathlib import Path
from typing import Any

TEMPLATES = Path(__file__).parent.parent / "templates"
# Shapes and text only: the drawing is put into a page, so nothing that runs or loads may pass.
TAGS = frozenset(
    "svg g path line polyline polygon rect circle ellipse text tspan title desc defs marker use".split()
)
# A value that could reach outside the drawing: a CSS escape (it can spell url( or //), an absolute
# or protocol-relative address, a script address, or a url() that is not a #fragment.
LOADS = re.compile(r"\\|//|javascript:|url\((?!#)")
CHARTS = ("bar", "line", "pie", "dot")
# The page keeps this many thoughts open under a note; see _retire.
OPEN = 5
FRONT_MATTER = re.compile(r"\A---[ \t]*\r?\n.*?^---[ \t]*(?:\r?\n|\Z)", re.S | re.M)
# What the page never shows as the note's words: fence lines, list numbers and a link's address.
# An address may hold one pair of brackets of its own, as a wiki link does.
UNSHOWN = re.compile(r"^[ \t]*(?:```|~~~).*$|^[ \t]*\d+[.)][ \t]+|!?\[([^\]]*)\]\((?:[^()]|\([^()]*\))*\)", re.M)
# The page is HTML, so a drawing is kept without namespace prefixes.
ET.register_namespace("", "http://www.w3.org/2000/svg")
ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")


class Rejected(ValueError):
    """The answer breaks a rule the page, or the way of answering, depends on."""


# --- small checks, named for what the message says -----------------------------------------------


def _keys(given: Any, what: str, needs: tuple[str, ...], takes: tuple[str, ...] = ()) -> dict[str, Any]:
    if not isinstance(given, dict):
        raise Rejected(f"{what} must be an object")
    for key in needs:
        if key not in given:
            raise Rejected(f"{what} needs {key}")
    for key in given:
        if key not in needs + takes:
            raise Rejected(f"{what} does not take {key}")
    return given


def _text(value: Any, what: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise Rejected(f"{what} must be text")
    return value


def _listed(value: Any, what: str, least: int, most: int) -> list[Any]:
    if not isinstance(value, list) or not least <= len(value) <= most:
        raise Rejected(f"{what} must list {least} to {most}")
    return value


def _number(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise Rejected(f"{what} must be a finite number")
    return value


# --- drawings ------------------------------------------------------------------------------------


def _local(name: str) -> str:
    return name.rsplit("}", 1)[-1]


def _steps(value: str, what: str) -> list[int]:
    try:
        return [int(part) for part in value.split(",") if part.strip()]
    except ValueError as err:
        raise Rejected(f"{what} must be whole numbers, got {value!r}") from err


def _safe(element: ET.Element) -> None:
    tag = _local(element.tag)
    if tag not in TAGS:
        raise Rejected(f"<{tag}> is not allowed: shapes and text only")
    for name, value in element.attrib.items():
        attr = _local(name).lower()
        if attr.startswith("on"):
            raise Rejected(f"event handler {attr} is not allowed")
        if attr.startswith("data-"):
            continue  # read as text by the page, never as style or an address
        if attr == "href" and not value.startswith("#"):
            raise Rejected(f"href must point inside the drawing, got {value!r}")
        if LOADS.search("".join(value.lower().split()).replace("'", "").replace('"', "")):
            raise Rejected(f"{attr} must not load anything from outside the drawing")


def _parse(svg: str) -> ET.Element:
    if "<!DOCTYPE" in svg.upper() or "<!ENTITY" in svg.upper():
        raise Rejected("a DOCTYPE or entity declaration is not allowed")
    try:
        root = ET.fromstring(svg)
    except ET.ParseError as err:
        raise Rejected(f"not well-formed XML: {err}") from err
    if root.tag != "{http://www.w3.org/2000/svg}svg" or "viewBox" not in root.attrib:
        raise Rejected('the root must be <svg xmlns="http://www.w3.org/2000/svg"> with a viewBox')
    return root


def _step(element: ET.Element) -> int:
    """The element's step number, once its fades are known to name earlier steps."""
    raw = element.attrib["data-step"]
    try:
        step = int(raw)
    except ValueError as err:
        raise Rejected(f"data-step must be a whole number, got {raw!r}") from err
    for key in ("data-dim", "data-hide"):
        if any(not 1 <= earlier < step for earlier in _steps(element.attrib.get(key, ""), key)):
            raise Rejected(f"{key} on step {step} must name earlier steps")
    return step


def _staged(root: ET.Element) -> None:
    captioned: set[int] = set()
    seen: set[int] = set()
    for element in root.iter():
        _safe(element)
        if "data-step" not in element.attrib:
            continue
        step = _step(element)
        seen.add(step)
        if element.attrib.get("data-caption"):
            captioned.add(step)
    if seen != set(range(1, len(seen) + 1)):
        raise Rejected(f"steps must run 1..N with no gap, got {sorted(seen)}")
    if missing := sorted(seen - captioned):
        raise Rejected(f"each step needs a data-caption, missing on {missing}")


def drawing(svg: str) -> str:
    """The drawing as checked, or Rejected naming the broken rule.

    Written back from the parsed tree: an HTML parser reads comments and CDATA unlike the XML
    parser that checked them, so the text as given could carry what the check never saw.
    """
    root = _parse(svg)
    _staged(root)
    return ET.tostring(root, encoding="unicode")


# --- sketches: what the page draws from data -----------------------------------------------------


def _titled(given: dict[str, Any], what: str) -> None:
    if "title" in given:
        _text(given["title"], f"{what}'s title")


def _chart(given: Any) -> dict[str, Any]:
    _keys(given, "a chart", ("kind", "type", "points"), ("unit", "title"))
    kind = given["type"]
    if kind not in CHARTS:
        raise Rejected(f"a chart's type must be one of {', '.join(CHARTS)}")
    values = []
    for point in _listed(given["points"], "chart points", 2, 12):
        _text(_keys(point, "a chart point", ("label", "value"))["label"], "a chart point's label")
        values.append(_number(point["value"], "a chart value"))
    if kind in ("bar", "pie") and min(values) < 0:
        raise Rejected(f"a {kind}'s values must not be negative")
    if kind == "pie" and not 2 <= len(values) <= 6:
        raise Rejected("a pie holds 2 to 6 slices")
    if kind == "pie" and sum(values) <= 0:
        raise Rejected("a pie's values must add up to above zero")
    if "unit" in given:
        _text(given["unit"], "a chart's unit")
    _titled(given, "a chart")
    return given


def _flow(given: Any) -> dict[str, Any]:
    _keys(given, "a flow", ("kind", "steps"), ("title",))
    for step in _listed(given["steps"], "flow steps", 2, 7):
        _text(step, "a flow step")
    _titled(given, "a flow")
    return given


def _compare(given: Any) -> dict[str, Any]:
    _keys(given, "a compare", ("kind", "columns"), ("title",))
    for column in _listed(given["columns"], "compare columns", 2, 3):
        _text(_keys(column, "a compare column", ("label", "items"))["label"], "a compare column's label")
        for item in _listed(column["items"], "a compare column's items", 1, 6):
            _text(item, "a compare item")
    _titled(given, "a compare")
    return given


def _stack(given: Any) -> dict[str, Any]:
    _keys(given, "a stack", ("kind", "frames"), ("title",))
    for frame in _listed(given["frames"], "stack frames", 2, 7):
        _text(_keys(frame, "a stack frame", ("call",), ("returns",))["call"], "a stack frame's call")
        if "returns" in frame:
            _text(frame["returns"], "what a stack frame returns")
    _titled(given, "a stack")
    return given


def _drawn(given: Any) -> dict[str, Any]:
    _keys(given, "a drawing", ("kind", "svg"))
    return {"kind": "drawing", "svg": drawing(_text(given["svg"], "a drawing's svg"))}


SKETCHES: dict[str, Callable[[Any], dict[str, Any]]] = {
    "drawing": _drawn,
    "chart": _chart,
    "flow": _flow,
    "compare": _compare,
    "stack": _stack,
}


def sketch(given: Any) -> dict[str, Any]:
    """The sketch as the page will draw it, or Rejected naming the broken rule."""
    if not isinstance(given, dict) or given.get("kind") not in SKETCHES:
        raise Rejected(f"a sketch's kind must be one of {', '.join(SKETCHES)}")
    return SKETCHES[given["kind"]](given)


# --- the note's words ----------------------------------------------------------------------------


def _letters(text: str) -> str:
    """The letters and digits of text as the page shows it, so marks and spacing never decide a match."""
    shown = UNSHOWN.sub(lambda found: found[1] or "", text)
    return "".join(char for char in shown.lower() if char.isalnum())


def anchored(note: str, quote: str) -> bool:
    """Whether the quote's words are in the note. Front matter is the note's setup, not its words."""
    want = _letters(quote)
    return bool(want) and want in _letters(FRONT_MATTER.sub("", note, count=1))


# --- the thoughts beside the note ----------------------------------------------------------------


def _store(note: Path) -> Path:
    return note.with_suffix(".riddle.json")


def _load(note: Path) -> dict[str, Any]:
    store = _store(note)
    if not store.exists():
        return {"thoughts": []}
    try:
        return _kept(json.loads(store.read_text(encoding="utf-8")), store.name)
    except (ValueError, KeyError, TypeError) as err:
        raise Rejected(f"{store.name} is not a file riddle wrote ({err}): move it aside") from err


def _kept(data: Any, name: str) -> dict[str, Any]:
    """A stored file checked like a new answer: a folder from elsewhere can bring its own store."""
    for thought in data["thoughts"]:
        if not isinstance(thought["id"], int) or not isinstance(thought["resolved"], bool):
            raise ValueError(f"thought {thought.get('id')!r} in {name}")
        if thought["quote"] is not None:
            _text(thought["quote"], "a stored quote")
        for message in _listed(thought["messages"], "a stored thought's messages", 1, sys.maxsize):
            _text(message["text"], "a stored message")
            if message["by"] not in ("riddle", "you"):
                raise ValueError(f"a message by {message['by']!r}")
            if "sketch" in message:
                message["sketch"] = sketch(message["sketch"])
    return data


def _save(note: Path, data: dict[str, Any]) -> None:
    store = _store(note)
    # Whole or not at all: the page may load while this runs. A dot-file is one av neither serves nor watches.
    part = store.with_name(f".{store.name}.part")
    part.write_text(json.dumps(data, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(part, store)


def _message(answer: dict[str, Any]) -> dict[str, Any]:
    message: dict[str, Any] = {"by": "riddle", "text": _text(answer["text"], "an answer's text")}
    if "sketch" in answer:
        message["sketch"] = sketch(answer["sketch"])
    return message


def _find(data: dict[str, Any], note: Path, thought_id: int) -> dict[str, Any]:
    for thought in data["thoughts"]:
        if thought["id"] == thought_id:
            return thought
    raise Rejected(f"no thought {thought_id} in {_store(note).name}")


def _retire(thoughts: list[dict[str, Any]]) -> None:
    """Past OPEN open thoughts under passages, resolve the oldest the writer never answered."""
    placed = [thought for thought in thoughts if thought["quote"] is not None and not thought["resolved"]]
    unanswered = [t for t in placed[:-1] if all(message["by"] != "you" for message in t["messages"])]
    for thought in unanswered[: max(0, len(placed) - OPEN)]:
        thought["resolved"] = True


def say(note: Path, answer: Any) -> int:
    """Keep a new thought, under its quote or on the whole note; returns its id."""
    _keys(answer, "an answer", ("text",), ("quote", "sketch"))
    quote = answer.get("quote")
    if quote is not None and not anchored(note.read_text(encoding="utf-8"), _text(quote, "the quote")):
        raise Rejected(f"the quote is not in {note.name}: copy the words from the note")
    data = _load(note)
    thought = {
        "id": max((kept["id"] for kept in data["thoughts"]), default=0) + 1,
        "quote": quote,
        "resolved": False,
        "messages": [_message(answer)],
    }
    data["thoughts"].append(thought)
    _retire(data["thoughts"])
    _save(note, data)
    return thought["id"]


def reply(note: Path, thought_id: int, answer: Any) -> int:
    """Add the writer's words, when given, and the answer to them; the thought is open again."""
    _keys(answer, "an answer", ("text",), ("you", "sketch"))
    data = _load(note)
    thought = _find(data, note, thought_id)
    if "you" in answer:
        thought["messages"].append({"by": "you", "text": _text(answer["you"], "your words")})
    thought["messages"].append(_message(answer))
    thought["resolved"] = False
    _save(note, data)
    return thought_id


def resolve(note: Path, thought_id: int) -> int:
    data = _load(note)
    _find(data, note, thought_id)["resolved"] = True
    _save(note, data)
    return thought_id


def open_page(note: Path) -> Path:
    """Write the page beside the note, from the template; the thoughts are left as they are."""
    _load(note)
    values = {
        "title": html.escape(note.stem),
        "note": html.escape(note.name),
        "store": html.escape(_store(note).name),
        "script": (TEMPLATES / "page.js").read_text(encoding="utf-8"),
    }
    # One pass, so nothing a value holds is read as a second placeholder.
    shown = re.sub(r"\{\{(\w+)\}\}", lambda found: values[found[1]], (TEMPLATES / "page.html").read_text(encoding="utf-8"))
    page = note.with_suffix(".riddle.html")
    page.write_text(shown, encoding="utf-8")
    return page


# --- the command ---------------------------------------------------------------------------------


def _answer(path: Path, svg: Path | None) -> Any:
    try:
        answer = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as err:
        raise Rejected(f"{path.name} is not JSON: {err}") from err
    if svg is not None and isinstance(answer, dict):
        answer["sketch"] = {"kind": "drawing", "svg": svg.read_text(encoding="utf-8").strip()}
    return answer


def _run(args: argparse.Namespace) -> str:
    if args.do == "open":
        return str(open_page(args.note))
    if args.do == "resolve":
        return f"thought {resolve(args.note, args.thought)}"
    answer = _answer(args.answer, args.svg)
    if args.do == "reply":
        return f"thought {reply(args.note, args.thought, answer)}"
    return f"thought {say(args.note, answer)}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    commands = parser.add_subparsers(dest="do", required=True)
    for name, about in (
        ("open", "write <note>.riddle.html beside the note and print its path"),
        ("say", "keep a new thought: {quote?, text, sketch?}"),
        ("reply", "answer in a thought: {you?, text, sketch?}"),
        ("resolve", "fold a thought away"),
    ):
        command = commands.add_parser(name, help=about)
        command.add_argument("note", type=Path)
        if name in ("reply", "resolve"):
            command.add_argument("thought", type=int)
        if name in ("say", "reply"):
            command.add_argument("answer", type=Path, help="a JSON file")
            command.add_argument("--svg", type=Path, help="a drawing to attach as the answer's sketch")
    try:
        print(_run(parser.parse_args(argv)))
    except (Rejected, OSError) as err:
        print(f"riddle: {err}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
