from collections.abc import Callable
from typing import Any

import pytest
from avlib.riddle import anchor, checks, drawing

# Where two quotes stand in a note, as `anchor.find` answers: the lines, and the words as the page shows them.
P50 = anchor.Found("9", "p50 latency dropped from 180 ms to 120 ms")
CACHE = anchor.Found("12-14", "One entry serves every user")


# A drawing as an agent writes one, with a comment that `drawing.check` does not write back.
SVG = 'xmlns="http://www.w3.org/2000/svg" viewBox="0 0 320 200"'
DRAWN = (f'<svg {SVG}><!-- a note to self --><g data-step="1" data-caption="One list a word.">'
         '<rect width="80" height="30"/></g></svg>')
# Text that no file can hold: a lone surrogate, which JSON may carry as an escape.
LONE = "\ud800"

KIND = "a sketch's kind must be one of chart, flow, compare, stack, drawing"
CALL = "a call must be one of challenge, ask, draw, reply, chat"
UNWRITTEN = "holds text that cannot be written"
LINES = "lines must be like 12 or 12-14, or empty"
AT = "a message's at must be a UTC time like 2026-11-20T05:00:00Z"


def chart(**more: Any) -> dict[str, Any]:
    return {"kind": "chart", "type": "bar", "unit": "ms",
            "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}], **more}


def drawn(svg: Any = DRAWN, **more: Any) -> dict[str, Any]:
    return {"kind": "drawing", "svg": svg, **more}


def nested(deep: int) -> list[Any]:
    """A list in a list, `deep` times: past some depth JSON cannot write it, and a copy by recursion fails sooner."""
    value: list = []
    for _ in range(deep):
        value = [value]
    return value


def rows(table: list[tuple[Any, ...]]) -> list[Any]:
    """Each (name, ...) of `table` as a test row of that name."""
    return [pytest.param(*row[1:], id=row[0]) for row in table]


def riddles(text: str, **more: Any) -> dict[str, Any]:
    return {"by": "riddle", "text": text, **more}


def mine(text: str, request: str, kind: str, **more: Any) -> dict[str, Any]:
    return {"by": "you", "text": text, "request": request, "call": kind, **more}


def call(kind: Any, request: Any, text: Any, **more: Any) -> dict[str, Any]:
    return {"request": request, "call": kind, "text": text, **more}


def thought(
    number: int, quote: str | None, lines: str, state: str, *messages: dict[str, Any], prefix: str | None = None
) -> dict[str, Any]:
    """A stored thought. `prefix` is the text that stood before its quote when the owner called on the
    passage: a thought riddle started, or one on the whole note, has none."""
    before = {} if prefix is None else {"prefix": prefix}
    return {"id": number, "quote": quote, **before, "lines": lines, "state": state, "messages": list(messages)}


def file(*held: dict[str, Any]) -> dict[str, Any]:
    return {"version": 1, "thoughts": list(held)}


def refusal(act: Callable[..., object], *args: Any, **kwargs: Any) -> str:
    """The sentence `act` refuses with, or "(not refused)". Anything else it raises fails the test.

    A sentence is for the owner or the agent to read, so one that could not be written fails too.
    """
    try:
        act(*args, **kwargs)
    except checks.Refused as refused:
        return str(refused).encode().decode()
    return "(not refused)"


def refused(act: Callable[..., object], *args: Any, **kwargs: Any) -> tuple[str, str]:
    """The kind and the sentence `act` refuses with. No refusal fails the test, and so does any other error."""
    with pytest.raises(checks.Refused) as caught:
        act(*args, **kwargs)
    return caught.value.kind, str(caught.value)


def under(number: int, *more: dict[str, Any], state: str = "open") -> dict[str, Any]:
    """A thought riddle said under a quote of its own."""
    return thought(number, f"passage {number}", str(number), state, riddles(f"Thought {number}."), *more)


def written() -> dict[str, Any]:
    """A file as av writes it, with every key a file of version 1 may hold."""
    return file(
        thought(1, P50.words, "9", "open",
                mine("Riddle this", "r1", "challenge", at="2026-11-20T05:00:00Z"),
                riddles("What did p99 do?", at="2026-11-20T05:00:09Z", agent="claude", request="r1", sketch=chart()),
                prefix="In the beta, "),
        thought(2, None, "", "dismissed", mine("Is the plan too long?", "r2", "chat", none=True)),
        thought(3, CACHE.words, "12-14", "resolved",
                riddles("One list a word.", sketch=drawn(drawing.check(DRAWN))),
                mine("Draw the tail.", "r3", "reply", waiting=True)),
    )


def reach(data: Any, path: tuple[Any, ...]) -> Any:
    for step in path:
        data = data[step]
    return data
