"""What a route asks of a note's thoughts: the one module that turns it into calls of `avlib.riddle.acts`.

`thought` is `POST /api/thought`, which an agent's `av thought` posts to, so the av server stays the
one writer of a thoughts file. A note's page asks under its signed id (routes/shell.py): `get`
answers what it reads, which is its thoughts (`thoughts`), one step of a drawing and the note's
export; `turn` files the owner's calls, and `press` changes one thought's state. Each acts on the
note the page was opened for (`_note`): no path is read from what a page sends.
`tell_doc` is what the server's watch calls when a doc's file changed: it sends the page `doc_event`.

What a route answers is for a caller to branch on:

    it worked    {"ok": True, "thoughts": [...], "rev": "..."}, what `acts` answered
    a refusal    {"ok": False, "kind": ..., "said": ...}: the kind of a `checks.Refused` and its sentence

A refusal is caught by its name. It is a ValueError, and so is a malformed body, which a listener
answers 400 with the sentence alone. An error of the system's under an act (a note or a thoughts
file it would not read or write, a render it would not start) is a refusal too, of the kind
`system` (`_refusal`): the owner and the agent are told in words, as the `doc` event tells a page.
An error that is none of these leaves as itself.

A drawing is SVG an agent wrote, and nothing of it may run or load in the owner's page. So the
thoughts a page is sent, in an answer or an event, hold the addresses of images in a drawing's place
(`_sent`): one image for each step and theme, served under a policy that lets it load nothing. What
`thought` answers the agent's command keeps the SVG.

Every write that worked is told to the note's open pages: a `thoughts` event that holds what `show`
answers, as a page is sent it. The act and its event are done under one lock, so two writes cannot
reach a page in the other order. A riddle note's `doc` event is built and sent under that lock too,
so the thoughts it brings are never older than the ones a page already has. A plain doc's event
brings none, and takes no lock.
"""

from __future__ import annotations

import json
import os
import re
import threading
import traceback
import unicodedata
import urllib.parse
from collections.abc import Collection
from pathlib import Path
from typing import Any

from avlib import core, deliver, kinds, pages, registry, render, subjects, threads
from avlib.riddle import acts, checks, drawing, setup, store
from avlib.routes import common

