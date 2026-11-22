"""The thoughts of a note as data: what a thoughts file may hold, and what each act does to it.

Every function takes the data of a thoughts file, version 1 (`avlib.riddle`'s overview has its
shape), and answers new data. None changes what it was handed, reads a file or starts a process.

The file is one anyone can put beside a note, and an answer or a turn is whatever an agent or a
page sent. So each act reads its data through `kept`, and what was sent is refused (`Refused`)
with the sentence that names the broken rule, never with another error. No value that was sent is
copied, or written into a sentence, before its form is known: a copy of one nested deep enough
ends in RecursionError, and a sentence that holds text no file can hold is one nobody can read.

`found` and `blocks` are not sent: the caller makes them with `anchor` from av's own render.
"""

from __future__ import annotations

import copy
import json
import re
from typing import Any

from avlib.riddle import anchor, checks, drawing, sketches

# How many thoughts under quotes stay open: past it, `say` resolves the oldest nobody answered.
OPEN = 5
# What the owner may ask for in a turn.
CALLS = ("challenge", "ask", "draw", "reply", "chat")

_STATES = ("open", "resolved", "dismissed")
# What a press of the page makes of a thought's state.
_PRESSES = {"resolve": "resolved", "reopen": "open", "dismiss": "dismissed", "restore": "open"}
# The keys a message may carry past `by` and `text`, by who spoke.
_SIDES = {
    "riddle": ("a message of riddle's", ("request", "sketch")),
    "you": ("a message of mine", ("request", "call", "waiting", "none")),
}
# Source lines as a block names them, "12" or "12-14" (`anchor.Block`, and `sourceLines` of the page).
_LINES = re.compile(r"[0-9]+(?:-[0-9]+)?")


def empty() -> dict[str, Any]:
    """The thoughts of a note that has none yet."""
    return {"version": 1, "thoughts": []}


def _writable(given: Any, what: str) -> None:
    """Refuses `given` when the store could not write it: it is turned to JSON as the store does."""
    try:
        # A NaN passes here, where the store would stop it: the rule of its place refuses it below, by name.
        json.dumps(given, ensure_ascii=False).encode()
    # A lone surrogate, which JSON carries as an escape and no file can hold.
    except UnicodeEncodeError as err:
        raise checks.Refused(f"{what} holds text that cannot be written") from err
    # Nested deeper than JSON writes (it reads deeper than that), or no JSON at all.
    except (ValueError, TypeError, RecursionError) as err:
        raise checks.Refused(f"{what} cannot be written") from err


def _whole(value: Any) -> bool:
    """`value` is a whole number a sentence can name: an int and no bool, within Python's limit of digits."""
    if isinstance(value, bool) or not isinstance(value, int):
        return False
    try:
        str(value)
    except ValueError:  # past sys.get_int_max_str_digits(), where an f-string would raise it too
        return False
    return True


def _lines(value: Any, what: str) -> str:
    """`value` is "", or source lines as a block names them."""
    if not isinstance(value, str) or (value and not _LINES.fullmatch(value)):
        raise checks.Refused(f"{what}'s lines must be like 12 or 12-14, or empty")
    return value


def _called(value: Any) -> str:
    """`value` is one of CALLS."""
    if value not in CALLS:
        raise checks.Refused(f"a call must be one of {', '.join(CALLS)}")
    return value


def _sketch(given: Any) -> dict[str, Any]:
    """The sketch as it is stored: a drawing as `drawing.check` wrote it back, any other kind a copy as given."""
    if isinstance(given, dict) and given.get("kind") == "drawing":
        checks.keys(given, "a drawing", ("kind", "svg"))
        return {"kind": "drawing", "svg": drawing.check(given["svg"])}
    return copy.deepcopy(sketches.check(given))


def _message(given: Any) -> dict[str, Any]:
    """A stored message, checked and copied: the keys its side may carry, and what each holds."""
    if not isinstance(given, dict) or given.get("by") not in tuple(_SIDES):
        raise checks.Refused("a message must be by riddle or you")
    what, takes = _SIDES[given["by"]]
    checks.keys(given, what, ("by", "text"), takes)
    message = {"by": given["by"], "text": checks.text(given["text"], "a message's text")}
    if "request" in given:
        message["request"] = checks.text(given["request"], "a message's request")
    if "call" in given:
        message["call"] = _called(given["call"])
    for mark in ("waiting", "none"):
        if mark in given:
            if given[mark] is not True:
                raise checks.Refused(f"a message's {mark} must be true")
            message[mark] = True
    if ("waiting" in message or "none" in message) and "request" not in message:
        raise checks.Refused("a waiting or declined message must name a request")
    if "waiting" in message and "none" in message:
        raise checks.Refused("a declined message cannot be waiting")
    if "sketch" in given:
        message["sketch"] = _sketch(given["sketch"])
    return message


