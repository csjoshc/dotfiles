"""What a route writes to a note's thoughts, as calls of `avlib.riddle.acts`; what it reads is riddle_read.py's.

`thought` is `POST /api/thought`, which an agent's `av thought` posts to, so the av server stays the
one writer of a thoughts file. A note's page asks under its signed id (routes/shell.py): `turn` files
the owner's calls, and `press` changes one thought's state; its thoughts, one step of a drawing and the
note's export are `riddle_read.get`'s. Each acts on the note the page was opened for
(`riddle_subject.note`): no path is read from what a page sends.
`tell_doc` is what the server's watch calls when a doc's file changed: it sends the page `doc_event`.

What a route answers is for a caller to branch on:

    it worked    {"ok": True, "thoughts": [...], "rev": "..."}, what `acts` answered
    a refusal    {"done": False, "kind": ..., "said": ...}: the one refusal, of a `checks.Refused`'s kind

A refusal is caught by its name. It is a ValueError, and so is a malformed body, which a listener
answers 400 as {"done": False, "said": ...}. An error of the system's under an act (a note or a thoughts
file it would not read or write, a render it would not start) is a refusal too, of the kind
`system` (`riddle_refusal`): the owner and the agent are told in words, as the `doc` event tells a page.
An error that is none of these leaves as itself.

A drawing is SVG an agent wrote, and nothing of it may run or load in the owner's page. So the
thoughts a page is sent, in an answer or an event, hold the addresses of images in a drawing's place
(`riddle_sent`): one image for each step and theme, served under a policy that lets it load nothing. What
`thought` answers the agent's command keeps the SVG.

Every write that worked is told to the note's open pages: a `thoughts` event that holds what `show`
answers, as a page is sent it. A filing and a pending read each hold the note lock across both
stores. Rendering, quote search and delivery to the session run outside it, so a slow one holds
no other writer. An event is sent only while the thoughts file
is still at the revision it shows (`_tell`), so two writes cannot reach a page in the other order: a
newer write tells its own. A riddle note's `doc` event is checked the same way, so the thoughts it
brings are never older than the ones a page already has. A plain doc's event brings none, and takes
no lock.
"""

from __future__ import annotations

import queue
from collections.abc import Callable
from pathlib import Path
from typing import Any

from avlib import core, deliver, kinds, render, threads
from avlib.riddle import acts, checks, store, thoughts
from avlib.routes import riddle_refusal, riddle_sent, riddle_subject

# What `thought` takes as its `act`. `say-many` files a batch of answers in one write, and `check`
# validates and renders a batch without writing.
ACTS = ("say", "reply", "none", "resolve", "show", "say-many", "check")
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
def _said_in(shown: list[dict[str, Any]], request: str) -> int:
    """The id of the thought a `say` put its message in, read from what the act answered. With a
    request it is the thought that holds the owner's message of that request. With none it is the
    last of the list, since a new thought is always added at the end."""
    if request == "":
        return shown[-1]["id"]
    return next(
        one["id"] for one in shown if any(m["by"] == "you" and m.get("request") == request for m in one["messages"])
    )












def _revision(note: Path) -> str | None:
    """The thoughts file's revision now, None when the system will not read it."""
    try:
        return store.revision(note)
    except OSError:
        return None


def _tell(note: Path, subject: str, shown: dict[str, Any]) -> dict[str, Any]:
    """Sends each open page of the note its thoughts, which are what `show` answered, as a page is
    sent them (`riddle_sent`). A page opened under another spelling of the note's path shows the same
    thoughts file, and is sent them too (`riddle_subject.spellings`). The pages of `subject` itself
    are told whatever the system resolves it to by now: a folder of its path may have become a link.
    The pages and their spellings are read here, after the write, not with the request's own read
    of av's registry: one opened while the act was under way, under any spelling, is told too.

    The event is sent under the note's lock, and only while the file is still at the revision
    `shown` holds: a write after this one tells its own thoughts, and this older event would
    otherwise reach a page after it. Answers what it built, for a route that answers its page."""
    sent = riddle_sent.sent(shown)
    known = riddle_subject.Known.now()
    pages = riddle_subject.pages({subject, *riddle_subject.spellings(subject, known)}, known.pages)
    with store.transaction(note):
        if _revision(note) == shown["rev"]:
            for signed in pages:
                deliver.publish(signed, "thoughts", sent)
    return sent