# The kind of a refusal that no rule made: the system would not read or write the note or its thoughts
# file. The kinds of a `checks.Refused` are `checks.KINDS`.
SYSTEM = "system"
# What `thought` takes as its `act`.
ACTS = ("say", "reply", "none", "resolve", "show")
# What a call of a page's turn may name beside its id and its text, each with the argument of a
# riddle request it is filed as.
_ARGS = {
    "call": "call",
    "quote": "selection",
    "prefix": "prefix",
    "suffix": "suffix",
    "lines": "lines",
    "thought": "thought",
}
# Held around a write and the event that tells the pages of it, and around the building and the
# sending of a riddle note's `doc` event. One for every note is enough: an act takes about 30 ms.
# A turn holds it while its requests are posted to the note's session too.
_LOCK = threading.Lock()
# What a GET of a note's page is answered: the status, the headers and the body.
Answer = tuple[int, dict[str, str], bytes]
# One step of a drawing, as its address goes on after the page's own: the thought's id, the
# message's place in the thought, the step and the theme. A number is ASCII digits, and no more of
# them than the greatest id has, so each is read as a number whatever was sent.
_NUMBER = "([0-9]{1,16})"
_FRAME = re.compile(rf"/drawing/{_NUMBER}/{_NUMBER}/{_NUMBER}\.({'|'.join(common.THEMES)})\.svg")
# The policy a frame is served under. Opened as a document, the frame then loads nothing and runs
# nothing. `sandbox` alone would still let an address in a style load, and a drawing's `style` may
# hold one the check lets through (`image-set()`). The styles of its own parts still apply.
_LOADS_NOTHING = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def _folded(path: str) -> str:
    """A path as a volume that ignores case and Unicode form compares it: `store._lock` folds a name
    the same way."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", path).casefold())


def _spellings(path: str) -> list[str]:
    """Every spelling av keeps the note `path` names by: the thread, the binding and the rows of its
    pages are each under one. That is `deliver.canonical` of the path a page was opened with, which
    keeps a name as it was given, while a volume that folds case or Unicode form finds the one file
    under every spelling of its name. So av can hold several for one note: two pages opened under
    two, or the row a page opened long ago left. Each subject av has that is the same file under
    another spelling of the same path is one of them.

    The path's own spelling is the first when av has it, and the others follow in one order, so two
    calls answer the same. A note av has under no spelling is new to it, and is spelled as
    `canonical` spells the path."""
    spelled = deliver.canonical(path)
    known = {deliver.thread_key(row) for row in registry.load_pages().values()} | set(registry.load()["files"])
    folded = _folded(spelled)
    others = [other for other in sorted(known - {spelled}) if _folded(other) == folded and _same_file(other, spelled)]
    return [spelled, *others] if spelled in known or not others else others


def _same_file(one: str, other: str) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:  # one of the two is not there: no file is the same as it
        return False


def _pages(spellings: Collection[str]) -> dict[str, str]:
    """Each page opened for a note under one of those spellings: its signed id, and that spelling."""
    rows = ((page, deliver.thread_key(row)) for page, row in registry.load_pages().items())
    return {core.sign(page): spelled for page, spelled in rows if spelled in spellings}


def _subject(path: str, request: Any = None) -> str:
    """The note `path` names, under the one of its spellings (`_spellings`) the owner's page uses:
    an act reads the thread and the binding there. With a request the act answers, that is the
    spelling whose thread holds it, since the owner's page filed it there. With none, or one no
    thread holds, it is a spelling a page listens under now. With no such page it is the first."""
    spellings = _spellings(path)
    if len(spellings) == 1:
        return spellings[0]
    if isinstance(request, str) and request:
        for spelled in spellings:
            if request in threads.Thread(spelled).requests:
                return spelled
    heard = {spelled for signed, spelled in _pages(spellings).items() if deliver.SUBSCRIBERS.get(signed)}
    return next((spelled for spelled in spellings if spelled in heard), spellings[0])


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


def _refusal(note: Path, refused: checks.Refused | OSError) -> dict[str, Any]:
    """A refusal of an act on `note` as every route answers it: the kind of a `checks.Refused` and
    its sentence. An OSError under the act is one of the kind `system`: the system would not go on,
    and nothing was written.

    Its sentence says what the system said (`strerror`) and never the error's own text, which holds
    the whole path: an error the system gave no reason for is "a system error". A file is named by
    its name, and only the one the error is of. A read's error names its file, the note or the
    thoughts file: nothing else opens either by its name. One out of the store's write is of the
    thoughts file, whatever part of the write it names: the folder, the new file or none. Any
    other is of no file of the note's (the render starts a process), so the note is named as what
    the act was on."""
    if isinstance(refused, checks.Refused):
        return {"ok": False, "kind": refused.kind, "said": str(refused)}
    why, kept = refused.strerror or "a system error", store.path(note)
    read = next((file for file in (note, kept) if refused.filename == str(file)), None)
    if read:
        said = f"{read.name} cannot be read: {why}"
    elif _in_the_write(refused):
        said = f"{kept.name} cannot be written: {why}"
    else:
        said = f"{note.name}: the system said: {why}" if refused.strerror else f"{note.name}: {why}"
    return {"ok": False, "kind": SYSTEM, "said": said}


def _in_the_write(refused: OSError) -> bool:
    """The error was raised under `store.write`. The change that is handed reads no file, so the
    error is of the write itself."""
    write = store.write.__code__
    return any(frame.f_code is write for frame, _ in traceback.walk_tb(refused.__traceback__))


def _steps(frames: list[drawing.Frame]) -> dict[int, drawing.Frame]:
    """Each frame of a drawing under the number its address names it by: its step, from 1. The one
    frame of a drawing with no step is 0, and it is the only frame with no caption: a step must
    have one (`drawing.check`)."""
    return dict(enumerate(frames, 1 if frames[0].caption else 0))


def _addressed(message: dict[str, Any], thought: int, at: int) -> dict[str, Any]:
    """The message at the place `at` of that thought, as a page is sent it. A drawing it carries is
    its steps: for each one its caption and, by theme, the address of its image (`_image`). An
    address goes on from the page's own, so it holds no page id, and both themes are sent: a page
    that switches asks for the other one's images. Any other message is answered as it is."""
    sketch = message.get("sketch")
    if sketch is None or sketch["kind"] != "drawing":
        return message
    # A caption is the same in any inks, and making every frame of a drawing is cheap: it has at
    # most 12 steps and 64 KB.
    frames = _steps(drawing.frames(sketch["svg"], pages.inks("dark")))
    images = f"drawing/{thought}/{at}"
    steps = [
        {"caption": frame.caption, "src": {theme: f"{images}/{step}.{theme}.svg" for theme in common.THEMES}}
        for step, frame in frames.items()
    ]
    return {**message, "sketch": {"kind": "drawing", "steps": steps}}


