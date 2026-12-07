"""The thoughts of a note as data: what a thoughts file may hold, and what each act does to it.

Every function takes the data of a thoughts file, version 1 (`avlib.riddle`'s overview has its
shape). An act answers new data, `say` in a pair with the id of the thought its message is in,
and `shown` answers a list, each thought as the page shows it. None changes what it was handed,
reads a file or a clock, or starts a process.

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
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from avlib import kinds
from avlib.riddle import anchor, checks, drawing, sketches

# How many thoughts under quotes stay open: past it, `say` resolves the oldest nobody answered.
OPEN = 5
# What the owner may ask for in a turn: the calls av files as riddle requests.
CALLS = kinds.RIDDLE_CALLS
# The most characters a file holds and an act takes, each av's own cap of a request: of a text,
# `kinds.TEXT_CAP`, as many as a request's, read where it is checked; of a quote, as many as a riddle
# call's selection, and of a prefix as many as it sends of the text before one; of a request and of
# an agent's name, which are names, 64. A lower cap, here or in `kinds`, would refuse files av has
# written, which takes a new version of the file (the overview has the rule).
LONGEST_QUOTE = kinds.KINDS["riddle"].caps["selection"]
LONGEST_PREFIX = kinds.KINDS["riddle"].caps["prefix"]
LONGEST_REQUEST = 64
LONGEST_AGENT = 64
# The most calls of one turn is `kinds.TURN_CAP`, as many as av takes requests in one.
# The greatest id: the greatest whole number a page's JSON keeps exactly.
GREATEST_ID = 2**53 - 1

_STATES = ("open", "resolved", "dismissed")
# Every kind of sketch: `sketches` checks the first four and `drawing` the last.
_SKETCHES = (*sketches.KINDS, "drawing")
# What a press of the page makes of a thought's state.
_PRESSES = {"resolve": "resolved", "reopen": "open", "dismiss": "dismissed", "restore": "open"}
# The keys a message may carry past `by` and `text`, by who spoke.
_SIDES = {
    "riddle": ("a message of riddle's", ("at", "agent", "request", "sketch")),
    "you": ("a message of the owner's", ("at", "request", "call", "waiting", "none")),
}
# When a message was written, as it carries it: UTC, to the second.
_AT = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})Z")
# Source lines as a block names them, "12" or "12-14" (`anchor.Block`, and `sourceLines` of the page).
# A number has at most 9 digits: `anchor` reads a longer one as the line of no note.
_LINES = re.compile(r"[0-9]{1,9}(?:-[0-9]{1,9})?")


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


def _at(value: Any) -> str:
    """`value` is a time in the one form a message carries, and a time there is."""
    form = _AT.fullmatch(value) if isinstance(value, str) else None
    try:
        if form is not None:
            year, month, day, hour, minute, second = map(int, form.groups())
            datetime(year, month, day, hour, minute, second)
    except ValueError:  # the 30th of February, hour 24, year 0
        form = None
    if form is None:
        raise checks.Refused("a message's at must be a UTC time like 2026-11-20T05:00:00Z")
    return value


@dataclass(frozen=True)
class Stamp:
    """When a new message was written (`at`) and the harness that answered (`agent`): "" is one
    the caller did not give, and a message carries no key for it."""

    at: Any = ""
    agent: Any = ""


def _stamp(given: dict[str, Any]) -> dict[str, Any]:
    """The `at` and the `agent` of `given`, each checked if it is there: when a message was
    written, and the harness that answered. An agent's name is text a file can hold."""
    stamp = {}
    if "at" in given:
        stamp["at"] = _at(given["at"])
    if "agent" in given:
        _writable(checks.text(given["agent"], "a message's agent", LONGEST_AGENT), "a message's agent")
        stamp["agent"] = given["agent"]
    return stamp