def replay(row: str, q: queue.Queue) -> None:
    """Sends a page that has just connected its note's thoughts as they are now, so a page whose
    stream dropped resyncs in place instead of loading again. Only a riddle note is sent any: a plain
    doc has no thoughts, and the board opens its stream with the whole board.

    The event is the one a write sends (`_tell`), built outside the note's lock and put on the page's
    queue under it only while the file is still at the revision it shows. A write that lands meanwhile
    sends its own event first, so this older one is never sent after it. A note or thoughts file that
    cannot be read sends nothing: the page's own read says why."""
    try:
        note = riddle_subject.note(row)
        raw = note.read_bytes()
        if riddle_sent.layout(raw) != "riddle":
            return
        before = _revision(note)
        sent = riddle_sent.sent(acts.show(note, raw=raw))
    except (core.Refused, OSError):
        return
    with store.transaction(note):
        if before is not None and _revision(note) == before:
            # Marked, so a page that has not dropped yet keeps to its own read: this is a resync for
            # one that reconnected, not a second source on the first load (shell.js drops it there).
            q.put_nowait(("thoughts", {**sent, "replay": True}))


def _requests(subject: str, spellings: list[str]) -> list[dict[str, Any]]:
    # Every spelling has a journal. Only the Riddle calls share the note's thoughts.
    rows = {row["id"]: row for row in deliver.pending(subject)}
    for other in spellings:
        if other != subject:
            for row in deliver.pending(other):
                if row["kind"] == "riddle":
                    rows.setdefault(row["id"], row)
    return list(rows.values())


def _reconcile(note: Path) -> tuple[list[dict[str, Any]], bool]:
    with store.locked(note):
        # Even during the startup sweep, a new page may have filed under another spelling.
        spellings = riddle_subject.spellings(str(note), riddle_subject.Known.now())
        requests = _requests(str(note), spellings)
        changed, settled = acts.reconcile(note, (row["id"] for row in requests))
    return [row for row in requests if row["kind"] != "riddle" or row["id"] not in settled], changed


def reconcile_at_start(note: Path) -> None:
    """Repair the same waits at startup without rendering or sending an event."""
    try:
        if note.name and store.path(note).is_file():
            _reconcile(note)
    except (core.Refused, OSError) as refused:
        print(f"av: could not reconcile the thoughts of {note.name}: {refused}")


def pending(subject: str) -> list[dict[str, Any]]:
    """List the thread's unfinished requests and repair the waits that guard a thought's actions."""
    note = Path(subject)
    if not note.is_absolute() or not note.name or not store.path(note).is_file():
        return deliver.pending(subject)
    try:
        raw = acts.read_note(note)
        if riddle_sent.layout(raw) != "riddle":
            return deliver.pending(subject)
        requests, changed = _reconcile(note)
    except (core.Refused, OSError) as refused:
        print(f"av: could not reconcile the thoughts of {note.name}: {refused}")
        return deliver.pending(subject)
    if changed:
        try:
            _tell(note, subject, acts.show(note, raw=raw))
        except (core.Refused, OSError) as refused:
            print(f"av: could not show the repaired thoughts of {note.name}: {refused}")
    return requests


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
            return acts.reply(note, body["thought"], body.get("answer"), request, stamp=thoughts.Stamp(agent=agent))
        if act == "none":
            return acts.none(note, request)
        if act == "say-many":
            return acts.say_many(note, body.get("answers"), agent=agent)
        if act == "check":
            return acts.check_many(note, body.get("answers"), body.get("request", ""))
        return acts.press(note, body["thought"], "resolve")
    except checks.Refused as refusal:
        if refusal.kind != checks.ANSWERED:
            raise
        return {**acts.show(note), "already": True}


