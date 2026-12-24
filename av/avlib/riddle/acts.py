"""What a route or the command asks for: each act on a note's thoughts, done in one place.

An act reads the note, renders it, changes the thoughts through `thoughts` and writes them through
`store`. This is the one module that puts the others together, and it never writes the note. The
note's words are av's own render of it without the front matter, read again for every act, so a
quote is looked for in what the page shows now.

Only a riddle note takes thoughts: a write on a note whose front matter has no `riddle:` key is
refused, while `show` and `exported` answer for any note. Every write answers what `show` answers
after it. A message it stores carries when it was written: the `at` the act was handed, or with
None or "" the time now. `frames` alone reads no note: the images of a drawing are made from the
stored thoughts.

A refusal (`checks.Refused`) leaves with the kind it was raised with, and nothing is written. Its
sentence names the file it is about first: the thoughts file when that is one av did not write
(`FOREIGN`) or one a newer av wrote (`NEWER`), and the note for every other. The kind says which,
so no sentence is read here to tell two refusals apart. An error that is no refusal leaves as itself.
"""

from __future__ import annotations

import errno
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from avlib import kinds, render
from avlib.riddle import anchor, checks, drawing, export, setup, store, thoughts

# The stamp of a reply that names none. Frozen, so every such reply may share this one default.
_EMPTY_STAMP = thoughts.Stamp()


@contextmanager
def _reading(note: Path) -> Iterator[None]:
    """Around a read of the note. With no file at its path the note is not there, whatever the system
    says is in the way, and one that is not UTF-8 text is refused by its name too."""
    try:
        yield
    except OSError as err:
        if err.errno not in (errno.ENOENT, errno.ENOTDIR, errno.EISDIR, errno.ELOOP, errno.ENAMETOOLONG):
            raise
        raise checks.Refused(f"{note.name} is not there", checks.MISSING) from err
    except UnicodeDecodeError as err:
        raise checks.Refused(f"{note.name} is not UTF-8 text") from err


def read_note(note: Path) -> bytes:
    """Read the note once, with the same missing-file refusal for the command and the page."""
    with _reading(note):
        return note.read_bytes()


def _words(note: Path, to_write: bool = True, *, raw: bytes | None = None, html: str | None = None) -> anchor.Blocks:
    """The note's words as the page shows them: av's own render, without the front matter.

    Only a riddle note takes thoughts: for a write (`to_write`), any other is refused before it is
    rendered. The answer holds the note's letters, so every quote of the act is looked for in it as it is.
    """
    with _reading(note):
        raw = note.read_bytes() if raw is None else raw
        raw.decode()  # a renderer may hand such bytes on or replace them: the note is refused either way
        if to_write and not setup.is_riddle(raw):
            raise checks.Refused(f"{note.name} is not a riddle note: its front matter has no riddle: key")
        if html is None:
            html = render.render_bytes(raw)
    return anchor.shown(html, setup.body_line(raw))


def _found(blocks: anchor.Blocks, given: Any) -> anchor.Found | None:
    """Where the quote of an answer or a call stands in the note, or None when it is not there.

    None too, with nothing looked for, when what was sent has no quote that is text, or one longer
    than a quote may be: `thoughts` refuses each by name. The cap bounds the search: its time grows
    with the square of a run of `[` in the quote (`anchor._UNSHOWN`), and a body av takes can hold
    a million of them. A call's or an answer's `prefix` is the text that stood before its quote:
    where the words stand more than once, it tells which place was called on (`anchor.find`). It is
    capped before the search as the quote is: the search compares it at each place the quote stands,
    so its time grows with the prefix's length. One of white space alone is none to `thoughts` at
    any length, and is searched as one.
    """
    quote = given.get("quote") if isinstance(given, dict) else None
    if not isinstance(quote, str) or len(quote) > thoughts.LONGEST_QUOTE:
        return None
    lines, prefix = (value if isinstance(value, str) else "" for value in (given.get("lines"), given.get("prefix")))
    prefix = prefix if prefix.strip() else ""
    if len(prefix) > thoughts.LONGEST_PREFIX:
        return None
    return anchor.find(blocks, quote, lines, prefix)


def _too_long(found: anchor.Found | None) -> bool:
    """The words found are more than a stored quote holds. A quote is matched by its letters, so two
    of them can match thousands of the note's characters: a run of marks between two words."""
    return found is not None and len(found.words) > thoughts.LONGEST_QUOTE


