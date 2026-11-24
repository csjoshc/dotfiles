"""Shared identity, refusal, and page projection rules for Riddle routes."""

from __future__ import annotations

import os
import re
import traceback
import unicodedata
from collections.abc import Collection
from pathlib import Path
from typing import Any

from avlib import core, deliver, pages, registry, render, subjects, threads
from avlib.riddle import checks, drawing, setup, store
from avlib.routes import common

SYSTEM = "system"
Answer = tuple[int, dict[str, str], bytes]
_NUMBER = "([0-9]{1,16})"
_FRAME = re.compile(rf"/drawing/{_NUMBER}/{_NUMBER}/{_NUMBER}\.({'|'.join(common.THEMES)})\.svg")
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
