"""The request kinds, declared once: what a request of each kind may carry, how it reads to the
agent, and what the panel calls it.

Filing asks `check` before it writes anything and a message is built with `render`, so a kind is
added here and nowhere else. The caps live here only: a page carries `LIMITS` to its client, which
cuts what it captures to them, and `check` refuses whatever is still over.

Nothing here reads a journal or files a request; threads and server call this module.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

TEXT_CAP = 10_000  # characters in a request's text, as filed
TURN_CAP = 50  # requests in one turn: one press of Send, or one call to the API


class Filed(Protocol):
    """A request as a journal holds it: threads.Request, which this module does not import."""

    id: str
    kind: str
    text: str
    args: dict[str, Any]
    reply_to: str | None


@dataclass(frozen=True)
class Kind:
    label: str  # what the panel calls a request of this kind
    caps: dict[str, int]  # every argument a request may carry, and the most characters its value may hold
    needs_one_of: tuple[str, ...]  # a request must carry at least one of these, non-empty
    lines: Callable[[dict[str, Any], str], str]  # (args, text) -> what follows "Request <id>: "


def _chat_lines(args: dict[str, Any], text: str) -> str:
    return text


def _comment_lines(args: dict[str, Any], text: str) -> str:
    where = ""
    if args.get("prefix") or args.get("suffix"):
        where = f' (after "{args.get("prefix", "")}", before "{args.get("suffix", "")}")'
    elif args.get("lines"):
        where = f" on lines {args['lines']}"
    return f'a comment on the passage "{args.get("selection", "")}"{where}:\n{text}'


KINDS = {
    "chat": Kind(label="you", caps={}, needs_one_of=(), lines=_chat_lines),
    "comment": Kind(
        label="comment",
        caps={"selection": 500, "prefix": 60, "suffix": 60, "lines": 32},
        # Not `selection` alone: `av message send --file <f> --lines <n>` comments on lines with no passage.
        needs_one_of=("selection", "lines"),
        lines=_comment_lines,
    ),
}
NAMES = tuple(KINDS)
# What every page carries to its client: each cap, and the panel's label for each kind.
LIMITS = {"text": TEXT_CAP, "requests": TURN_CAP, "args": {name: kind.caps for name, kind in KINDS.items()}}
LABELS = {name: kind.label for name, kind in KINDS.items()}


def render(req: Filed) -> str:
    """A request as the agent reads it. Nothing is checked here: a journal renders whatever it
    holds. A kind this registry does not know reads as a chat does, so an older av can still read
    a journal a newer one wrote."""
    head = f"Request {req.id}"
    if req.reply_to:
        head += f", answering {req.reply_to}"
    kind = KINDS.get(req.kind, KINDS["chat"])
    return f"{head}: {kind.lines(req.args, req.text)}"


def check(items: Any) -> None:
    """Raise ValueError unless `items` is one turn of requests the registry accepts. Filing calls
    this before it writes anything, so a turn is filed whole or not at all."""
    if not isinstance(items, list) or not items:
        raise ValueError("requests must be a non-empty list")
    if len(items) > TURN_CAP:
        raise ValueError(f"one turn holds at most {TURN_CAP} requests")
    for item in items:
        _check_request(item)


def _check_request(item: Any) -> None:
    name = item.get("kind") if isinstance(item, dict) else None
    if not isinstance(name, str) or name not in KINDS:
        raise ValueError(f"kind must be one of {NAMES}")
    kind = KINDS[name]
    text = item.get("text")
    if not isinstance(text, str) or not text.strip():
        raise ValueError("a request needs text")
    if len(text) > TEXT_CAP:
        raise ValueError(f"a request's text holds at most {TEXT_CAP} characters")
    args = item.get("args")
    if args is None:
        args = {}
    if not isinstance(args, dict):
        raise ValueError("args must be an object")
    for arg, value in args.items():
        if arg not in kind.caps:
            raise ValueError(f"a {name} request takes no {arg}")
        if not isinstance(value, str) or len(value) > kind.caps[arg]:
            raise ValueError(f"{arg} must be a string of at most {kind.caps[arg]} characters")
    if kind.needs_one_of and not any(args.get(arg) for arg in kind.needs_one_of):
        raise ValueError(f"a {name} request needs one of: {', '.join(kind.needs_one_of)}")