def _when(at: str | None) -> str:
    """When a message is written: `at` as the act was handed it, or with None or "" the time now,
    in UTC to the second. "" is a time not given, as an empty `agent` is none named. `thoughts`
    reads no clock and checks the form of whatever it is handed. To it "" is a time not given too,
    and it would write a message with none, so "" is never handed on."""
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if at is None or at == "" else at


def _kept(note: Path, stored: Any) -> dict[str, Any]:
    """`thoughts.kept` of what `store` read, with a refusal that names the thoughts file.

    A file a newer av wrote is refused in the sentence `thoughts` has for it: nothing is wrong with
    that file. Any other one `kept` refuses is a file av did not write, as the store says of one
    that is no JSON.
    """
    try:
        return thoughts.kept(stored)
    except checks.Refused as refusal:
        file = store.path(note).name
        if refusal.kind == checks.NEWER:
            raise checks.Refused(f"{file}: {refusal}", checks.NEWER) from refusal
        raise checks.Refused(f"{file} is not a file av wrote ({refusal}): move it aside", checks.FOREIGN) from refusal


def _write(
    note: Path, blocks: anchor.Blocks, act: Callable[[dict[str, Any]], dict[str, Any]], rev: str | None = None
) -> dict[str, Any]:
    """One act, written whole or not at all. Answers what `show` answers after it, against `blocks`.

    What is stored is checked, changed and written inside one `store.write`, so under the note's
    lock: the act changes the thoughts as they are when it is written.
    """
    try:
        stored, at = store.write(note, lambda held: act(_kept(note, held)), rev)
    except checks.Refused as refusal:
        # A refusal of the thoughts file names that file already, the store's own and `_kept`'s.
        # Every other is of the act: what it was sent, or a revision that is not the file's.
        if refusal.kind in (checks.FOREIGN, checks.NEWER):
            raise
        raise checks.Refused(f"{note.name}: {refusal}", refusal.kind) from refusal
    return {"thoughts": thoughts.shown(stored, blocks), "rev": at}


def show(note: Path, *, raw: bytes | None = None, html: str | None = None) -> dict[str, Any]:
    """Every thought as the page shows it against the note's words now, and the thoughts file's revision."""
    blocks = _words(note, to_write=False, raw=raw, html=html)
    stored, rev = store.read(note)
    return {"thoughts": thoughts.shown(_kept(note, stored), blocks), "rev": rev}


def say(note: Path, answer: Any, request: str = "", *, at: str | None = None, agent: str = "") -> dict[str, Any]:
    """riddle says a thought: under the answer's quote as the note has it, on the whole note with no
    quote, or in the thought of the request it answers.

    `at` is when the answer was written, None or "" for now, and `agent` the harness that wrote it, "" for
    none named. The quote is looked for before the write takes the note's lock, so a slow one holds
    no other writer. One longer than a quote may be is not looked for, whatever the note holds:
    `thoughts` refuses the answer that has it. Past the bound of open thoughts under quotes, the oldest
    unanswered are resolved, and the answer names their ids as `resolved`.
    """
    blocks = _words(note)
    found = _found(blocks, answer)
    resolved: list[int] = []

    def said(data: dict[str, Any]) -> dict[str, Any]:
        # With a request the answer joins that thought and its own quote is not used, however much it matches.
        if request == "" and _too_long(found):
            most = thoughts.LONGEST_QUOTE
            raise checks.Refused(f"the quote matches more than {most} characters of the note: quote fewer words")
        return thoughts.say(
            data, answer, found, request, stamp=thoughts.Stamp(at=_when(at), agent=agent), resolved=resolved
        )[0]

    shown = _write(note, blocks, said)
    # Past the bound of open thoughts, the oldest unanswered are resolved: the page is told which.
    return {**shown, "resolved": resolved} if resolved else shown