def _thought(given: Any) -> dict[str, Any]:
    """A stored thought, checked and copied, its keys in the order they are written."""
    checks.keys(given, "a thought", ("id", "quote", "lines", "state", "messages"))
    if not _whole(given["id"]) or given["id"] < 1:
        raise checks.Refused("a thought's id must be a whole number from 1")
    if given["quote"] is not None:
        checks.text(given["quote"], "a thought's quote")
    lines = _lines(given["lines"], "a thought")
    if lines and given["quote"] is None:
        raise checks.Refused("a thought on the whole note takes no lines")
    if given["state"] not in _STATES:
        raise checks.Refused(f"a thought's state must be one of {', '.join(_STATES)}")
    if not isinstance(given["messages"], list) or not given["messages"]:
        raise checks.Refused("a thought must hold a message")
    return {
        "id": given["id"],
        "quote": given["quote"],
        "lines": lines,
        "state": given["state"],
        "messages": [_message(message) for message in given["messages"]],
    }


def kept(data: Any) -> dict[str, Any]:
    """Stored data as new data, checked like a new answer. None, which is no file yet, is `empty()`.

    Anything that is not a thoughts file of version 1 is refused with the sentence that says what
    is wrong, and a key that version does not have is one such thing. A sketch is answered as
    `say` stores one, so a drawing is the one `drawing.check` wrote back, whatever the file held.
    """
    if data is None:
        return empty()
    _writable(data, "a thoughts file")
    checks.keys(data, "a thoughts file", ("version", "thoughts"))
    if not _whole(data["version"]) or data["version"] != 1:
        raise checks.Refused("a thoughts file must be of version 1")
    if not isinstance(data["thoughts"], list):
        raise checks.Refused("a thoughts file's thoughts must be a list")
    thoughts = [_thought(given) for given in data["thoughts"]]
    if len({thought["id"] for thought in thoughts}) != len(thoughts):
        raise checks.Refused("a thought's id must not be used twice")
    requests = [m["request"] for thought in thoughts for m in thought["messages"] if m["by"] == "you" and "request" in m]
    if len(set(requests)) != len(requests):
        raise checks.Refused("two calls must not name the same request")
    return {"version": 1, "thoughts": thoughts}


def _opened(data: dict[str, Any], quote: str | None, lines: str, message: dict[str, Any]) -> dict[str, Any]:
    """A new open thought at the end of `data` that holds `message`. Its id is one more than the greatest."""
    thought = {
        "id": max((held["id"] for held in data["thoughts"]), default=0) + 1,
        "quote": quote,
        "lines": lines,
        "state": "open",
        "messages": [message],
    }
    data["thoughts"].append(thought)
    return thought


def _joined(thought: dict[str, Any], message: dict[str, Any]) -> dict[str, Any]:
    """`thought` with `message` added. It is open again."""
    thought["messages"].append(message)
    thought["state"] = "open"
    return thought


def _id(value: Any) -> int:
    """A thought's id as an agent or a page names it: a whole number, so the refusal can name it."""
    if not _whole(value):
        raise checks.Refused("a thought's id must be a whole number")
    return value


def _there(data: dict[str, Any], thought_id: Any) -> dict[str, Any]:
    """The thought of that id."""
    number = _id(thought_id)
    for thought in data["thoughts"]:
        if thought["id"] == number:
            return thought
    raise checks.Refused(f"no thought {number}")


def _request(value: Any) -> str:
    """A request as an act names it: text that can be written, since a refusal names it."""
    _writable(checks.text(value, "a request"), "a request")
    return value