def _written(subject: str, act: str, body: dict[str, Any], known: riddle_subject.Known) -> dict[str, Any]:
    """One write of a body `thought` checked, and what follows it: the pages are told, and the
    request an answer names is closed. Answers what `thought` answers.

    A request that was answered before is a success told twice: nothing is written, no page is
    told, and the answer is the thoughts as they are, with `already`. Its av request is closed all
    the same, since the first answer may not have got that far.

    Only the act is refused here. An error under what follows it leaves as itself: the thought is
    written by then, and an answer that says it was not would be sent again for nothing.
    """
    note = Path(subject)
    # A resolve answers no request, and a batch carries one in each answer.
    request = "" if act in ("resolve", "say-many", "check") else body.get("request", "")
    try:
        answered = _acted(note, act, body, request, riddle_subject.agent(subject, known))
    except (checks.Refused, OSError) as refused:
        raise riddle_refusal.as_refused(note, refused) from refused
    if act == "check":
        return {"ok": True, **answered}
    if "already" not in answered:
        _tell(note, subject, answered)
        if act == "say":
            answered = {**answered, "thought": _said_in(answered["thoughts"], request)}
    if request != "":
        _close(subject, request)
    if act == "say-many":
        for answer, result in zip(body.get("answers") or [], answered.get("results") or [], strict=True):
            if result.get("ok") and isinstance(answer, dict) and answer.get("request"):
                _close(subject, answer["request"])
    return {"ok": True, **answered}


def thought(body: dict[str, Any]) -> dict[str, Any]:
    """One act on the thoughts of the note `path` names, however the caller spells it (`riddle_subject.subject`).

    `act` is one of ACTS. By act the body also holds `answer` (an object; say, reply), `thought` (a
    whole number; reply, resolve) and `request` (text; say and reply may name one, none must).
    `show` reads, and every other act writes.

    A `say` that worked also answers `thought`, the id of the thought its message is in. `say` and
    `reply` store the harness of the session the note's thread is bound to as the message's agent.
    A malformed body is a ValueError, raised before any act.
    """
    path, act, number = body.get("path"), body.get("act"), body.get("thought")
    if not isinstance(path, str) or not path:
        raise checks.Refused("path must name the note")
    if act not in ACTS:
        raise checks.Refused(f"act must be one of {', '.join(ACTS)}")
    if act in ("reply", "resolve") and (isinstance(number, bool) or not isinstance(number, int)):
        raise checks.Refused(f"{act} needs thought, a whole number")
    if act == "none" and "request" not in body:
        raise checks.Refused("none needs a request")
    if act in ("say-many", "check") and not isinstance(body.get("answers"), list):
        raise checks.Refused(f"{act} needs answers, a list")
    known = riddle_subject.Known.now()
    subject = riddle_subject.subject(path, None if act == "resolve" else body.get("request"), known)
    note = Path(subject)
    try:
        if act == "show":
            return {"ok": True, **acts.show(note)}
        return _written(subject, act, body, known)
    except (checks.Refused, OSError) as refused:
        raise riddle_refusal.as_refused(note, refused) from refused
















def _request(call: Any) -> dict[str, Any]:
    """One call of a page's turn as the av request it is filed as: of kind `riddle`, under the id
    the page made for it, with the call's text and, as its arguments, what else the call names. A
    null value is one not given, and the thought a reply names goes as text, as every argument does.

    `kinds.check` checks what this answers. Only the call's keys are checked here: one that is not
    a call's would otherwise be dropped unseen."""
    if not isinstance(call, dict) or not call.keys() <= {"id", "text", *_ARGS}:
        raise checks.Refused(f"a call is an object of id, text, {', '.join(_ARGS)}")
    args = {arg: call[key] for key, arg in _ARGS.items() if call.get(key) is not None}
    number = args.get("thought")
    if isinstance(number, int) and not isinstance(number, bool):
        args["thought"] = str(number)
    return {"id": call.get("id"), "kind": "riddle", "text": call.get("text"), "args": args}