def _new_stamp(stamp: Stamp) -> dict[str, Any]:
    """The stamp of a new message, checked. "" is a time or an agent the caller did not give, and no key."""
    return _stamp({key: value for key, value in (("at", stamp.at), ("agent", stamp.agent)) if value != ""})


def _called(value: Any) -> str:
    """`value` is one of CALLS."""
    if value not in CALLS:
        raise checks.Refused(f"a call must be one of {', '.join(CALLS)}")
    return value


def _sketch(given: Any) -> dict[str, Any]:
    """The sketch as it is stored: a drawing as `drawing.check` wrote it back, any other kind a copy as given."""
    if not isinstance(given, dict) or given.get("kind") not in _SKETCHES:
        raise checks.Refused(f"a sketch's kind must be one of {', '.join(_SKETCHES)}")
    if given["kind"] == "drawing":
        checks.keys(given, "a drawing", ("kind", "svg"))
        return {"kind": "drawing", "svg": drawing.check(given["svg"])}
    return copy.deepcopy(sketches.check(given))


def _message(given: Any) -> dict[str, Any]:
    """A stored message, checked and copied: the keys its side may carry, and what each holds."""
    if not isinstance(given, dict) or given.get("by") not in tuple(_SIDES):
        raise checks.Refused("a message must be by riddle or you")
    what, takes = _SIDES[given["by"]]
    checks.keys(given, what, ("by", "text"), takes)
    text = checks.text(given["text"], "a message's text", kinds.TEXT_CAP)
    message = {"by": given["by"], "text": text, **_stamp(given)}
    if "request" in given:
        message["request"] = checks.text(given["request"], "a message's request", LONGEST_REQUEST)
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
    checks.keys(given, "a thought", ("id", "quote", "lines", "state", "messages"), ("prefix",))
    if not _whole(given["id"]) or not 1 <= given["id"] <= GREATEST_ID:
        raise checks.Refused(f"a thought's id must be a whole number from 1 to {GREATEST_ID}")
    if given["quote"] is not None:
        checks.text(given["quote"], "a thought's quote", LONGEST_QUOTE)
    lines = _lines(given["lines"], "a thought")
    if lines and given["quote"] is None:
        raise checks.Refused("a thought on the whole note takes no lines")
    # The text that stood just before the quote when the owner called on it: it tells two places of its words apart.
    if "prefix" in given and given["quote"] is None:
        raise checks.Refused("a thought on the whole note takes no prefix")
    prefix = {"prefix": checks.text(given["prefix"], "a thought's prefix", LONGEST_PREFIX)} if "prefix" in given else {}
    if given["state"] not in _STATES:
        raise checks.Refused(f"a thought's state must be one of {', '.join(_STATES)}")
    if not isinstance(given["messages"], list) or not given["messages"]:
        raise checks.Refused("a thought must hold a message")
    return {
        "id": given["id"],
        "quote": given["quote"],
        **prefix,
        "lines": lines,
        "state": given["state"],
        "messages": [_message(message) for message in given["messages"]],
    }


def kept(data: Any) -> dict[str, Any]:
    """Stored data as new data, checked like a new answer. None, which is no file yet, is `empty()`.

    Anything that is not a thoughts file of version 1 is refused with the sentence that says what
    is wrong, and a key that version does not have is one such thing. A file of a later version
    is refused by its own kind, whatever else it holds: a newer av wrote it, and nothing is wrong
    with it. A sketch is answered as `say` stores one, so a drawing is the one `drawing.check`
    wrote back, whatever the file held.
    """
    if data is None:
        return empty()
    # Before any rule of version 1: what a newer av wrote may break them, with a key this one does not know.
    if isinstance(data, dict) and _whole(data.get("version")) and data["version"] > 1:
        newer = f"a thoughts file of version {data['version']} was written by a newer av: update av"
        raise checks.Refused(newer, checks.NEWER)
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


