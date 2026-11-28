import hashlib
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from avlib.riddle import acts, checks

# The sample note. Line 3 holds the setup's goal, line 6 the heading and line 8 the paragraph.
NOTE = (
    "---\nriddle:\n  goal: Decide by Friday\n---\n\n# Search rewrite\n\n"
    "The new search is **faster** because [p50 latency](https://x.test/p50) dropped.\n"
)
# The least setup a riddle note has, for a test that writes a note of its own: its first line is line 4.
SETUP = "---\nriddle:\n---\n"
# Words of the paragraph as the page shows them: the source has marks and an address among them.
SHOWN = "faster because p50 latency"
ASKS = "Faster at the middle or at the tail?"
# The seven acts, each with arguments that a note with thought 1 and a waiting request r1 takes.
ACTS = [
    pytest.param(acts.show, (), id="show"),
    pytest.param(acts.say, ({"text": "And the tail?"},), id="say"),
    pytest.param(acts.reply, (1, {"text": "The tail, I would guess."}), id="reply"),
    pytest.param(acts.none, ("r1",), id="none"),
    pytest.param(acts.file_turn, ([{"request": "r2", "call": "chat", "text": "Anything else?"}],), id="file_turn"),
    pytest.param(acts.press, (1, "resolve"), id="press"),
    pytest.param(acts.exported, (True,), id="exported"),
]


def stored(note: Path) -> tuple[Any, str]:
    """What the thoughts file beside `note` holds, and the revision of its bytes."""
    raw = note.with_name(f"{note.name}.riddle.json").read_bytes()
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def names(folder: Path) -> list[str]:
    return sorted(found.name for found in folder.iterdir())


def refused(act: Callable[..., object], *args: Any, **more: Any) -> tuple[str, str]:
    """The kind and the sentence `act` refuses with. No refusal fails the test, and so does any other error."""
    with pytest.raises(checks.Refused) as caught:
        act(*args, **more)
    assert type(caught.value) is checks.Refused  # a caller tells a refusal by its type
    sentence = str(caught.value)
    sentence.encode()  # a sentence no file can hold is one nobody can read
    return caught.value.kind, sentence


def refusal(act: Callable[..., object], *args: Any, **more: Any) -> str:
    """The sentence `act` refuses with: `refused` without the kind."""
    return refused(act, *args, **more)[1]


class _Written:
    """Equal to any time in the form a message carries. An act writes the time now on a message, so a
    test that is not about the time expects this in its place; riddle_acts_kinds_test.py holds the time."""

    def __eq__(self, other: object) -> bool:
        return isinstance(other, str) and bool(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", other))

    def __repr__(self) -> str:
        return "<when it was written>"


WRITTEN = _Written()


def thought(number: int, quote: str | None, lines: str, state: str, *messages: dict[str, Any]) -> dict[str, Any]:
    return {"id": number, "quote": quote, "lines": lines, "state": state, "messages": list(messages)}


def riddles(text: str, **more: Any) -> dict[str, Any]:
    """A message of riddle's as an act stores it. `at` in `more` is the time the test handed the act."""
    return {"by": "riddle", "text": text, "at": WRITTEN, **more}


def mine(text: str, request: str, kind: str, **more: Any) -> dict[str, Any]:
    """A message of mine as an act stores it. `at` in `more` is the time the test handed the act."""
    return {"by": "you", "text": text, "at": WRITTEN, "request": request, "call": kind, **more}


def call(kind: Any, request: str, text: str, **more: Any) -> dict[str, Any]:
    return {"request": request, "call": kind, "text": text, **more}


def challenge(note: Path) -> dict[str, Any]:
    """Files my call r1 on the paragraph: thought 1, which waits."""
    return acts.file_turn(note, [call("challenge", "r1", "Riddle this", quote=SHOWN, lines="8")])