def _sent(shown: dict[str, Any]) -> dict[str, Any]:
    """What `show` answers, as a page is sent it: the same, with each drawing as the addresses of
    its images, and every other kind of sketch as it is. Everything this module sends a page passes
    here. `shown` itself is not changed: `thought` answers the agent's command with it, drawing
    and all."""
    thoughts = [
        {**one, "messages": [_addressed(message, one["id"], at) for at, message in enumerate(one["messages"])]}
        for one in shown["thoughts"]
    ]
    return {**shown, "thoughts": thoughts}


def _tell(subject: str, shown: dict[str, Any]) -> dict[str, Any]:
    """Sends each open page of the note its thoughts, which are what `show` answered, as a page is
    sent them (`_sent`). A page opened under another spelling of the note's path shows the same
    thoughts file, and is sent them too (`_spellings`). The pages of `subject` itself are told
    whatever the system resolves it to by now: a folder of its path may have become a link.
    Answers what it sent, for a route that answers its page the same."""
    sent = _sent(shown)
    for signed in _pages({subject, *_spellings(subject)}):
        deliver.publish(signed, "thoughts", sent)
    return sent


def _close(subject: str, request: str) -> None:
    """The av request an answer names is done with that answer, so the agent sends no second one. A
    thread that does not have the id changes nothing: the thoughts file is the record."""
    held = threads.Thread(subject).requests.get(request)
    if held is not None and held.status not in threads.DONE:
        deliver.respond(subject, "done", [request], None)


def _acted(note: Path, act: str, body: dict[str, Any], request: str, agent: str) -> dict[str, Any]:
    """The act of a body `thought` checked, and no more: what `acts` answered. A request that was
    answered before is no refusal: nothing is written, and the answer is the thoughts as they are,
    with `already`."""
    try:
        if act == "say":
            return acts.say(note, body.get("answer"), request, agent=agent)
        if act == "reply":
            return acts.reply(note, body["thought"], body.get("answer"), request, agent=agent)
        if act == "none":
            return acts.none(note, request)
        return acts.press(note, body["thought"], "resolve")
    except checks.Refused as refusal:
        if refusal.kind != checks.ANSWERED:
            raise
        return {**acts.show(note), "already": True}


