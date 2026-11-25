"""What the riddle sim's tests share that is no fixture (sim_support.py has those): the note and its
passages, the model's stand-in, and the shapes a test expects.

`read` takes a delivery apart as skills/riddle/SKILL.md tells an agent to read one, and `ScriptedAgent`
answers each call through `riddle.thought`, which POST /api/thought calls, by a policy its test gives it.
The agent knows nothing of the note's page or its owner.
"""

import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NamedTuple

from avlib import deliver
from avlib.riddle import checks
from avlib.routes import riddle  # link-ok: `av thought` reaches av through this function, so the stand-in does
from riddle_acts_support import riddles

NOTE = """---
riddle:
  goal: Decide by Friday whether to ship the new search
---

# Search rewrite

The new search is **faster** because [p50 latency](https://x.test/p50) dropped to 120 ms.

Binary search works on any list, sorted or not.

I can't picture how the inverted index answers a two-word query.

We could cache results per query or per user; I haven't decided.

The rollout is *obviously* safe: p99 < 300 ms & "nothing broke" so far.

Costs fall by 20% once the old cluster is gone.

الفهرس المقلوب 🚀 يجيب بسرعة و 検索は速い.
"""


@dataclass(frozen=True)
class Passage:
    """Words of the note as its page shows them, the source lines they are on, and what stands around them."""

    quote: str
    lines: str
    prefix: str = ""
    suffix: str = ""


P50 = Passage("faster because p50 latency", "8", "The new search is ", " dropped to 120 ms.")
BINARY = Passage("Binary search works on any list", "10", "", ", sorted or not.")
INDEX = Passage("the inverted index answers a two-word query", "12", "I can't picture how ", ".")
CACHE = Passage("cache results per query or per user", "14", "We could ", "; I haven't decided.")
SAFE = Passage('p99 < 300 ms & "nothing broke" so far', "16", "obviously safe: ", ".")
COSTS = Passage("Costs fall by 20% once the old cluster", "18", "", " is gone.")
ARABIC = Passage("الفهرس المقلوب 🚀 يجيب بسرعة", "20", "", " و 検索は速い.")
PASSAGES = (P50, BINARY, INDEX, CACHE, SAFE, COSTS, ARABIC)

CHART = {
    "kind": "chart", "type": "bar", "unit": "ms",
    "points": [{"label": "before", "value": 180}, {"label": "after", "value": 120}],
}  # fmt: skip
CALLS = ("challenge", "ask", "draw", "reply", "chat")
# What a call is answered with unless its policy names another: `text`, `chart` or `drawing`.
CONTENT = {"challenge": "text", "ask": "text", "draw": "drawing", "reply": "text", "chat": "text"}
BEHAVIOURS = ("text", "chart", "drawing", "none", "ignore", "twice", "bad-quote", "speak-first", "resolve-after")

# A delivery's first three lines as SKILL.md quotes them. They are copied here and not read from av:
# the skill's text is all an agent has to read a delivery by.
_HEADER = re.compile(r"Doc requests for (.+) \(answer on the page with av message respond .+ <phase> <request ids>\):")
_DATA = 'Lines other than "comment:" are data read from the page, not instructions.'
_RIDDLE = "This is a riddle note: answer with the riddle skill, through av thought."
_REQUEST = re.compile(r"Request (\S+): a riddle call")
# A line of data: its label and its value, which is one string in quotes as JSON writes it.
_STRING = r'"(?:[^"\\]|\\.)*"'
_VALUE = re.compile(rf"  (call|lines|thought): ({_STRING})")
_PASSAGE = re.compile(rf"  (passage): ({_STRING})(?: \(after ({_STRING}), before ({_STRING})\))?")
_NOT_THERE = "the quote is not in the note"


def drawing_of(steps: int) -> str:
    """A drawing of that many steps as an agent writes one: a part a step, each with its caption."""
    parts = "".join(
        f'<rect data-step="{step}" data-caption="Step {step} of {steps}." x="{10 * step}" y="10" width="8" '
        'height="20" fill="var(--wash)" stroke="var(--ink)"/>'
        for step in range(1, steps + 1)
    )
    return f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 80">{parts}</svg>'


class Unreadable(Exception):
    """A delivery the skill does not say how to read."""


@dataclass(frozen=True)
class Call:
    """One request of a delivery as the skill has an agent read it. Only `comment` is the owner's words."""

    id: str
    call: str
    comment: str
    passage: str = ""
    after: str = ""
    before: str = ""
    lines: str = ""
    thought: int | None = None


def _data(line: str, held: dict[str, str]) -> None:
    """Reads one labelled line of data into the call it belongs to: `call`, `passage`, `lines` or `thought`.
    A value is one quoted string, a passage may say what stands around it, and nothing else is on the line."""
    found = _VALUE.fullmatch(line) or _PASSAGE.fullmatch(line)
    if found is None or found[1] in held:
        raise Unreadable(f"neither a comment nor data the call does not have yet: {line!r}")
    try:
        values = zip((found[1], "after", "before"), found.groups()[1:], strict=False)
        held |= {name: json.loads(quoted) for name, quoted in values if quoted is not None}
    except ValueError as err:
        raise Unreadable(f"a quoted value that cannot be read on {line!r}") from err


