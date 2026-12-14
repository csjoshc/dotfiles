"""Read-only Riddle page endpoints: thoughts, drawings, and Markdown export."""

from __future__ import annotations

import hashlib
import json
import re
import urllib.parse
from pathlib import Path
from typing import Any

from avlib import doc_css
from avlib.riddle import acts, checks, setup, store
from avlib.routes import common, riddle_refusal, riddle_sent, riddle_subject

Answer = tuple[int, dict[str, str], bytes]
_NUMBER = "([0-9]{1,16})"
_FRAME = re.compile(rf"/drawing/{_NUMBER}/{_NUMBER}/{_NUMBER}\.({'|'.join(common.THEMES)})\.svg")
# A frame is served as an image that loads and runs nothing, whatever the drawing holds.
_LOADS_NOTHING = "default-src 'none'; style-src 'unsafe-inline'; sandbox"


def thoughts(row: str) -> dict[str, Any]:
    """`GET /p/<signed>/thoughts`: the thoughts of the page's note as a page is sent them, with the
    note's `layout`, its `noteRev` (the revision a setup save is guarded by) and its `setup`: the
    values, whether the block is one av edits, why not, and the defaults of the keys it leaves out.
    A plain note has no setup, None, and is shown the thoughts it has."""
    note = riddle_subject.note(row)
    try:
        raw = acts.read_note(note)
        shown = acts.show(note, raw=raw)
    except (checks.Refused, OSError) as refused:
        raise riddle_refusal.as_refused(note, refused) from refused
    return {
        "ok": True,
        "layout": riddle_sent.layout(raw),
        "noteRev": hashlib.sha256(raw).hexdigest(),
        **riddle_sent.sent(shown),
        "setup": setup.shown(raw),
    }

def _in_words(note: Path, refused: checks.Refused | OSError) -> Answer:
    """A refusal as a GET that answers no JSON is answered it: 409, with the sentence (`riddle_refusal`)
    as text."""
    return 409, {"Content-Type": "text/plain; charset=utf-8"}, riddle_refusal.refusal(note, refused)["said"].encode()

def _image(note: Path, named: re.Match[str]) -> Answer | None:
    """`GET /p/<signed>/drawing/<thought>/<message>/<step>.<theme>.svg`: the frame of that step of
    the drawing which that message of the note's thoughts carries, in the theme's inks, as an image
    that can load nothing. None when the address names no frame: no such thought, message, drawing
    or step, whatever `acts.frames` refused it for. A thoughts file the system would not read is
    said in words (`_in_words`).

    The frame is served as it was made from a checked drawing. It is not checked itself: the frame
    of a drawing near the size cap can be larger than the cap."""
    thought, message, step = (int(part) for part in named.group(1, 2, 3))
    inks = doc_css.inks(named[4])
    try:
        frames = acts.frames(note, thought, message, inks)
    except checks.Refused:
        return None
    except OSError as error:
        return _in_words(note, error)
    frame = riddle_sent.steps(frames).get(step)
    if frame is None:
        return None
    return 200, {"Content-Type": "image/svg+xml", "Content-Security-Policy": _LOADS_NOTHING}, frame.svg.encode()

def _export(note: Path, query: str) -> Answer:
    """`GET /p/<signed>/export?thoughts=0|1`: the note as Markdown, with its thoughts under it for 1
    (`acts.exported`), as a download under the note's own file name. A refusal is answered 409 with
    its sentence as text (`_in_words`), and is no download. Any other query is a ValueError."""
    asked = urllib.parse.parse_qs(query).get("thoughts")
    if asked not in (["0"], ["1"]):
        raise checks.Refused("an export takes thoughts=0 or thoughts=1")
    try:
        text = acts.exported(note, asked == ["1"])
    except (checks.Refused, OSError) as refused:
        return _in_words(note, refused)
    # A header holds Latin-1 and a file's name any character, so the name goes as `filename*`
    # (RFC 6266): UTF-8, with each byte that is no letter, digit or one of `-._~` written out.
    name = urllib.parse.quote(note.name, safe="")
    download = f"attachment; filename*=UTF-8''{name}"
    return 200, {"Content-Type": "text/markdown; charset=utf-8", "Content-Disposition": download}, text.encode()

def _thoughts_file(note: Path) -> Answer:
    """`GET /p/<signed>/thoughts-file`: the thoughts file's bytes as they are, as a download.

    It is offered when the file cannot be read as one av wrote, so it is served whatever it holds,
    and its name is the note's own file name. A file that is not there, or not readable, is a refusal in words.
    """
    file = store.path(note)
    try:
        raw = file.read_bytes()
    except FileNotFoundError:
        return _in_words(note, checks.Refused(f"{file.name} is not there", checks.MISSING))
    except OSError as refused:
        return _in_words(note, refused)
    name = urllib.parse.quote(file.name, safe="")
    download = f"attachment; filename*=UTF-8''{name}"
    return 200, {"Content-Type": "application/json", "Content-Disposition": download}, raw


def get(row: str, rest: str, query: str) -> Answer | None:
    """What a GET of a note's page is answered for `rest`, the path after the page's own, and the
    query after that: its thoughts as JSON (`thoughts`), the note's export (`_export`) or one step
    of a drawing (`_image`). None for any other path, which is not found. A page that is no note's
    has none of the three: ValueError."""
    if rest == "/thoughts":
        return 200, {"Content-Type": "application/json"}, json.dumps(thoughts(row)).encode()
    if rest == "/thoughts-file":
        return _thoughts_file(riddle_subject.note(row))
    if rest == "/export":
        return _export(riddle_subject.note(row), query)
    named = _FRAME.fullmatch(rest)
    return _image(riddle_subject.note(row), named) if named else None
