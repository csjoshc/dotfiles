"""What a route asks of a note's thoughts: the one module that turns it into calls of `avlib.riddle.acts`.

`thought` is `POST /api/thought`, which an agent's `av thought` posts to, so the av server stays the
one writer of a thoughts file. What it answers is for a caller to branch on:

    it worked    {"ok": True, "thoughts": [...], "rev": "..."}, what `acts` answered
    a refusal    {"ok": False, "kind": ..., "said": ...}: the kind of a `checks.Refused` and its sentence

A refusal is caught by its name. It is a ValueError, and so is a malformed body, which the API
answers 400 with the sentence alone. An error that is neither leaves as itself.

Every write that worked is told to the note's open pages: a `thoughts` event that holds what `show`
answers. The act and its event are done under one lock, so two writes cannot reach a page in the
other order.
"""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from avlib import core, deliver, registry, threads
from avlib.riddle import acts, checks

# What `thought` takes as its `act`.
ACTS = ("say", "reply", "none", "resolve", "show")
# Held around a write and the event that tells the pages of it. One for every note is enough: an
# act takes about 30 ms.
_LOCK = threading.Lock()


def _agent(subject: str) -> str:
    """Who answers in a note's thread: the harness of the session it is bound to, "" with none."""
    bound = registry.bound(subject)
    session = registry.session(bound) if bound else None
    return (session.get("harness") or "") if session else ""


def _said_in(shown: list[dict[str, Any]], request: str) -> int:
    """The id of the thought a `say` put its message in, read from what the act answered. With a
    request it is the thought that holds the owner's message of that request. With none it is the
    last of the list, since a new thought is always added at the end."""
    if request == "":
        return shown[-1]["id"]
    return next(
        one["id"] for one in shown if any(m["by"] == "you" and m.get("request") == request for m in one["messages"])
    )


def _tell(subject: str, shown: dict[str, Any]) -> None:
    """Sends each open page of the note its thoughts, as `show` answers them."""
    for page, row in registry.load_pages().items():
        if deliver.thread_key(row) == subject:
            deliver.publish(core.sign(page), "thoughts", shown)


def _close(subject: str, request: str) -> None:
    """The av request an answer names is done with that answer, so the agent sends no second one. A
    thread that does not have the id changes nothing: the thoughts file is the record."""
    held = threads.Thread(subject).requests.get(request)
    if held is not None and held.status not in threads.DONE:
        deliver.respond(subject, "done", [request], None)


def _written(subject: str, act: str, body: dict[str, Any]) -> dict[str, Any]:
    """One write of a body `thought` checked, and what follows it: the pages are told, and the
    request an answer names is closed. The caller holds the lock.

    A request that was answered before is a success told twice: nothing is written, no page is
    told, and the answer is the thoughts as they are, with `already`. Its av request is closed all
    the same, since the first answer may not have got that far.
    """
    note = Path(subject)
    request = "" if act == "resolve" else body.get("request", "")  # a resolve answers no request
    try:
        if act == "say":
            answered = acts.say(note, body.get("answer"), request, agent=_agent(subject))
        elif act == "reply":
            answered = acts.reply(note, body["thought"], body.get("answer"), request, agent=_agent(subject))
        elif act == "none":
            answered = acts.none(note, request)
        else:
            answered = acts.press(note, body["thought"], "resolve")
    except checks.Refused as refusal:
        if refusal.kind != checks.ANSWERED:
            raise
        answered = {**acts.show(note), "already": True}
    else:
        _tell(subject, answered)
        if act == "say":
            answered = {**answered, "thought": _said_in(answered["thoughts"], request)}
    if request != "":
        _close(subject, request)
    return answered


def thought(body: dict[str, Any]) -> dict[str, Any]:
    """One act on the thoughts of the note `path` names, as the caller spells it.

    `act` is one of ACTS. By act the body also holds `answer` (an object; say, reply), `thought` (a
    whole number; reply, resolve) and `request` (text; say and reply may name one, none must).
    `show` reads, and every other act writes.

    A `say` that worked also answers `thought`, the id of the thought its message is in. `say` and
    `reply` store the harness of the session the note's thread is bound to as the message's agent.
    A malformed body is a ValueError, raised before any act.
    """
    path, act, number = body.get("path"), body.get("act"), body.get("thought")
    if not isinstance(path, str) or not path:
        raise ValueError("path must name the note")
    if act not in ACTS:
        raise ValueError(f"act must be one of {', '.join(ACTS)}")
    if act in ("reply", "resolve") and (isinstance(number, bool) or not isinstance(number, int)):
        raise ValueError(f"{act} needs thought, a whole number")
    if act == "none" and "request" not in body:
        raise ValueError("none needs a request")
    subject = deliver.canonical(path)  # a file's thread is kept under its one spelling, as deliver.row_of makes it
    try:
        if act == "show":
            return {"ok": True, **acts.show(Path(subject))}
        with _LOCK:
            return {"ok": True, **_written(subject, act, body)}
    except checks.Refused as refusal:
        return {"ok": False, "kind": refusal.kind, "said": str(refusal)}