def _asked(call: dict[str, Any]) -> dict[str, Any]:
    """That call as `acts.file_turn` takes it: the page's id is the request its message waits under.
    What stood before the quote is kept with its thought, to tell its place where the words stand
    twice. What stands after it is for the agent alone, and no part of a thought."""
    named: dict[str, Any] = {key: call[key] for key in ("call", "text", "quote", "prefix", "lines", "thought") if key in call}
    return {"request": call["id"], **named}


def no_call(requests: list[Any]) -> None:
    """What every route that files requests but a note's turn asks first: ValueError when one of
    them is a riddle call. A note's turn alone files one (`turn`), after writing the thought it
    waits in, and one filed by another route would wait in no thought."""
    if any(isinstance(one, dict) and one.get("kind") == "riddle" for one in requests):
        raise checks.Refused("a riddle call is filed by a note's turn")


def _file_turn(
    note: Path, subject: str, calls: list[Any], requests: list[dict[str, Any]]
) -> tuple[dict[str, Any], list[threads.Request]]:
    write = acts.prepare_turn(note, [_asked(call) for call in calls])
    with store.locked(note):
        shown = write()
        entries = deliver.file_requests(subject, requests)
        # Pending may have cleared a wait after a failed append. Retrying files the same id.
        cleared = acts.not_waiting(shown)
        if any(entry.id in cleared and entry.status not in threads.DONE for entry in entries):
            _, changed = _reconcile(note)
            if changed:
                # Every id is present, so the same turn returns the repaired view without rendering again.
                shown = write()
        return shown, entries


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
    note, subject = riddle_subject.note(row), deliver.thread_key(row)
    if list(body) != ["calls"] or not isinstance(body["calls"], list):
        raise checks.Refused("a turn is calls, a list, and nothing else")
    requests = [_request(call) for call in body["calls"]]
    kinds.check(requests)
    try:
        shown, entries = _file_turn(note, subject, body["calls"], requests)
        filed = deliver.send_filed(subject, entries)
        # Delivery's receipt predates the flush, so read the status after posting.
        now = threads.Thread(subject).requests
        filed["requests"] = [
            {**one, "status": now[one["id"]].status if one["id"] in now else one["status"]}
            for one in filed["requests"]
        ]
        sent = _tell(note, subject, shown)
    except (checks.Refused, OSError) as refused:
        raise riddle_refusal.as_refused(note, refused) from refused
    return {"ok": True, **sent, **filed}


