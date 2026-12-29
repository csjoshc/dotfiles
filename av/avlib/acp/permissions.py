"""A permission request drawn as the board's card: `card` makes it, cutting a detail over the cap from its
tail at a block boundary, or says why the board cannot show it at all, and the agent's client then denies
it unshown and writes the reason to the task's activity. `invisible` says which characters the card names
by code point, and `_option` picks the once-only option an Allow or a Deny answers with. `asked`, `answer`
and `asking` handle one request through the agent it belongs to: what the board shows, what an answer
says, and the status while a turn waits on it. Text in, text out: it starts nothing and imports no acp module.
"""

from __future__ import annotations

import difflib
import json
import re
import threading
import time
import unicodedata
from collections.abc import Callable
from typing import Any, Protocol

CARD_CAP = 8000  # characters of a permission request's detail the board shows; over it the tail is cut
# The last line of a detail cut at a block boundary: the characters of it the card left out.
_CUT = "\n\n[{} characters not shown]"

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


def _paths(locations: Any) -> list[str] | str:
    """The card's location lines, `path` or `path:line`; a str is why one of them cannot be drawn."""
    paths = []
    for location in locations if isinstance(locations, list) else []:
        path = location.get("path") if isinstance(location, dict) else None
        if not isinstance(path, str) or any(ch in "\n\r" or invisible(ch) for ch in path):
            return "a location holds a line break or an invisible character, or names no path"
        line = location.get("line")
        paths.append(f"{path}:{line}" if type(line) is int else path)
    return paths


def _blocks(tool: dict[str, Any], title: str) -> list[tuple[str, str]] | str:
    """What the card draws, in order, as (text, what it is when the tail may not cut it; "" when it may):
    the command, the rest of the tool call's input as JSON, its content and its locations. A str is why
    the board cannot draw the request at all."""
    blocks: list[tuple[str, str]] = []
    raw = tool.get("rawInput")
    if isinstance(raw, dict) and isinstance(raw.get("command"), str):
        blocks.append((raw["command"], "command"))
        raw = {k: v for k, v in raw.items() if k != "command"} or None
    if raw is not None:
        blocks.append((json.dumps(raw, indent=2, ensure_ascii=False), ""))
    content = tool.get("content")
    for item in content if isinstance(content, list) else []:
        drawn = _content(item)
        if drawn is None:
            kind = item.get("type") if isinstance(item, dict) else None
            what = kind if isinstance(kind, str) else "unknown"
            return f"its content holds a block of type {what}, which the board cannot draw as text"
        blocks.append((drawn, ""))
    if not blocks and title:
        blocks.append((title, ""))
    paths = _paths(tool.get("locations"))
    if isinstance(paths, str):
        return paths
    if paths:
        blocks.append(("\n".join(paths), "locations"))
    return blocks


def _over(blocks: list[tuple[str, str]], title: str) -> str:
    """Why the request cannot be drawn at all: a title, or a block the tail may not cut, over the cap
    alone, or those blocks together over it. "" when it fits."""
    if len(title) > CARD_CAP:
        return f"its title is {len(title)} characters, over {CARD_CAP}"
    for text, what in blocks:
        if what and len(text) > CARD_CAP:
            return f"its {what} is {len(text)} characters, over {CARD_CAP}"
    whole = "\n\n".join(text for text, what in blocks if what)
    return f"its command and locations are {len(whole)} characters, over {CARD_CAP}" if len(whole) > CARD_CAP else ""


def card(request: Any, tool: dict[str, Any], options: list[dict[str, Any]]) -> dict[str, Any] | str:
    """The card the board shows for a permission request, or why it cannot show it at all (it is then
    denied unshown, and the client writes the reason to the task's activity). `tool` is the tool call as
    the request and the turn's updates left it. The card is {id, kind, title, shown, allow, deny}: `shown`
    is the exact text drawn, the command, the rest of the tool's input as JSON, its content and its
    locations, in a fence longer than any run of backticks in it, every control or invisible character
    named by its code point. A detail over the cap is cut from its tail at a block boundary, with the
    characters left out said last: the command and the locations stay whole, so a detail that cannot fit
    them is not shown at all.
    It answers once only: Allow is allow_once, Deny reject_once, else reject_always; "" when not offered.
    allow_always is never offered: it would change the agent's rules for requests the board never shows."""
    title = str(tool["title"]) if isinstance(tool.get("title"), str) else ""
    blocks = _blocks(tool, title)
    if isinstance(blocks, str):
        return blocks
    inner = "\n\n".join(text for text, _ in blocks)
    if why := _over(blocks, title):
        return why
    detail = _tail_cut(blocks, inner) if len(inner) > CARD_CAP else inner
    fence = "`" * max(3, 1 + max((len(run) for run in re.findall("`+", detail)), default=0))
    return {
        "id": request,
        "kind": str(tool["kind"]) if isinstance(tool.get("kind"), str) else "",
        "title": _named(title, keep=""),
        "shown": f"{fence}\n{_named(detail)}\n{fence}",
        "allow": _option(options, "allow_once"),
        "deny": _option(options, "reject_once", "reject_always"),
    }


