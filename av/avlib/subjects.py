"""What a thread is about, as a typed value: a file, or a running app.

A subject is stored as one string in three places: the pages (page id to subject), the bindings
(subject to session) and a journal's file name, which is a hash of it. A file's string is its path, as it
was before an app could be a subject, so everything stored then reads as it did. An app's string is
its own, and code asks the type which of the two it holds instead of reading a path out of the string."""

from __future__ import annotations

from dataclasses import dataclass

# What an app's stored string starts with. A file's is its canonical path, which starts with a slash,
# so neither reads as the other.
_APP = "app:"


@dataclass(frozen=True)
class File:
    path: str  # canonical, as server.canonical spells it


@dataclass(frozen=True)
class App:
    project: str  # the directory of the project the app was opened from
    origin: str  # where the app answers, as proxy.upstream_origin spells it: http://localhost:5173


Subject = File | App


def spell(subject: Subject) -> str:
    """The one string a subject is stored as. An app's has its origin first: an origin holds no space
    and a directory can, so the first space is where the directory starts."""
    if isinstance(subject, File):
        return subject.path
    return f"{_APP}{subject.origin} {subject.project}"


def read(spelling: str) -> Subject:
    """The subject a stored string spells: the one reader of what `spell` writes."""
    if not spelling.startswith(_APP):
        return File(spelling)
    origin, _, project = spelling[len(_APP) :].partition(" ")
    return App(project, origin)