def _named(note: Path, results: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each result as the API words it: a refusal names the note first, as every act's does."""
    return [{**one, "said": f"{note.name}: {one['said']}"} if not one["ok"] else one for one in results]


def _answers(answers: Any) -> list[Any]:
    """A batch of answers, checked as one: a list of at least one, and at most as many as a turn takes."""
    if not isinstance(answers, list) or not answers:
        raise checks.Refused("a batch must list one answer or more")
    if not all(isinstance(one, dict) for one in answers):
        raise checks.Refused("every answer of a batch must be an object")
    # A batch is bounded by the most requests a turn may carry: one write of its answers costs as much.
    if len(answers) > kinds.TURN_CAP:
        raise checks.Refused(f"a batch lists at most {kinds.TURN_CAP} answers")
    return answers


def preview(
    data: Any, answers: list[Any], founds: list[anchor.Found | None], stamp: thoughts.Stamp = _EMPTY_STAMP, request: str = ""
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """What `say` would make of each answer of a batch, checked as it checks them, and nothing kept.

    Answers the data the accepted answers would make, and one result for each answer in order:
    {"ok": True, "thought": id} or {"ok": False, "kind", "said"}. A refused answer changes nothing
    of its own, and the answers after it are still checked. The `data` handed in is left as it was:
    each answer works on what the one before it accepted, and a refusal keeps the one before it.
    `request`, when given, is the first answer's, as a `say` names one beside its answer; a batch
    answer's own `request` is that answer's, stripped before `say` sees it, since `say` takes its
    request beside the answer and refuses it in one.
    """
    data, owed = thoughts.kept(data), []
    for index, (answer, found) in enumerate(zip(answers, founds, strict=True)):
        asked = request if index == 0 and request else (answer.get("request", "") if isinstance(answer, dict) else "")
        mine = {key: value for key, value in answer.items() if key != "request"} if isinstance(answer, dict) else answer
        try:
            data, number = thoughts.say(data, mine, found, asked, stamp=stamp)
        except checks.Refused as refusal:
            owed.append({"ok": False, "kind": refusal.kind, "said": str(refusal)})
            continue
        owed.append({"ok": True, "thought": number})
    return data, owed


def say_many(
    note: Path, answers: Any, *, at: str | None = None, agent: str = ""
) -> dict[str, Any]:
    """riddle says each answer of a batch, in one write, and answers what became of each line.

    A line that is refused changes nothing of its own, and the lines after it are still filed: the
    answer has `results`, one for each line in order, {"ok": True, "thought": id} or the refusal
    {"ok": False, "kind", "said"} as the API words it. What was written is what `show` answers.
    """
    batch = _answers(answers)
    blocks = _words(note)
    found = [_found(blocks, answer) for answer in batch]
    stamp = thoughts.Stamp(at=_when(at), agent=agent)
    results: list[dict[str, Any]] = []

    def said(data: dict[str, Any]) -> dict[str, Any]:
        data, owed = preview(data, batch, found, stamp)
        results.extend(_named(note, owed))
        return data

    written = _write(note, blocks, said)
    return {**written, "results": results}


def check_many(note: Path, answers: Any, request: str = "") -> dict[str, Any]:
    """Each answer of a batch checked as `say_many` checks it, and nothing written.

    Answers the thoughts the batch would leave, the file's revision, and `results` as `say_many`
    answers them. The file is read and checked too: a refusal of it is the call's, not a line's.
    `request` is the first answer's, as a `say` names one beside its answer.
    """
    batch = _answers(answers)
    blocks = _words(note)
    stored, rev = store.read(note)
    data = _kept(note, stored)
    found = [_found(blocks, answer) for answer in batch]
    data, owed = preview(data, batch, found, thoughts.Stamp(), request)
    return {"thoughts": thoughts.shown(data, blocks), "rev": rev, "results": _named(note, owed)}


def reply(
    note: Path, thought_id: int, answer: Any, request: str = "", stamp: thoughts.Stamp = _EMPTY_STAMP
) -> dict[str, Any]:
    """riddle adds to a thought, which is open again. Its `stamp` is stored as `say` stores one, with
    an `at` of None or "" read as the time now."""
    return _write(
        note,
        _words(note),
        lambda data: thoughts.reply(
            data, thought_id, answer, request, stamp=thoughts.Stamp(at=_when(stamp.at), agent=stamp.agent)
        ),
    )


def none(note: Path, request: str) -> dict[str, Any]:
    """riddle has nothing to add to a request."""
    return _write(note, _words(note), lambda data: thoughts.none(data, request))


def file_turn(note: Path, calls: list[Any], *, at: str | None = None) -> dict[str, Any]:
    """Write the turn immediately when there is no journal to update alongside it."""
    return prepare_turn(note, calls, at=at)()


def prepare_turn(note: Path, calls: list[Any], *, at: str | None = None) -> Callable[[], dict[str, Any]]:
    """Render and locate quotes now so the returned write can run inside the journal transaction.

    A turn of mine, sent at `at`, None or "" for now. A quote that is in the note is filed as the note
    has it, with its lines there: where its words stand more than once, as they are at the place the
    call's prefix stands before. One that is not is filed with the quote and lines the call came
    with, and so is one whose words in the note are more than a stored quote holds: the turn is not
    lost over it.

    The calls are handed to `thoughts` as they came, so each is checked whatever was found for it.
    A turn that is no list, or that lists more calls than a turn may, is refused whole by
    `thoughts`: no quote of it is looked for, so a turn costs at most `kinds.TURN_CAP` searches.
    """
    blocks = _words(note)

    def place(call: Any) -> anchor.Found | None:
        found = _found(blocks, call)
        return None if _too_long(found) else found

    searched = isinstance(calls, list) and len(calls) <= kinds.TURN_CAP
    found = [place(call) for call in calls] if searched else None

    def write() -> dict[str, Any]:
        return _write(note, blocks, lambda data: thoughts.filed(data, calls, found, at=_when(at)))

    return write


def press(note: Path, thought_id: int, act: str, rev: str | None = None) -> dict[str, Any]:
    """The owner's press on a thought. `rev` is the thoughts revision the page saw: with it, the
    press is refused when the file is at another."""
    return _write(note, _words(note), lambda data: thoughts.press(data, thought_id, act), rev)


def reconciled(data: dict[str, Any], unfinished: Iterable[str]) -> dict[str, Any]:
    """`data`, as `thoughts.kept` answered it, with what the note's thread still has under way made
    to wait, and nothing else.

    `unfinished` is the request ids the thread still holds (`threads.Thread.unfinished`): a message
    waits only while its request is unfinished, it is not declined (`none`) and no riddle message
    answers it, so a wait lost between the two writes is put back. A message that waits on none was
    left by a thread that ended (done, interrupted or error), or by a request never filed: its
    `waiting` is dropped, so its thought is not stranded, and a later answer to it is accepted
    instead of refused as already answered (`thoughts._answered`). A declined message never waits,
    so it stays distinct from a waiting one, and a message riddle answered keeps its answer.
    """
    live = set(unfinished)
    for thought in data["thoughts"]:
        for message in thought["messages"]:
            if message["by"] != "you" or "request" not in message:
                continue
            answered = any(
                held["by"] == "riddle" and held.get("request") == message["request"]
                for held in thought["messages"]
            )
            if message["request"] in live and "none" not in message and not answered:
                message["waiting"] = True
            elif message.get("waiting"):
                del message["waiting"]
    return data


def _settled(data: dict[str, Any]) -> set[str]:
    # After reconciliation, a live request without a wait was answered or declined before the journal closed.
    return {
        message["request"]
        for thought in data["thoughts"]
        for message in thought["messages"]
        if message["by"] == "you" and "request" in message and not message.get("waiting")
    }


def reconcile(note: Path, unfinished: Iterable[str]) -> tuple[bool, set[str]]:
    """Clear each wait the note's thread no longer has under way, or put back one it lost, and answer
    whether the file changed and which requests no longer wait.

    Nothing is shown, so the note's words are not read: only its thoughts and the thread's request ids
    matter. A note with no thoughts file is left as it is, and so is one whose file av cannot take:
    that refusal is the caller's to say.
    """
    if not store.path(note).exists():
        return False, set()
    before = store.revision(note)
    data, rev = store.write(note, lambda held: reconciled(_kept(note, held), unfinished))
    return rev != before, _settled(data)


def exported(note: Path, with_thoughts: bool) -> str:
    """The note as Markdown for the owner to take out of av, with its thoughts under it when asked for.

    The text is the note's bytes as they are, line ends too. The stored thoughts are read and
    checked either way. Anything but True or False is refused: a route's query hands text, and "0" is true.
    """
    if not isinstance(with_thoughts, bool):
        raise checks.Refused(f"{note.name}: an export is with its thoughts (true) or without (false)")
    with _reading(note):
        text = note.read_bytes().decode()
    return export.markdown(text, _kept(note, store.read(note)[0])["thoughts"], with_thoughts)


def frames(note: Path, thought_id: int, message: int, inks: Mapping[str, str]) -> list[drawing.Frame]:
    """The frames of the drawing that the message at index `message` (from 0) of that thought
    carries: one image a step, in the colours of `inks` (`drawing.frames`).

    The stored thoughts are read and checked as every act does. The note is not read, so nothing
    is rendered. A thought that is not there, an index with no message and a message with no
    drawing are each refused.
    """
    held = _kept(note, store.read(note)[0])
    sketch = thoughts.sketch_drawing(held, thought_id, message, note.name)
    return drawing.frames(sketch["svg"], inks)