def press(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST /p/<signed>/thought`: the owner's press on one thought of the page's note, `{"id": <a
    whole number>, "act": "resolve" | "reopen" | "dismiss" | "restore"}`. It sends no revision: a
    press is on the thought as it is now. Answers the thoughts. What the two may hold is `acts`'s
    to refuse; a body of other keys is a ValueError."""
    note, subject = riddle_subject.note(row), deliver.thread_key(row)
    if sorted(body) != ["act", "id"]:
        raise checks.Refused("a press is id and act, and nothing else")
    try:
        shown = acts.press(note, body["id"], body["act"])
    except (checks.Refused, OSError) as refused:
        raise riddle_refusal.as_refused(note, refused) from refused
    return {"ok": True, **_tell(note, subject, shown)}


def _still_refused(note: Path) -> None:
    """Refuses unless the thoughts file is still one the page cannot read: foreign or newer.

    A file that can be read now is no file to start fresh from: the page's refusal was of an older
    one, and moving this aside would put a thought the owner has since filed out of the page.
    """
    try:
        stored, _ = store.read(note)
    except checks.Refused as refusal:
        if refusal.kind == checks.FOREIGN:
            return
        raise
    try:
        thoughts.kept(stored)
    except checks.Refused:
        # Every kind the page showed as unreadable may be moved aside (acts._kept), newer included:
        # only a file that can be read now is refused below.
        return
    raise checks.Refused(f"{store.path(note).name} can be read now: there is nothing to start fresh from", checks.STALE)


def start_fresh(row: str, body: dict[str, Any]) -> dict[str, Any]:
    """`POST /p/<signed>/start-fresh`: the owner's recovery from a thoughts file the page cannot read.

    Under the note's locks the file is checked to be still refused, moved aside as a backup, never
    deleted, and an empty one is written in its place. Answers the thoughts as the page is sent
    them, and the backup's name. A body with any key is a ValueError; a file that can be read now,
    or a refusal of it, is the one refusal.
    """
    if body:
        raise checks.Refused("a start-fresh takes no arguments")
    note, subject = riddle_subject.note(row), deliver.thread_key(row)
    try:
        # The same lock a write takes, across processes, over the check, the move and the write.
        with store.locked(note):
            _still_refused(note)
            backup = store.set_aside(note)
            store.write(note, lambda _held: thoughts.empty())
        shown = acts.show(note)
        sent = _tell(note, subject, shown)
    except (checks.Refused, OSError) as refused:
        raise riddle_refusal.as_refused(note, refused) from refused
    return {"ok": True, "backup": backup.name if backup else None, **sent}


def doc_event(path: Path, raw: bytes) -> dict[str, Any]:
    """What a page is sent when its doc's file changed to the bytes `raw`: the doc's render (`html`)
    and its `layout`. For a riddle note also its `thoughts` and their revision, `thoughtsRev`,
    shown against the note as it is after that change, so the text and where each thought stands
    in it arrive together. The revision is not under `rev`, which a doc's event keeps for the
    note's own.

    Thoughts that cannot be read do not hold the text back: `thoughts` is None, `said` holds the
    sentence of the refusal, which an OSError of a thoughts file that cannot be opened is too, and
    `kind` its kind, so the page offers its recovery for a foreign or newer file (`riddle_refusal`).
    Raises what the render raises."""
    event: dict[str, Any] = {"html": render.render_bytes(raw), "layout": riddle_sent.layout(raw)}
    if event["layout"] == "riddle":
        try:
            shown = acts.show(path, raw=raw, html=event["html"])
        except (checks.Refused, OSError) as unread:
            refused = riddle_refusal.refusal(path, unread)
            event.update(thoughts=None, said=refused["said"], kind=refused["kind"])
        else:
            event.update(thoughts=riddle_sent.sent(shown)["thoughts"], thoughtsRev=shown["rev"])
    return event


def tell_doc_event(path: Path, send: Callable[[dict[str, Any]], None], raw: bytes | None = None) -> bool:
    """Build a riddle note's `doc` event outside the write lock and call `send(event)` under it,
    only while the thoughts file is still at the revision seen before the build. Returns False without
    calling `send` if the file's layout is not (or is no longer) `riddle`."""
    held = path.read_bytes() if raw is None else raw
    while riddle_sent.layout(held) == "riddle":
        before = _revision(path)
        event = doc_event(path, held)
        with store.transaction(path):
            if _revision(path) == before:
                send(event)
                return True
        held = path.read_bytes()
    return False


def tell_doc(signed: str, path: Path) -> None:
    """Sends the page `signed` names the `doc` event of its file, `path`. Raises what the file's
    read raises.

    A riddle note's event is built outside the lock of the writes and sent under it, only while the
    thoughts file is at the revision it had before the event was built. A write that lands between
    the two has sent its `thoughts` event first, and this event would then bring the page older
    thoughts, so it is built again from the note as it is then. A plain doc's event brings no
    thoughts and takes no lock, so no note's write waits while another doc is rendered."""
    raw = path.read_bytes()
    if riddle_sent.layout(raw) != "riddle":
        deliver.publish(signed, "doc", doc_event(path, raw))
        return
    if not tell_doc_event(path, lambda event: deliver.publish(signed, "doc", event), raw=raw):
        deliver.publish(signed, "doc", doc_event(path, path.read_bytes()))
