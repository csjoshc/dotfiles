"""A permission request drawn as the board's card: `card` makes it, or says why the board cannot show the
request whole, and the agent's client then denies it unshown, never cut or reshaped. `invisible` says
which characters the card names by code point, and `_option` picks the once-only option an Allow or a
Deny answers with. Text in, text out: it starts nothing and imports no acp module.
"""

from __future__ import annotations

import difflib
import json
import re
import unicodedata
from typing import Any

CARD_CAP = 8000  # characters of a permission request's detail the board shows; a longer one is denied unshown

# Characters that draw as nothing or as something else, past the control and format ones: Hangul
# fillers, the combining grapheme joiner, the braille blank (Plannotator's list, inbox-launch.md).
_INVISIBLE = frozenset("\u034f\u115f\u1160\u3164\uffa0\u2800")


def invisible(ch: str) -> bool:
    """Whether a character is a control or invisible one, which the board draws by its code point."""
    if ch in _INVISIBLE or 0xFE00 <= ord(ch) <= 0xFE0F or 0xE0100 <= ord(ch) <= 0xE01EF:  # variation selectors
        return True
    category = unicodedata.category(ch)
    return category in ("Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp") or (category == "Zs" and ch != " ")


def _named(text: str, keep: str = "\n\t") -> str:
    """`text` with every control or invisible character but those of `keep` written as ⟨U+XXXX⟩."""
    return "".join(f"⟨U+{ord(ch):04X}⟩" if ch not in keep and invisible(ch) else ch for ch in text)


def _content(item: Any) -> str | None:
    """What the card draws of one item of a tool call's content: a text block as it is, a diff as a
    unified diff; None for any other (an image, a resource, a terminal), which it cannot draw."""
    if not isinstance(item, dict):
        return None
    inner = item.get("content")
    if item.get("type") == "content" and isinstance(inner, dict) and inner.get("type") == "text" and isinstance(inner.get("text"), str):
        return str(inner["text"])
    old, new, path = item.get("oldText"), item.get("newText"), item.get("path")
    if item.get("type") == "diff" and isinstance(path, str) and isinstance(new, str) and (old is None or isinstance(old, str)):
        lines = difflib.unified_diff((old or "").splitlines(), new.splitlines(), "/dev/null" if old is None else path, path, lineterm="")
        return "\n".join(lines) or f"--- {path}\n+++ {path}"
    return None


def _option(options: list[dict[str, Any]], *kinds: str) -> str:
    """The id of the first option of the first of `kinds` the agent offers, else ""."""
    for kind in kinds:
        for option in options:
            if option.get("kind") == kind and isinstance(option.get("optionId"), str):
                return str(option["optionId"])
    return ""


def card(request: Any, tool: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any] | str:
    """The card the board shows for a permission request, or why it cannot show it whole (it is then
    denied, never shown cut or reshaped). `tool` is the tool call as the request and the turn's updates
    left it. The card is {id, kind, title, shown, allow, deny}: `shown` is the exact text drawn, the
    command, the rest of the tool's input as JSON, its content and its locations, in a fence longer
    than any run of backticks in it, every control or invisible character named by its code point.
    It answers once only: Allow is allow_once, Deny reject_once, else reject_always; "" when not offered.
    allow_always is never offered: it would change the agent's rules for requests the board never shows."""
    title = str(tool["title"]) if isinstance(tool.get("title"), str) else ""
    blocks: list[str] = []
    raw = tool.get("rawInput")
    if isinstance(raw, dict) and isinstance(raw.get("command"), str):
        blocks.append(raw["command"])
        raw = {k: v for k, v in raw.items() if k != "command"} or None
    if raw is not None:
        blocks.append(json.dumps(raw, indent=2, ensure_ascii=False))
    content, locations = tool.get("content"), tool.get("locations")
    for item in content if isinstance(content, list) else []:
        drawn = _content(item)
        if drawn is None:
            kind = item.get("type") if isinstance(item, dict) else None
            return f"its content holds {kind if isinstance(kind, str) else 'something'} the board cannot draw as text"
        blocks.append(drawn)
    if not blocks and title:
        blocks.append(title)
    paths = []
    for location in locations if isinstance(locations, list) else []:
        path = location.get("path") if isinstance(location, dict) else None
        if not isinstance(path, str) or any(ch in "\n\r" or invisible(ch) for ch in path):
            return "a location holds a line break or an invisible character, or names no path"
        line = location.get("line")
        paths.append(f"{path}:{line}" if type(line) is int else path)
    if paths:
        blocks.append("\n".join(paths))
    detail = "\n\n".join(blocks)
    if max(len(detail), len(title)) > CARD_CAP:
        return f"its detail is {max(len(detail), len(title))} characters, over {CARD_CAP}"
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall("`+", detail)), default=0))
    return {
        "id": request,
        "kind": str(tool["kind"]) if isinstance(tool.get("kind"), str) else "",
        "title": _named(title, keep=""),
        "shown": f"{fence}\n{_named(detail)}\n{fence}",
        "allow": _option(options, "allow_once"),
        "deny": _option(options, "reject_once", "reject_always"),
    }
