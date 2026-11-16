"""What a thread is about, as a typed value: a file, or a running app.

A subject is stored as one string in three places: the pages (page id to subject), the bindings
(subject to session) and a journal's file name, which is a hash of it. A file's string is its path, as it
was before an app could be a subject, so everything stored then reads as it did. An app's string is
its own, and code asks the type which of the two it holds instead of reading a path out of the string.

An app can be opened under three spellings of one host. A page keeps the origin as it was given, since
that is the address its frame host connects to. A thread and its binding are kept under the app with
its origin in one spelling (`one`), so every spelling reaches one thread."""

from __future__ import annotations

from dataclasses import dataclass
from urllib.parse import urlsplit

from avlib import proxy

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


def shown(app: App) -> str:
    """The URL an app is shown, delivered and answered by: its origin, with `localhost` for each of the
    three spellings of that host (proxy.loopback), so a thread has one name whichever of them opened
    it. Any other host is its own, and the origin stays as it is."""
    try:
        parts = urlsplit(app.origin)
        host, port = proxy.loopback(parts.hostname or ""), parts.port
    except ValueError:  # a stored origin that is no URL
        return app.origin
    if host is None:
        return app.origin
    return parts._replace(netloc=f"{host}:{port}" if port else host).geturl()


def one(subject: Subject) -> Subject:
    """The subject a thread is kept under: a file as it is, an app with its origin as `shown` spells
    it. A page's row holds the app as it was opened; this is what every spelling of it has in common."""
    return subject if isinstance(subject, File) else App(subject.project, shown(subject))


def _quote(path: str) -> str:
    return (
        f'"{path}"' if not path.replace("/", "").replace("_", "").replace("-", "").replace(".", "").isalnum() else path
    )


def names(spelling: str) -> tuple[str, str]:
    """What a message calls a thread's subject: (as it is shown, as the argument of `av message
    respond`). A file is its path, quoted as an argument where a shell would split it. An app is its
    URL, bare in both: an origin holds nothing a shell splits on."""
    subject = read(spelling)
    if isinstance(subject, App):
        return shown(subject), shown(subject)
    return subject.path, _quote(subject.path)