def _answered(thoughts: list[dict[str, Any]], request: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """My first message among `thoughts` that waits with that request, and its thought. It waits no more."""
    for thought in thoughts:
        for message in thought["messages"]:
            if message.get("waiting") and message.get("request") == request:
                del message["waiting"]
                return thought, message
    raise checks.Refused(f"no waiting request {request}")


def _said(answer: Any, takes: tuple[str, ...], request: Any) -> dict[str, Any]:
    """riddle's message of an answer: its text, the request it answers ("" is none), and its sketch as stored.

    First the whole answer is checked for what cannot be written, down to a quote the act will
    not use. So no sentence below names a key that cannot be written.
    """
    _writable(answer, "an answer")
    checks.keys(answer, "an answer", ("text",), takes)
    message: dict[str, Any] = {"by": "riddle", "text": checks.text(answer["text"], "an answer's text")}
    if request != "":
        message["request"] = _request(request)
    if "sketch" in answer:
        message["sketch"] = _sketch(answer["sketch"])
    return message


def _retire(thoughts: list[dict[str, Any]]) -> None:
    """Past OPEN open thoughts under quotes, resolves the oldest that hold no message of mine.

    The oldest is the first in the file. The last is the one `say` just opened, and it is never resolved.
    """
    placed = [thought for thought in thoughts if thought["quote"] is not None and thought["state"] == "open"]
    unanswered = [held for held in placed[:-1] if all(message["by"] != "you" for message in held["messages"])]
    for thought in unanswered[: max(0, len(placed) - OPEN)]:
        thought["state"] = "resolved"


def say(data: Any, answer: Any, found: anchor.Found | None, request: Any = "") -> tuple[dict[str, Any], int]:
    """riddle says a thought. Answers the new data and the id of the thought that holds the message.

    With a request, the answer joins the thought of my waiting message that carries it, and its own
    quote is not used. With none (""), it opens a thought: under the words `found` names, which is
    what `anchor.find` answered for the answer's quote, or on the whole note when it has no quote
    or a null one. A new thought under a quote is the one that makes the cap hold.
    """
    data = kept(data)
    message = _said(answer, ("quote", "sketch"), request)
    quote = answer.get("quote")
    if quote is not None:
        checks.text(quote, "an answer's quote")
    if request != "":
        thought = _joined(_answered(data["thoughts"], request)[0], message)
    elif quote is None:
        thought = _opened(data, None, "", message)
    elif found is None:
        raise checks.Refused("the quote is not in the note: copy the words from the note")
    else:
        thought = _opened(data, found.words, found.lines, message)
        _retire(data["thoughts"])
    return data, thought["id"]


def reply(data: Any, thought_id: Any, answer: Any, request: Any = "") -> dict[str, Any]:
    """riddle adds to a thought, which is open again.

    A request names my message in that thought that this answers. One that does not wait there is
    refused as it is for `say`, so an answer sent twice is stored once.
    """
    data = kept(data)
    message = _said(answer, ("sketch",), request)
    thought = _there(data, thought_id)
    if request != "":
        _answered([thought], request)
    _joined(thought, message)
    return data


def none(data: Any, request: Any) -> dict[str, Any]:
    """riddle has nothing to add to a request. Dismiss the thought only if riddle never spoke and no request still waits."""
    data = kept(data)
    thought, mine = _answered(data["thoughts"], _request(request))
    mine["none"] = True
    if all(message["by"] != "riddle" and not message.get("waiting") for message in thought["messages"]):
        thought["state"] = "dismissed"
    return data


def _asked(call: Any) -> tuple[dict[str, Any], str | None, str, int | None]:
    """A call, checked: my message of it, which waits, and the quote, lines and thought it names.

    A call may carry all three whatever it asks for, so each is checked when it is there, read or
    not. One that is null is one not given, and lines not given are "".
    """
    checks.keys(call, "a call", ("request", "call", "text"), ("quote", "lines", "thought"))
    message = {
        "by": "you",
        "text": checks.text(call["text"], "a call's text"),
        "request": checks.text(call["request"], "a call's request"),
        "call": _called(call["call"]),
        "waiting": True,
    }
    quote, lines, thought_id = call.get("quote"), call.get("lines"), call.get("thought")
    if quote is not None:
        checks.text(quote, "a call's quote")
    if thought_id is not None:
        _id(thought_id)
    return message, quote, "" if lines is None else _lines(lines, "a call"), thought_id


def filed(data: Any, calls: Any) -> dict[str, Any]:
    """A turn of mine: each call is a message of mine that waits, in the thought it replies to or in a new one.

    A reply joins its thought, which is open again. A chat opens a thought on the whole note, and a
    challenge, an ask and a draw one under their quote. A call whose request a message already
    carries is left out once it is checked, so a turn filed twice is filed once. One call refused
    is the turn refused.
    """
    data = kept(data)
    _writable(calls, "a call")
    if not isinstance(calls, list) or not calls:
        raise checks.Refused("a turn must list one call or more")
    carried = {message.get("request") for thought in data["thoughts"] for message in thought["messages"]}
    for call in calls:
        message, quote, lines, thought_id = _asked(call)
        kind = message["call"]
        if kind == "reply" and thought_id is None:
            raise checks.Refused("a reply needs a thought")
        if kind not in ("reply", "chat") and quote is None:
            raise checks.Refused("a challenge, an ask and a draw each need a quote")
        into = _there(data, thought_id) if kind == "reply" else None
        if message["request"] in carried:
            continue
        carried.add(message["request"])
        if into is not None:
            _joined(into, message)
        elif kind == "chat":
            _opened(data, None, "", message)
        else:
            _opened(data, quote, lines, message)
    return data


def press(data: Any, thought_id: Any, act: Any) -> dict[str, Any]:
    """The owner's press on a thought: its state changes and nothing else."""
    data = kept(data)
    if not isinstance(act, str) or act not in _PRESSES:
        raise checks.Refused(f"a press must be one of {', '.join(_PRESSES)}")
    _there(data, thought_id)["state"] = _PRESSES[act]
    return data


def shown(data: Any, blocks: list[anchor.Block]) -> list[dict[str, Any]]:
    """Every thought of the file as the page shows it against the note's words now, in `blocks`.

    Each has three more keys: `here`, whether its words are in the note (a thought on the whole
    note always is); `lines`, where they are now, or the stored lines when they are gone; and
    `waiting`, whether a message of it waits.
    """
    answer = []
    for thought in kept(data)["thoughts"]:
        found = None if thought["quote"] is None else anchor.find(blocks, thought["quote"], thought["lines"])
        answer.append({
            **thought,
            "here": thought["quote"] is None or found is not None,
            "lines": found.lines if found else thought["lines"],
            "waiting": any(message.get("waiting", False) for message in thought["messages"]),
        })
    return answer