def _opened(
    data: dict[str, Any], quote: str | None, lines: str, message: dict[str, Any], prefix: str = ""
) -> dict[str, Any]:
    """A new open thought at the end of `data` that holds `message`. Its id is one more than the greatest.

    It is refused where `kept` would refuse the file that holds it: past the greatest id, and under
    words found that are longer than a quote may be. Those are the note's, and the match is by
    letters, so they may be longer than the quote that was sent. A `prefix` of "" is none, and is not kept.
    """
    greatest = max((held["id"] for held in data["thoughts"]), default=0)
    if greatest == GREATEST_ID:
        raise checks.Refused("the thoughts file's ids are used up")
    if quote is not None:
        checks.text(quote, "a thought's quote", LONGEST_QUOTE)
    thought = {
        "id": greatest + 1,
        "quote": quote,
        **({"prefix": prefix} if prefix else {}),
        "lines": lines,
        "state": "open",
        "messages": [message],
    }
    data["thoughts"].append(thought)
    return thought


def _joined(thought: dict[str, Any], message: dict[str, Any], reopen: bool = True) -> dict[str, Any]:
    """`thought` with `message` added. It is open again, unless `reopen` is false."""
    thought["messages"].append(message)
    if reopen:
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


def sketch_drawing(data: dict[str, Any], thought_id: int, message: int, note_name: str) -> dict[str, str]:
    """Return a checked drawing sketch from a stored thought message.

    `kept` must have validated the stored data first. This owns the data-shape lookup so callers
    need not know how thoughts and messages are nested.
    """
    thought = next((one for one in data["thoughts"] if one["id"] == thought_id), None)
    if thought is None:
        raise checks.Refused(f"{note_name}: no thought {thought_id}")
    if not 0 <= message < len(thought["messages"]):
        raise checks.Refused(f"{note_name}: thought {thought_id} has no message {message}")
    sketch = thought["messages"][message].get("sketch")
    if sketch is None or sketch["kind"] != "drawing":
        raise checks.Refused(f"{note_name}: message {message} of thought {thought_id} carries no drawing")
    return sketch


def _request(value: Any) -> str:
    """A request as an act names it: text that can be written, since a refusal names it."""
    _writable(checks.text(value, "a request", LONGEST_REQUEST), "a request")
    return value


def _answered_by(messages: list[dict[str, Any]], request: str) -> bool:
    """A message of riddle's in `messages` answers that request."""
    return any(held["by"] == "riddle" and held.get("request") == request for held in messages)