def _tail_cut(blocks: list[tuple[str, str]], detail: str) -> str:
    """`detail` with its tail left out at a block boundary: every block the card draws whole (the command,
    the locations) stays, a cuttable block is kept while it fits, and the last line counts what went."""
    room = CARD_CAP - len(_CUT.format(10**7))  # the marker at its longest, a count of eight digits
    kept: list[str] = []
    used, cut_off = 0, False
    for text, what in blocks:
        sep = 2 if kept else 0
        if not what and (cut_off or used + sep + len(text) > room):
            cut_off = True  # the tail from here: a later cuttable block is not drawn either
            continue
        kept.append(text)
        used += sep + len(text)
    out = "\n\n".join(kept)
    return f"{out}{_CUT.format(len(detail) - len(out))}"


class _Asker(Protocol):
    """The agent a request is handled for: the turn state it is read against, the lock that state is
    changed under, and what handling it writes - the activity, the status and the wire."""

    turn: bool
    detail: str
    kind: str
    bead: str
    state: dict[str, Any]
    calls: dict[str, dict[str, Any]]
    requests: dict[Any, dict[str, Any]]
    _denied_unshown: dict[str, Any] | None
    on_change: Callable[[str], None] | None
    _lock: Any  # an RLock, held while the turn state changes
    _heard_at: float
    _heard: threading.Event

    def _note(self, kind: str, text: str) -> dict[str, Any]: ...
    def _tell(self, entry: dict[str, Any] | None) -> None: ...
    def _put(self, message: dict[str, Any]) -> None: ...
    def _call(self, callback: Callable[[str], None] | None) -> None: ...


def asked(agent: _Asker, message: dict[str, Any]) -> None:
    """A request from the agent: a permission is shown as waiting, or denied at once when the board
    cannot show it (`card`), the task's activity then naming the reason; any other method is not
    offered."""
    params = message.get("params") or {}
    if message["method"] != "session/request_permission" or not isinstance(params, dict):
        return agent._put({"id": message["id"], "error": {"code": -32601, "message": f"Method not found: {message['method']}"}})
    options = [o for o in params.get("options") or [] if isinstance(o, dict)]
    update: dict[str, Any] = params["toolCall"] if isinstance(params.get("toolCall"), dict) else {}
    with agent._lock:
        call = update.get("toolCallId")
        earlier = agent.calls.get(call, {}) if isinstance(call, str) else {}
        merged = {**earlier, **{k: v for k, v in update.items() if v is not None}}
        shown = card(message["id"], merged, options)
        title = merged.get("title")
        entry = agent._note("permission", title if isinstance(title, str) else "")
        if isinstance(shown, dict) and agent.turn:
            shown["asked_at"] = entry["at"]
            agent.requests[message["id"]] = {"card": shown, "options": options}
        elif isinstance(shown, dict):
            shown = "it came with no turn running"
    agent._tell(entry)
    if isinstance(shown, str):
        print(f"av: {agent.bead}: a permission request was denied unshown: {shown}", flush=True)
        deny = _option(options, "reject_once", "reject_always")
        outcome = {"outcome": "selected", "optionId": deny} if deny else {"outcome": "cancelled"}
        denied = agent._note("permission", f"{'denied' if deny else 'withdrawn'} unshown: {shown}")
        with agent._lock:
            agent._denied_unshown = {
                "title": _named(title if isinstance(title, str) else "", keep=""),
                "reason": _named(shown),
                "at": denied["at"],
            }
        agent._tell(denied)
        asking(agent)
        return agent._put({"id": message["id"], "result": {"outcome": outcome}})
    asking(agent)


def answer(agent: _Asker, request: Any, outcome: dict[str, Any]) -> bool:
    with agent._lock:
        held = agent.requests.pop(request, None)
        if held is not None:  # the silence count runs from the answer too, not the request's age
            agent._heard_at = time.monotonic()
            agent._heard.set()
    if held is None:
        return False
    if outcome.get("outcome") == "cancelled":
        said = "withdrawn"
    else:
        option: dict[str, Any] = next(
            (o for o in held["options"] if o.get("optionId") == outcome.get("optionId")), {})
        said = "allowed" if str(option.get("kind") or "").startswith("allow") else "denied"
    agent._tell(agent._note("permission", said))
    agent._put({"id": request, "result": {"outcome": outcome}})
    asking(agent)
    return True


def asking(agent: _Asker) -> None:
    """The status while a turn runs: waiting on its first open request, else working."""
    with agent._lock:
        if not agent.turn:
            return  # the turn ended: its status is the end's
        first = next(iter(agent.requests.values()), None)
        denied = {"denied": agent._denied_unshown} if agent._denied_unshown else {}
        state = {"status": "waiting", "request": first["card"], **denied} if first else {
            "status": "working", **({"detail": agent.detail} if agent.detail else {}),
            **({"kind": agent.kind} if agent.kind else {}), **denied}
        if state == agent.state:
            return
        agent.state = state
    agent._call(agent.on_change)