def _written(subject: str, act: str, body: dict[str, Any]) -> dict[str, Any]:
    """One write of a body `thought` checked, and what follows it: the pages are told, and the
    request an answer names is closed. The caller holds the lock. Answers what `thought` answers.

    A request that was answered before is a success told twice: nothing is written, no page is
    told, and the answer is the thoughts as they are, with `already`. Its av request is closed all
    the same, since the first answer may not have got that far.

    Only the act is refused here. An error under what follows it leaves as itself: the thought is
    written by then, and an answer that says it was not would be sent again for nothing.
    """
    note = Path(subject)
    request = "" if act == "resolve" else body.get("request", "")  # a resolve answers no request
    try:
        answered = _acted(note, act, body, request, _agent(subject))
    except (checks.Refused, OSError) as refused:
        return _refusal(note, refused)
    if "already" not in answered:
        _tell(subject, answered)
        if act == "say":
            answered = {**answered, "thought": _said_in(answered["thoughts"], request)}
    if request != "":
        _close(subject, request)
    return {"ok": True, **answered}


def thought(body: dict[str, Any]) -> dict[str, Any]:
    """One act on the thoughts of the note `path` names, however the caller spells it (`_subject`).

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
    subject = _subject(path, None if act == "resolve" else body.get("request"))
    if act != "show":
        with _LOCK:
            return _written(subject, act, body)
    try:
        return {"ok": True, **acts.show(Path(subject))}
    except (checks.Refused, OSError) as refused:
        return _refusal(Path(subject), refused)


def _note(row: str) -> Path:
    """The note a page was opened for: a file av shows as a doc. It is told by the page's row, never
    by anything the page says. Any other page (an HTML page, a board, an app) has no riddle routes:
    ValueError."""
    subject = subjects.read(row)
    if not isinstance(subject, subjects.File) or render.kind_of(Path(subject.path)) != "doc":
        raise ValueError("only a note's page has thoughts")
    return Path(subject.path)


def _layout(raw: bytes) -> str:
    """How a page lays a note of these bytes out: `riddle` when its front matter has a `riddle:` key."""
    return "riddle" if setup.is_riddle(raw) else "plain"


def thoughts(row: str) -> dict[str, Any]:
    """`GET /p/<signed>/thoughts`: the thoughts of the page's note as a page is sent them, with the
    note's `layout` and its `setup`: the values, whether the block is one av edits, and why not.
    A plain note has no setup, None, and is shown the thoughts it has."""
    note = _note(row)
    try:
        shown = acts.show(note)
        raw = note.read_bytes()
    except (checks.Refused, OSError) as refused:
        return _refusal(note, refused)
    found = setup.read(raw)
    said = None if found is None else {"values": found.values, "editable": found.editable, "why": found.why}
    return {"ok": True, "layout": _layout(raw), **_sent(shown), "setup": said}


def _in_words(note: Path, refused: checks.Refused | OSError) -> Answer:
    """A refusal as a GET that answers no JSON is answered it: 409, with the sentence (`_refusal`)
    as text."""
    return 409, {"Content-Type": "text/plain; charset=utf-8"}, _refusal(note, refused)["said"].encode()


def _image(note: Path, named: re.Match[str]) -> Answer | None:
    """`GET /p/<signed>/drawing/<thought>/<message>/<step>.<theme>.svg`: the frame of that step of
    the drawing which that message of the note's thoughts carries, in the theme's inks, as an image
    that can load nothing. None when the address names no frame: no such thought, message, drawing
    or step, whatever `acts.frames` refused it for. A thoughts file the system would not read is
    said in words (`_in_words`).

    The frame is served as it was made from a checked drawing. It is not checked itself: the frame
    of a drawing near the size cap can be larger than the cap."""
    thought, message, step = (int(part) for part in named.group(1, 2, 3))
    inks = pages.inks(named[4])
    try:
        frames = acts.frames(note, thought, message, inks)
    except checks.Refused:
        return None
    except OSError as error:
        return _in_words(note, error)
    frame = _steps(frames).get(step)
    if frame is None:
        return None
    return 200, {"Content-Type": "image/svg+xml", "Content-Security-Policy": _LOADS_NOTHING}, frame.svg.encode()


def _export(note: Path, query: str) -> Answer:
    """`GET /p/<signed>/export?thoughts=0|1`: the note as Markdown, with its thoughts under it for 1
    (`acts.exported`), as a download under the note's own file name. A refusal is answered 409 with
    its sentence as text (`_in_words`), and is no download. Any other query is a ValueError."""
    asked = urllib.parse.parse_qs(query).get("thoughts")
    if asked not in (["0"], ["1"]):
        raise ValueError("an export takes thoughts=0 or thoughts=1")
    try:
        text = acts.exported(note, asked == ["1"])
    except (checks.Refused, OSError) as refused:
        return _in_words(note, refused)
    # A header holds Latin-1 and a file's name any character, so the name goes as `filename*`
    # (RFC 6266): UTF-8, with each byte that is no letter, digit or one of `-._~` written out.
    name = urllib.parse.quote(note.name, safe="")
    download = f"attachment; filename*=UTF-8''{name}"
    return 200, {"Content-Type": "text/markdown; charset=utf-8", "Content-Disposition": download}, text.encode()


def get(row: str, rest: str, query: str) -> Answer | None:
    """What a GET of a note's page is answered for `rest`, the path after the page's own, and the
    query after that: its thoughts as JSON (`thoughts`), the note's export (`_export`) or one step
    of a drawing (`_image`). None for any other path, which is not found. A page that is no note's
    has none of the three: ValueError."""
    if rest == "/thoughts":
        return 200, {"Content-Type": "application/json"}, json.dumps(thoughts(row)).encode()
    if rest == "/export":
        return _export(_note(row), query)
    named = _FRAME.fullmatch(rest)
    return _image(_note(row), named) if named else None


def _request(call: Any) -> dict[str, Any]:
    """One call of a page's turn as the av request it is filed as: of kind `riddle`, under the id
    the page made for it, with the call's text and, as its arguments, what else the call names. A
    null value is one not given, and the thought a reply names goes as text, as every argument does.

    `kinds.check` checks what this answers. Only the call's keys are checked here: one that is not
    a call's would otherwise be dropped unseen."""
    if not isinstance(call, dict) or not call.keys() <= {"id", "text", *_ARGS}:
        raise ValueError(f"a call is an object of id, text, {', '.join(_ARGS)}")
    args = {arg: call[key] for key, arg in _ARGS.items() if call.get(key) is not None}
    number = args.get("thought")
    if isinstance(number, int) and not isinstance(number, bool):
        args["thought"] = str(number)
    return {"id": call.get("id"), "kind": "riddle", "text": call.get("text"), "args": args}


