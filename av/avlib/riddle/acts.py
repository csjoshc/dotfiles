"""What a route or the command asks for: each act on a note's thoughts, done in one place.

An act reads the note, renders it, changes the thoughts through `thoughts` and writes them through
`store`. This is the one module that puts the others together, and it never writes the note. The
note's words are av's own render of it without the front matter, read again for every act, so a
quote is looked for in what the page shows now.

Every write answers what `show` answers after it. A refusal (`checks.Refused`) names the file it is
about and nothing is written: the note's name stands before the sentence of an act that was
refused, and a thoughts file av did not write is refused by its own name.
"""

from __future__ import annotations

import errno
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from avlib import render
from avlib.riddle import anchor, checks, export, setup, store, thoughts


@contextmanager
def _reading(note: Path) -> Iterator[None]:
    """Around a read of the note. With no file at its path the note is not there, whatever the system
    says is in the way, and one that is not UTF-8 text is refused by its name too."""
    try:
        yield
    except OSError as err:
        if err.errno in (errno.ENOENT, errno.ENOTDIR, errno.ENAMETOOLONG):
            raise checks.Refused(f"{note.name} is not there") from err
        if note.is_file():  # it is there: av may not read it, or the system is short of something
            raise
        raise checks.Refused(f"{note.name} is not there") from err
    except UnicodeDecodeError as err:
        raise checks.Refused(f"{note.name} is not UTF-8 text") from err


def _words(note: Path) -> list[anchor.Block]:
    """The note's words as the page shows them: av's own render, without the front matter."""
    with _reading(note):
        raw = note.read_bytes()
        raw.decode()  # a renderer may hand such bytes on or replace them: the note is refused either way
        html = render.render_bytes(raw)
    return anchor.shown(html, setup.body_line(raw))


def _found(blocks: list[anchor.Block], given: Any) -> anchor.Found | None:
    """Where the quote of an answer or a call stands in the note, or None when it is not there.

    None too when what was sent has no quote that is text: `thoughts` refuses that by name.
    """
    quote = given.get("quote") if isinstance(given, dict) else None
    if not isinstance(quote, str):
        return None
    lines = given.get("lines")
    return anchor.find(blocks, quote, lines if isinstance(lines, str) else "")


def _placed(blocks: list[anchor.Block], call: Any) -> Any:
    """The call with the quote and lines the note has for its words, or as it came."""
    found = _found(blocks, call)
    return call if found is None else {**call, "quote": found.words, "lines": found.lines}


def _kept(note: Path, stored: Any, there: bool) -> dict[str, Any]:
    """`thoughts.kept` of what `store` read, with a refusal that names the thoughts file.

    `there` says a file was read. One that holds null reads as None, which is how no file reads,
    and av did not write it.
    """
    try:
        if stored is None and there:
            checks.keys(stored, "a thoughts file", ())  # null is no object
        return thoughts.kept(stored)
    except checks.Refused as refusal:
        file = store.path(note).name
        raise checks.Refused(f"{file} is not a file av wrote ({refusal}): move it aside") from refusal


def _write(
    note: Path, blocks: list[anchor.Block], act: Callable[[dict[str, Any]], dict[str, Any]], rev: str | None = None
) -> dict[str, Any]:
    """One act, written whole or not at all. Answers what `show` answers after it, against `blocks`.

    What is stored is checked, changed and written inside one `store.write`, so under the note's
    lock: the act changes the thoughts as they are when it is written.
    """
    checked = False  # `change` ran: a refusal from there names its file already

    def change(stored: Any) -> dict[str, Any]:
        nonlocal checked
        checked = True
        data = _kept(note, stored, stored is not None or store.read(note)[1] != "")
        try:
            return act(data)
        except checks.Refused as refusal:
            raise checks.Refused(f"{note.name}: {refusal}") from refusal

    try:
        stored, at = store.write(note, change, rev)
    except checks.Refused as refusal:
        # Before `change` runs, the refusal is store's own: of a file that is not JSON, which
        # names that file first, or of a revision that is not the file's, which names nothing.
        if checked or str(refusal).startswith(store.path(note).name):
            raise
        raise checks.Refused(f"{note.name}: {refusal}") from refusal
    return {"thoughts": thoughts.shown(stored, blocks), "rev": at}


def show(note: Path) -> dict[str, Any]:
    """Every thought as the page shows it against the note's words now, and the thoughts file's revision."""
    blocks = _words(note)
    stored, rev = store.read(note)
    return {"thoughts": thoughts.shown(_kept(note, stored, rev != ""), blocks), "rev": rev}


def say(note: Path, answer: Any, request: str = "") -> dict[str, Any]:
    """riddle says a thought: under the answer's quote as the note has it, on the whole note with no
    quote, or in the thought of the request it answers.

    The quote is looked for before the write takes the note's lock, so a slow one holds no other writer.
    """
    blocks = _words(note)
    found = _found(blocks, answer)
    return _write(note, blocks, lambda data: thoughts.say(data, answer, found, request)[0])


def reply(note: Path, thought_id: int, answer: Any, request: str = "") -> dict[str, Any]:
    """riddle adds to a thought, which is open again."""
    return _write(note, _words(note), lambda data: thoughts.reply(data, thought_id, answer, request))


def none(note: Path, request: str) -> dict[str, Any]:
    """riddle has nothing to add to a request."""
    return _write(note, _words(note), lambda data: thoughts.none(data, request))


def file_turn(note: Path, calls: list[Any]) -> dict[str, Any]:
    """A turn of mine. A quote that is in the note is filed as the note has it, with its lines there;
    one that is not, with the quote and lines the call came with."""
    blocks = _words(note)
    placed = [_placed(blocks, call) for call in calls] if isinstance(calls, list) else calls

    def filed(data: dict[str, Any]) -> dict[str, Any]:
        # The turn is checked as it came first: the note's words and lines take the place of a
        # call's own, which would then be filed unread whatever they hold.
        thoughts.filed(data, calls)
        return thoughts.filed(data, placed)

    return _write(note, blocks, filed)


def press(note: Path, thought_id: int, act: str, rev: str | None = None) -> dict[str, Any]:
    """The owner's press on a thought. `rev` is the thoughts revision the page saw: with it, the
    press is refused when the file is at another."""
    return _write(note, _words(note), lambda data: thoughts.press(data, thought_id, act), rev)


def exported(note: Path, with_thoughts: bool) -> str:
    """The note as Markdown for the owner to take out of av, with its thoughts under it when asked for.

    The text is the note's bytes as they are, line ends too. The stored thoughts are read and
    checked either way. Anything but True or False is refused: a route's query hands text, and "0" is true.
    """
    if not isinstance(with_thoughts, bool):
        raise checks.Refused(f"{note.name}: an export is with its thoughts (true) or without (false)")
    with _reading(note):
        text = note.read_bytes().decode()
    stored, rev = store.read(note)
    return export.markdown(text, _kept(note, stored, rev != "")["thoughts"], with_thoughts)
