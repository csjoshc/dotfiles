"""Which of av's spellings of a note a riddle act is on, the pages open on it and the agent that
answers there, from one read of av's registry a request (`Known`)."""

from __future__ import annotations

import os
from collections.abc import Collection
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from avlib import core, deliver, registry, render, subjects, threads
from avlib.riddle import store


@dataclass(frozen=True)
class Known:
    """What av keeps of its notes, read once for one request: each page's thread by the page's
    signed id (`deliver.page_threads`), the registry (`registry.load`), and every subject they name."""

    pages: dict[str, str]
    held: dict[str, Any]
    subjects: frozenset[str]

    @classmethod
    def now(cls) -> Known:
        pages, held = deliver.page_threads(), registry.load()
        return cls(pages, held, frozenset(deliver.kept_subjects(pages, held)))


def note(row: str) -> Path:
    """The note a page was opened for: a file av shows as a doc. It is told by the page's row, never
    by anything the page says. Any other page (an HTML page, a board, an app) has no riddle routes:
    ValueError."""
    subject = subjects.read(row)
    if not isinstance(subject, subjects.File) or render.kind_of(Path(subject.path)) != "doc":
        raise core.Refused("only a note's page has thoughts")
    return Path(subject.path)


def spellings(path: str, known: Known) -> list[str]:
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
    folded = store.folded(spelled)
    others = [
        other
        for other in sorted(known.subjects - {spelled})
        if store.folded(other) == folded and _same_file(other, spelled)
    ]
    return [spelled, *others] if spelled in known.subjects or not others else others


def _same_file(one: str, other: str) -> bool:
    try:
        return os.path.samefile(one, other)
    except OSError:  # one of the two is not there: no file is the same as it
        return False


def pages(spelled: Collection[str], threads_of_pages: dict[str, str]) -> dict[str, str]:
    """Each page opened for a note under one of those spellings: its signed id, and that spelling."""
    return {signed: one for signed, one in threads_of_pages.items() if one in spelled}


def subject(path: str, request: Any, known: Known) -> str:
    """The note `path` names, under the one of its spellings (`spellings`) the owner's page uses:
    an act reads the thread and the binding there. With a request the act answers, that is the
    spelling whose thread holds it, since the owner's page filed it there. With none, or one no
    thread holds, it is a spelling a page listens under now. With no such page it is the first."""
    spelled = spellings(path, known)
    if len(spelled) == 1:
        return spelled[0]
    if isinstance(request, str) and request:
        for one in spelled:
            if request in threads.Thread(one).requests:
                return one
    heard = {one for signed, one in pages(spelled, known.pages).items() if deliver.SUBSCRIBERS.get(signed)}
    return next((one for one in spelled if one in heard), spelled[0])


def agent(subject: str, known: Known) -> str:
    """Who answers in a note's thread: the harness of the session it is bound to, "" with none."""
    bound = known.held["files"].get(subject)
    session = known.held["sessions"].get(bound) if bound else None
    return (session.get("harness") or "") if session else ""
