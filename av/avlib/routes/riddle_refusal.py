"""An error under a riddle act as the refusal every riddle route answers: its kind and its sentence."""

from __future__ import annotations

import traceback
from pathlib import Path
from typing import Any

from avlib.riddle import checks, store


def refusal(note: Path, refused: checks.Refused | OSError) -> dict[str, Any]:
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
    return {"ok": False, "kind": checks.SYSTEM, "said": _said(note, refused)}


def as_refused(note: Path, refused: checks.Refused | OSError) -> checks.Refused:
    """The error as the one refusal a route raises: itself when it is one already, an OSError
    worded as `refusal` answers it, of the kind `system`."""
    if isinstance(refused, checks.Refused):
        return refused
    return checks.Refused(_said(note, refused), checks.SYSTEM)


def _said(note: Path, refused: OSError) -> str:
    why, kept = refused.strerror or "a system error", store.path(note)
    read = next((file for file in (note, kept) if refused.filename == str(file)), None)
    if read:
        return f"{read.name} cannot be read: {why}"
    if _in_the_write(refused):
        return f"{kept.name} cannot be written: {why}"
    return f"{note.name}: the system said: {why}" if refused.strerror else f"{note.name}: {why}"


def _in_the_write(refused: OSError) -> bool:
    """The error was raised under `store.write`. The change that is handed reads no file, so the
    error is of the write itself."""
    write = store.write.__code__
    return any(frame.f_code is write for frame, _ in traceback.walk_tb(refused.__traceback__))