def _answered(
    thoughts: list[dict[str, Any]], request: str
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """The owner's message among `thoughts` that waits with that request, its thought, and whether it
    still waited. It waits no more.

    One that carries the request and does not wait was answered or declined before. That refusal
    has a kind of its own, so a caller can tell an answer sent twice from a request nobody filed.
    One whose wait was cleared because its thread ended (reconciled) is taken again: the answer is
    accepted, though nothing sends the request again.
    """
    for thought in thoughts:
        for message in thought["messages"]:
            if message["by"] != "you" or message.get("request") != request:
                continue
            if "waiting" in message:
                del message["waiting"]
                return thought, message, True
            answered = _answered_by(thought["messages"], request)
            if "none" in message or answered:
                raise checks.Refused(f"request {request} is already answered", checks.ANSWERED)
            return thought, message, False
    raise checks.Refused(f"no waiting request {request}")


def _said(answer: Any, takes: tuple[str, ...], request: Any, stamp: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """riddle's message of an answer: its text, `stamp`, the request it answers ("" is none), and its
    sketch as stored; and the text that stood before its quote, as a thought keeps it ("" is none).

    First the whole answer is checked for what cannot be written, down to a quote the act will
    not use. So no sentence below names a key that cannot be written. `lines` and `prefix` are
    where a quote stands and what stood before it, the same as a call's; each is checked when it
    is there, and both are kept with the thought, not the message.
    """
    _writable(answer, "an answer")
    checks.keys(answer, "an answer", ("text",), takes)
    text = checks.text(answer["text"], "an answer's text", kinds.TEXT_CAP)
    if "lines" in answer:
        _lines(answer["lines"], "an answer")
    prefix = _prefix(answer["prefix"], "an answer's prefix") if "prefix" in answer else ""
    message: dict[str, Any] = {"by": "riddle", "text": text, **stamp}
    if request != "":
        message["request"] = _request(request)
    if "sketch" in answer:
        message["sketch"] = _sketch(answer["sketch"])
    return message, prefix


def _retire(thoughts: list[dict[str, Any]], resolved: list[int] | None = None) -> None:
    """Past OPEN open thoughts under quotes, resolves the oldest that hold no message of the owner's.

    The oldest is the first in the file. The last is the one `say` just opened, and it is never resolved.
    `resolved` collects their ids, oldest first, when it is given.
    """
    placed = [thought for thought in thoughts if thought["quote"] is not None and thought["state"] == "open"]
    unanswered = [held for held in placed[:-1] if all(message["by"] != "you" for message in held["messages"])]
    for thought in unanswered[: max(0, len(placed) - OPEN)]:
        thought["state"] = "resolved"
        if resolved is not None:
            resolved.append(thought["id"])


def say(
    data: Any,
    answer: Any,
    found: anchor.Found | None,
    request: Any = "",
    stamp: Stamp = Stamp(),
    resolved: list[int] | None = None,
) -> tuple[dict[str, Any], int]:
    """riddle says a thought. Answers the new data and the id of the thought that holds the message.

    With a request, the answer joins the thought of the owner's waiting message that carries it, and
    its own quote is not used. With none (""), it opens a thought: under the words `found` names,
    which is what `anchor.find` answered for the answer's quote, or on the whole note when it has no
    quote or a null one. A new thought under a quote is the one that makes the cap of `OPEN` hold.

    `stamp` is when the answer was written and the harness that answered. The message carries
    each of its `at` and `agent` that is not "". The caller reads the clock: no function here does.
    `resolved` collects the ids of the thoughts the new one retires, when it is given.
    """
    data = kept(data)
    message, prefix = _said(answer, ("quote", "lines", "prefix", "sketch"), request, _new_stamp(stamp))
    quote = answer.get("quote")
    if quote is not None:
        checks.text(quote, "an answer's quote", LONGEST_QUOTE)
    if quote is None and prefix:
        raise checks.Refused("an answer on the whole note takes no prefix")
    if request != "":
        thought, _, waited = _answered(data["thoughts"], request)
        # A wait cleared by reconciliation leaves the owner message; a later answer does not reopen
        # a thought the owner closed after that.
        _joined(thought, message, reopen=waited or thought["state"] == "open")
    elif quote is None:
        thought = _opened(data, None, "", message)
    elif found is None:
        raise checks.Refused("the quote is not in the note: copy the words from the note")
    else:
        thought = _opened(data, found.words, found.lines, message, prefix)
        _retire(data["thoughts"], resolved)
    return data, thought["id"]


def preview(
    data: Any, answers: list[Any], founds: list[anchor.Found | None], stamp: Stamp = Stamp(), request: str = ""
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """What `say` would make of each answer of a batch, checked as it checks them, and nothing kept.

    Answers the data the accepted answers would make, and one result for each answer in order:
    {"ok": True, "thought": id} or {"ok": False, "kind", "said"}. A refused answer changes nothing
    of its own, and the answers after it are still checked. The `data` handed in is left as it was:
    each answer works on what the one before it accepted, and a refusal keeps the one before it.
    `request`, when given, is the first answer's, as a `say` names one beside its answer.
    """
    data, owed = kept(data), []
    for index, (answer, found) in enumerate(zip(answers, founds, strict=True)):
        asked = request if index == 0 and request else (answer.get("request", "") if isinstance(answer, dict) else "")
        try:
            data, number = say(data, answer, found, asked, stamp=stamp)
        except checks.Refused as refusal:
            owed.append({"ok": False, "kind": refusal.kind, "said": str(refusal)})
            continue
        owed.append({"ok": True, "thought": number})
    return data, owed


def reply(
    data: Any, thought_id: Any, answer: Any, request: Any = "", stamp: Stamp = Stamp()
) -> dict[str, Any]:
    """riddle adds to a thought, which is open again. Its `stamp` is stored as `say` stores one.

    A request names the owner's message in that thought that this answers. One that does not wait
    there is refused as it is for `say`, so an answer sent twice is stored once.
    """
    data = kept(data)
    message, _ = _said(answer, ("sketch",), request, _new_stamp(stamp))
    thought = _there(data, thought_id)
    if request != "":
        _answered([thought], request)
    _joined(thought, message)
    return data


def none(data: Any, request: Any) -> dict[str, Any]:
    """riddle has nothing to add to a request. Dismiss the thought only if riddle never spoke and no request still waits."""
    data = kept(data)
    thought, mine, _ = _answered(data["thoughts"], _request(request))
    mine["none"] = True
    if all(message["by"] != "riddle" and not message.get("waiting") for message in thought["messages"]):
        thought["state"] = "dismissed"
    return data


def _prefix(value: Any, what: str = "a call's prefix") -> str:
    """The text that stood before a quote, as a thought keeps it: at most LONGEST_PREFIX
    characters. One of white space alone says nothing of where the quote stands, and is ""."""
    if value is None or (isinstance(value, str) and not value.strip()):
        return ""
    return checks.text(value, what, LONGEST_PREFIX)


def _asked(call: Any, stamp: dict[str, Any]) -> tuple[dict[str, Any], str | None, str, int | None, str]:
    """A call, checked: the owner's message of it, which waits and carries `stamp`, and the quote,
    lines, thought and prefix the call names.

    A call may carry all four whatever it asks for, so each is checked when it is there, read or
    not. One that is null is one not given, and lines and a prefix not given are "".
    """
    checks.keys(call, "a call", ("request", "call", "text"), ("quote", "lines", "thought", "prefix"))
    message = {
        "by": "you",
        "text": checks.text(call["text"], "a call's text", kinds.TEXT_CAP),
        **stamp,
        "request": checks.text(call["request"], "a call's request", LONGEST_REQUEST),
        "call": _called(call["call"]),
        "waiting": True,
    }
    quote, lines, thought_id = call.get("quote"), call.get("lines"), call.get("thought")
    if quote is not None:
        checks.text(quote, "a call's quote", LONGEST_QUOTE)
    if thought_id is not None:
        _id(thought_id)
    return message, quote, "" if lines is None else _lines(lines, "a call"), thought_id, _prefix(call.get("prefix"))


def _places(calls: Any, found: list[anchor.Found | None] | None) -> list[anchor.Found | None]:
    """The place found for each call of a turn, None where none was, once the turn is checked as a whole."""
    if not isinstance(calls, list) or not calls:
        raise checks.Refused("a turn must list one call or more")
    if len(calls) > kinds.TURN_CAP:
        raise checks.Refused(f"a turn lists at most {kinds.TURN_CAP} calls")
    if found is None:
        return [None] * len(calls)
    if len(found) != len(calls):  # the caller's mistake, which no route should answer as a refusal
        raise TypeError("found must hold one entry for each call")
    return found


def _surfaced(data: dict[str, Any], kind: str, words: str | None, prefix: str) -> dict[str, Any] | None:
    """The open thought a challenge on the same passage would only duplicate, if one is there."""
    if kind != "challenge":
        return None
    for held in data["thoughts"]:
        same = held["state"] == "open" and held["quote"] == words and held.get("prefix", "") == prefix
        if same and any(m["by"] == "you" and m.get("call") == "challenge" for m in held["messages"]):
            return held
    return None


def filed(data: Any, calls: Any, found: list[anchor.Found | None] | None = None, *, at: Any = "") -> dict[str, Any]:
    """A turn of the owner's: each call is their message, which waits, in the thought it replies to or in a new one.

    A reply joins its thought, which is open again. A chat opens a thought on the whole note, and a
    challenge, an ask and a draw one under their quote; a duplicate challenge joins its open thought.
    A call whose request a message already carries is left out once it is checked, so a turn filed
    twice is filed once. Two calls of one turn that carry one request are refused, as av's own check
    of a turn refuses them: a retry sends a turn again, never one call of it twice. One call refused
    is the turn refused.

    `found` holds for each call what `anchor.find` answered for its quote, or None. A thought under
    a quote is filed with the words and lines found, and with the call's own when none were. The
    call's own are checked either way, and its prefix is kept with the thought. `at` is when the
    turn was sent, stored as `say` stores it.
    """
    data = kept(data)
    _writable(calls, "a call")
    places = _places(calls, found)
    stamp = _new_stamp(Stamp(at=at))
    carried = {message.get("request") for thought in data["thoughts"] for message in thought["messages"]}
    sent: set[str] = set()
    for call, place in zip(calls, places, strict=True):
        message, quote, lines, thought_id, prefix = _asked(call, stamp)
        kind = message["call"]
        if kind == "reply" and thought_id is None:
            raise checks.Refused("a reply needs a thought")
        if kind not in ("reply", "chat") and quote is None:
            raise checks.Refused("a challenge, an ask and a draw each need a quote")
        into = _there(data, thought_id) if kind == "reply" else None
        if message["request"] in sent:
            raise checks.Refused("two calls of one turn must not carry the same request")
        sent.add(message["request"])
        if message["request"] in carried:
            continue
        if into is not None:
            _joined(into, message)
        elif kind == "chat":
            _opened(data, None, "", message)
        else:
            words, on = (place.words, place.lines) if place else (quote, lines)
            same = _surfaced(data, kind, words, prefix)
            if same is not None:
                _joined(same, message)
            else:
                _opened(data, words, on, message, prefix)
    return data


def press(data: Any, thought_id: Any, act: Any) -> dict[str, Any]:
    """The owner's press on a thought: its state changes and nothing else.

    A thought that waits cannot be resolved or dismissed until its request is answered or declined,
    and the refusal names it. Reopen and restore take it whatever it waits on.
    """
    data = kept(data)
    if not isinstance(act, str) or act not in _PRESSES:
        raise checks.Refused(f"a press must be one of {', '.join(_PRESSES)}")
    thought = _there(data, thought_id)
    waiting = [message["request"] for message in thought["messages"] if message.get("waiting")]
    closed = {"resolve": "resolved", "dismiss": "dismissed"}.get(act) if waiting else None
    if closed is not None:
        raise checks.Refused(
            f"thought {thought['id']} waits on {', '.join(waiting)}: it cannot be {closed} until the wait clears")
    thought["state"] = _PRESSES[act]
    return data


def shown(data: Any, blocks: list[anchor.Block]) -> list[dict[str, Any]]:
    """Every thought of the file as the page shows it against the note's words now, in `blocks`.

    Each has three more keys: `here`, whether its words are in the note (a thought on the whole
    note always is); `lines`, where they are now, or the stored lines when they are gone; and
    `waiting`, whether a message of it waits.
    """
    answer = []
    for thought in kept(data)["thoughts"]:
        quote, prefix = thought["quote"], thought.get("prefix", "")
        found = None if quote is None else anchor.find(blocks, quote, thought["lines"], prefix)
        answer.append({
            **thought,
            "here": quote is None or found is not None,
            "lines": found.lines if found else thought["lines"],
            "waiting": any(message.get("waiting", False) for message in thought["messages"]),
        })
    return answer