def _asked(call: dict[str, Any]) -> dict[str, Any]:
    """That call as `acts.file_turn` takes it: the page's id is the request its message waits under.
    What stood before the quote is kept with its thought, to tell its place where the words stand
    twice. What stands after it is for the agent alone, and no part of a thought."""
    named = {key: call[key] for key in ("call", "text", "quote", "prefix", "lines", "thought") if key in call}
    return {"request": call["id"], **named}


def no_call(requests: list[Any]) -> None:
    """What every route that files requests but a note's turn asks first: ValueError when one of
    them is a riddle call. A note's turn alone files one (`turn`), after writing the thought it
    waits in, and one filed by another route would wait in no thought."""
    if any(isinstance(one, dict) and one.get("kind") == "riddle" for one in requests):
        raise ValueError("a riddle call is filed by a note's turn")


def turn(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST /p/<signed>/turn`: the owner's calls on the page's note, `{"calls": [...]}`, filed once.

    A call holds `id` (24 lower-case hex characters the page made for its draft), `call`, `text`,
    and by call `quote`, `lines`, `prefix`, `suffix` and `thought`. The order matters: the turn is
    checked as av requests, then each call's message is written into the thoughts file as waiting
    under the call's id, then the turn is filed with av's delivery under the same ids, then the
    pages are told. Only a riddle note takes the write, so a call is filed for no other page. Both
    stores skip an id they have: when the delivery fails the page sends the turn again, and a turn
    sent twice is one turn.

    Answers the thoughts with what the delivery answers (`requests`, `agentConnected`), each
    request with its status as the thread has it once the turn was posted. A body or a
    call of another shape, and a turn `kinds.check` does not take, is a ValueError; nothing is
    written then, nor on a refusal."""
    note, subject = _note(row), deliver.thread_key(row)
    if list(body) != ["calls"] or not isinstance(body["calls"], list):
        raise ValueError("a turn is calls, a list, and nothing else")
    requests = [_request(call) for call in body["calls"]]
    with _LOCK:
        kinds.check(requests)
        try:
            shown = acts.file_turn(note, [_asked(call) for call in body["calls"]])
        except (checks.Refused, OSError) as refused:
            return _refusal(note, refused)
        filed = deliver.submit_requests(subject, requests)
        # The delivery answers each request as it was filed, before the flush that posts it to the
        # session: one the session was just sent would read as held. The thread is read again. A
        # request that read lacks (a second server that writes during a restart can cut its line
        # short) keeps the status it was filed with: the thoughts are written, and the pages are
        # still to be told.
        now = threads.Thread(subject).requests
        filed["requests"] = [
            {**one, "status": now[one["id"]].status if one["id"] in now else one["status"]} for one in filed["requests"]
        ]
        sent = _tell(subject, shown)
    return {"ok": True, **sent, **filed}


def press(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST /p/<signed>/thought`: the owner's press on one thought of the page's note, `{"id": <a
    whole number>, "act": "resolve" | "reopen" | "dismiss" | "restore"}`. It sends no revision: a
    press is on the thought as it is now. Answers the thoughts. What the two may hold is `acts`'s
    to refuse; a body of other keys is a ValueError."""
    note, subject = _note(row), deliver.thread_key(row)
    if sorted(body) != ["act", "id"]:
        raise ValueError("a press is id and act, and nothing else")
    with _LOCK:
        try:
            shown = acts.press(note, body["id"], body["act"])
        except (checks.Refused, OSError) as refused:
            return _refusal(note, refused)
        sent = _tell(subject, shown)
    return {"ok": True, **sent}


def doc_event(path: Path, raw: bytes) -> dict[str, Any]:
    """What a page is sent when its doc's file changed to the bytes `raw`: the doc's render (`html`)
    and its `layout`. For a riddle note also its `thoughts` and their revision, `thoughtsRev`,
    shown against the note as it is after that change, so the text and where each thought stands
    in it arrive together. The revision is not under `rev`, which a doc's event keeps for the
    note's own.

    Thoughts that cannot be read do not hold the text back: `thoughts` is None and `said` holds the
    sentence of the refusal, which an OSError of a thoughts file that cannot be opened is too
    (`_refusal`). Raises what the render raises."""
    event: dict[str, Any] = {"html": render.render_bytes(raw), "layout": _layout(raw)}
    if event["layout"] == "riddle":
        try:
            shown = acts.show(path)
        except (checks.Refused, OSError) as unread:
            event.update(thoughts=None, said=_refusal(path, unread)["said"])
        else:
            event.update(thoughts=_sent(shown)["thoughts"], thoughtsRev=shown["rev"])
    return event


def tell_doc(signed: str, path: Path) -> None:
    """Sends the page `signed` names the `doc` event of its file, `path`. Raises what the file's
    read raises.

    A riddle note's event is built and sent under the lock of the writes, so no write lands between
    the two: its `thoughts` event would reach the page first, and this event would then bring the
    page older thoughts. A plain doc's event brings no thoughts and takes no lock, so no note's
    write waits while another doc is rendered."""
    raw = path.read_bytes()
    if _layout(raw) != "riddle":
        deliver.publish(signed, "doc", doc_event(path, raw))
        return
    with _LOCK:
        # Read again, now that no write is under way: the note may have changed while this waited.
        deliver.publish(signed, "doc", doc_event(path, path.read_bytes()))