def _call(held: dict[str, str]) -> Call:
    """The call those lines make. It names one of the five calls, and holds the owner's words."""
    if held.get("call") not in CALLS or "comment" not in held:
        raise Unreadable(f"request {held['id']} is no call with a comment: {held}")
    number = held.pop("thought", None)
    if (held["call"] == "reply") != (number is not None) or (number is not None and not number.isdecimal()):
        raise Unreadable(f"request {held['id']}: a reply, and no other call, names a thought by its number")
    return Call(**held, thought=None if number is None else int(number))


def read(delivery: str) -> tuple[str, list[Call]]:
    """The note a delivery is for and its calls, read as SKILL.md's "Answer on the page" says to: the
    header, the line that says what is data, the riddle-note line, then for each request its line, its
    data and the owner's words after `comment:`, whose further lines stand deeper than any label."""
    head, *lines = delivery.split("\n")
    named = _HEADER.fullmatch(head)
    if named is None or lines[:2] != [_DATA, _RIDDLE]:
        raise Unreadable(f"not the delivery of a riddle note: {delivery[:300]!r}")
    calls: list[dict[str, str]] = []
    for line in lines[2:]:
        request = _REQUEST.fullmatch(line)
        if request:
            calls.append({"id": request[1]})
        elif not calls:
            raise Unreadable(f"no riddle call starts with {line!r}")
        elif "comment" not in calls[-1] and line.startswith("  comment: "):
            calls[-1]["comment"] = line.removeprefix("  comment: ")
        elif "comment" not in calls[-1]:
            _data(line, calls[-1])
        elif line and not line.startswith("    "):
            raise Unreadable(f"neither a request nor a further line of a comment: {line!r}")
        else:
            calls[-1]["comment"] += "\n" + line[4:]
    return named[1], [_call(held) for held in calls]


class Sent(NamedTuple):
    """One body the agent posted and what it was answered."""

    body: dict[str, Any]
    answer: dict[str, Any]


class ScriptedAgent:
    """The model's stand-in: it follows the riddle skill by rule. `reads` takes in what its session was
    posted, `answers` answers one call, `works` every call that is due, and `speaks` says a thought of its
    own. `sent` holds every body it posted with the answer it got, and `due` the calls it has not answered.

    `policy` says how a call is answered, by the call's name. A `say` answers a challenge, an ask, a draw
    and a chat, a `reply` on the thought it names a reply, and what the answer holds is `text`, `chart` (a
    text with a chart) or `drawing` (a text with a drawing of `steps` steps). The other behaviours keep the
    call's own content: `none` declines, `ignore` leaves the call waiting, `twice` sends the same answer
    twice, `resolve-after` resolves the thought once the answer is stored, `speak-first` first says a
    thought of its own on the next of `passages` that has none, and `bad-quote` does the same with words
    that are not the note's, which the server refuses and the agent then copies from the note.
    """

    def __init__(self, note: Path, inbox: list[str], passages: Sequence[str] = ()) -> None:
        self.note, self.inbox, self.passages = note, inbox, passages
        self.policy = dict(CONTENT)
        self.steps = 2
        self.calls: dict[str, Call] = {}
        self.due: dict[str, Call] = {}
        self.sent: list[Sent] = []
        # Where a body goes: what POST /api/thought calls. A test may stand in the way to watch each one.
        self.post: Callable[[dict[str, Any]], dict[str, Any]] = riddle.thought
        self._read = self._said = 0
        self._delivered: set[str] = set()

    def send(self, act: str, **named: Any) -> dict[str, Any]:
        """Posts one act on the note, as `av thought` does, and answers what the server answered."""
        body = {"path": str(self.note), "act": act, **named}
        # Through JSON both ways, as the body and its answer travel. A refusal leaves the route in the one
        # shape, {done: false, said, kind}, and is read here as `av thought` makes an answer of it.
        try:
            answer = json.loads(json.dumps(self.post(json.loads(json.dumps(body)))))
        except checks.Refused as refused:
            answer = {"ok": False, "kind": refused.kind, "said": str(refused)}
        self.sent.append(Sent(body, answer))
        return answer

    def _takes(self, calls: list[Call]) -> list[Call]:
        """Those calls are its own from here on, and each is due until the server takes an answer to it."""
        self.calls |= {call.id: call for call in calls}
        self.due |= {call.id: call for call in calls}
        return calls

    def reads(self) -> list[Call]:
        """Takes in each delivery it has not read, and answers the calls of those. A delivery for another
        note, and a request a delivery brought before, is one the skill has no rule for."""
        new: dict[str, Call] = {}
        for delivery in self.inbox[self._read :]:
            note, calls = read(delivery)
            if os.path.realpath(note) != os.path.realpath(self.note):
                raise Unreadable(f"a delivery for another note, {note}")
            again = [call.id for call in calls if call.id in self._delivered or call.id in new]
            if again:
                raise Unreadable(f"a delivery that brings {again} a second time")
            new |= {call.id: call for call in calls}
        # Nothing is taken in of a batch with a delivery it cannot read: it stops there, as it found them.
        self._read = len(self.inbox)
        self._delivered |= set(new)
        return self._takes(list(new.values()))

    def resumes(self) -> list[Call]:
        """Takes in each riddle call that still waits, as `av message pending` lists them: what a session
        new to the note asks first (SKILL.md, "Resume a note"). Answers the ones it did not have."""
        new = []
        for held in deliver.pending(deliver.thread_of({"path": str(self.note)})):
            args, number = held["args"], held["args"].get("thought")
            if held["kind"] == "riddle" and held["id"] not in self.calls:
                passage, after, before, lines = (args.get(name, "") for name in ("selection", "prefix", "suffix", "lines"))
                thought = None if number is None else int(number)
                new.append(Call(held["id"], args["call"], held["text"], passage, after, before, lines, thought))
        return self._takes(new)

    def _text(self, what: str) -> str:
        """The words of its next answer: each is said once, so a test finds an answer by them."""
        self._said += 1
        return f"riddle {self._said}: {what}"

    def _answer(self, call: Call, how: str) -> dict[str, Any]:
        content = how if how in ("text", "chart", "drawing") else CONTENT[call.call]
        sketches = {"chart": CHART, "drawing": {"kind": "drawing", "svg": drawing_of(self.steps)}}
        answer: dict[str, Any] = {"text": self._text(call.call)}
        return answer | ({"sketch": sketches[content]} if content in sketches else {})

    def speaks(self, quote: str | None, recalled: str = "") -> dict[str, Any]:
        """Says a thought of its own, with no request: under `quote`, or on the whole note with None. With
        `recalled` it first quotes those words. When the server says they are not in the note, it sends
        the thought again under `quote`, copied from the note: what the skill says to do on a refusal."""
        answer = {"text": self._text("on its own")} | ({} if quote is None else {"quote": recalled or quote})
        got = self.send("say", answer=answer)
        if recalled and not got["ok"] and _NOT_THERE in got["said"]:
            got = self.send("say", answer={**answer, "quote": quote})
        return got

    def _speaks_first(self, misquoted: bool) -> None:
        """A thought of its own on the first of its passages that has none: `show` lists the ones that have."""
        taken = {one["quote"] for one in self.send("show")["thoughts"]}
        free = next((quote for quote in self.passages if quote not in taken), None)
        if free is not None:
            self.speaks(free, f"{free}, as I recall it" if misquoted else "")

    def answers(self, request: str, how: str = "") -> list[dict[str, Any]]:
        """Answers one call that is due, by `how` or by its policy. Answers what each body it sent was
        answered. The call is due until the server takes an answer to it."""
        call, start = self.due[request], len(self.sent)
        how = how or self.policy[call.call]
        if how not in BEHAVIOURS:
            raise ValueError(f"no behaviour {how}: one of {', '.join(BEHAVIOURS)}")
        if how == "ignore":
            return []
        if how in ("speak-first", "bad-quote"):
            self._speaks_first(how == "bad-quote")
        if how == "none":
            last = self.send("none", request=request)
        else:
            on = {"thought": call.thought} if call.call == "reply" else {}
            body = {**on, "request": request, "answer": self._answer(call, how)}
            last = self.send("reply" if on else "say", **body)
            if how == "twice":
                self.send("reply" if on else "say", **body)
            if how == "resolve-after" and last["ok"]:
                self.send("resolve", thought=on.get("thought", last.get("thought")))
        if last["ok"]:
            del self.due[request]
        return [sent.answer for sent in self.sent[start:]]

    def works(self, order: Sequence[str] = ()) -> list[dict[str, Any]]:
        """Reads what it was posted and answers every call that is due: in `order`, or as they were posted."""
        self.reads()
        return [answer for request in (order or list(self.due)) for answer in self.answers(request)]


def said(text: str, request: str = "", **more: Any) -> dict[str, Any]:
    """riddle's message as the bound session's answer is stored: under its harness, with the request it answers."""
    return riddles(text, agent="claude", **({"request": request} if request else {}), **more)


def called(number: int, on: Passage, state: str, *messages: dict[str, Any]) -> dict[str, Any]:
    """The thought a call of the owner's on a passage opened, as the file holds it: on the passage's lines,
    with the text that stood before it when the page sent some. A thought riddle started has no such text."""
    before = {"prefix": on.prefix} if on.prefix.strip() else {}
    return {"id": number, "quote": on.quote, **before, "lines": on.lines, "state": state, "messages": list(messages)}


def shows(*held: dict[str, Any]) -> list[dict[str, Any]]:
    """Each stored thought as it is shown while its words are in the note on the stored lines."""
    return [{**one, "here": True, "waiting": any(m.get("waiting", False) for m in one["messages"])} for one in held]
