"""A whole conversation on a riddle note in one process, with a scripted agent in the model's place.

`World` is a riddle note in the test's folder, a page opened for it, the session its thread is bound to
and the queue of what that page is sent. `Owner` posts what the page posts, through the functions its
routes call (routes/riddle.py: turn, press, thoughts) with the page's row. The agent is sim_support2's
`ScriptedAgent`, which reads what the session was posted and answers through `riddle.thought`. No server,
browser or model is started. A render of a note starts cmark-gfm, so `renders` keeps one render a version
of a note.

A test file takes the fixtures by naming this module, `pytest_plugins = ("sim_support",)`, and imports
what else it needs from sim_support2: pytest loads this one itself, before any test file.
"""

import json
import queue
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from avlib import claude, core, deliver, registry, render, threads
from avlib.riddle import checks
from avlib.routes import (  # link-ok: a page reaches av through these functions, so the sim's owner does
    riddle,
    riddle_read,
)
from sim_support2 import NOTE, PASSAGES, Passage, ScriptedAgent


def _as_json(value: Any) -> Any:
    """What a page gets of an answer: it travels as JSON."""
    return json.loads(json.dumps(value))


def _answered(post: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """What the post's route answers: its return, or a refusal it raised as the answer's own object —
    the {ok, kind, said} a page makes of the one refusal shape."""
    try:
        return _as_json(post())
    except checks.Refused as refused:
        return {"ok": False, "kind": refused.kind, "said": str(refused)}


class Owner:
    """The note's owner at its page. A call gets an id made here, as a page makes one for a draft, and a
    turn is posted to the function its route calls, with the page's row. `retry` posts the last turn again
    under the same ids, as a page does when its post failed."""

    def __init__(self, row: str) -> None:
        self.row = row
        self.turns: list[dict[str, Any]] = []
        self._made = 0

    def call(self, kind: str, text: str, on: Passage | int | None = None) -> dict[str, Any]:
        """One call as a page drafts it: on a passage, on a thought by its number, or on the whole note."""
        self._made += 1
        call: dict[str, Any] = {"id": f"{self._made:024x}", "call": kind, "text": text}
        if isinstance(on, Passage):
            call |= {"quote": on.quote, "lines": on.lines, "prefix": on.prefix, "suffix": on.suffix}
        elif on is not None:
            call["thought"] = on
        return call

    def turn(self, *calls: dict[str, Any]) -> dict[str, Any]:
        self.turns.append({"calls": list(calls)})
        return self.retry()

    def retry(self) -> dict[str, Any]:
        return _answered(lambda: riddle.turn(self.row, _as_json(self.turns[-1])))

    def press(self, thought: Any, act: Any) -> dict[str, Any]:
        return _answered(lambda: riddle.press(self.row, _as_json({"id": thought, "act": act})))

    def reads(self) -> dict[str, Any]:
        """What the page reads of its note: `GET thoughts`."""
        return _answered(lambda: riddle_read.thoughts(self.row))

    def gets(self, rest: str) -> tuple[int, dict[str, str], bytes]:
        """What a GET of `rest` under the page's address answers: its status, headers and body."""
        answer = riddle_read.get(self.row, rest, "")
        return answer or (404, {}, b"")

    def now(self) -> dict[str, Any]:
        """The thoughts and their revision as the page would read them now: what a `thoughts` event holds."""
        read = self.reads()
        return {"thoughts": read["thoughts"], "rev": read["rev"]}


class World:
    """A note, a page opened for it, its owner and its agent. `deliveries` is what the agent's session was
    posted, in order, and `text` the note as the test last wrote it."""

    def __init__(self, note: Path, text: str, inboxes: dict[str, list[str]], bound: bool) -> None:
        note.write_bytes(text.encode())
        self.note, self.text, self._inboxes = note, text, inboxes
        self.subject = deliver.canonical(str(note))
        self.session = f"session of {note.name}"
        self.deliveries: list[str] = []
        self.agent = ScriptedAgent(note, self.deliveries, [passage.quote for passage in PASSAGES])
        if bound:
            inboxes[self.session] = self.deliveries
        self.signed = self._shown(self.session if bound else None)
        self.row = registry.load_pages()[str(core.verify(self.signed))]
        self.told: queue.Queue[tuple[str, dict[str, Any]]] = deliver.subscribe(self.signed)
        self.owner = Owner(self.row)

    def _shown(self, session: str | None) -> str:
        """Opens a page for the note as /api/show does, from that Claude session or from none: its signed id."""
        identity = registry.SessionIdentity(session, "claude") if session else None
        return deliver.show(self.subject, identity)["id"]

    def binds(self, session: str = "") -> ScriptedAgent:
        """A Claude session opens the note, as `av doc` run from an agent's session does, and the thread is
        bound to it. With no name it is the world's own session, whose agent is `agent`. A named one is
        another session with an inbox of its own: its agent, who has read nothing, is the answer."""
        inbox = self._inboxes.setdefault(session or self.session, [] if session else self.deliveries)
        self._shown(session or self.session)
        return ScriptedAgent(self.note, inbox, self.agent.passages) if session else self.agent

    def present(self) -> bool:
        """The world's session can be posted to."""
        return self.session in self._inboxes

    def leaves(self) -> None:
        """The world's session ends without a word: its inbox is gone, and av can post it nothing."""
        del self._inboxes[self.session]

    def returns(self) -> None:
        """The world's session is there again, and says so as a session's start hook does: av hands it
        what it held for the notes bound to it."""
        self._inboxes[self.session] = self.deliveries
        deliver.handle_hook("SessionStart", registry.SessionIdentity(self.session, "claude"))

    def sent(self) -> list[tuple[str, dict[str, Any]]]:
        """What the page was sent since the last call, in the order it was sent: each event's name and data."""
        events = []
        while not self.told.empty():
            events.append(self.told.get_nowait())
        return events

    def kept(self) -> bytes:
        """The thoughts file as it is on disk, b"" with none."""
        file = self.note.with_name(f"{self.note.name}.riddle.json")
        return file.read_bytes() if file.exists() else b""

    def stored(self) -> list[dict[str, Any]]:
        """The thoughts the file holds."""
        return json.loads(self.kept() or b'{"thoughts": []}')["thoughts"]

    def statuses(self) -> dict[str, str]:
        """Each request of the note's thread with its status, in the order they were filed."""
        return {one.id: one.status for one in threads.Thread(self.subject).requests.values()}

    def journal(self) -> bytes:
        """The thread's journal as it is on disk: equal to an earlier one while nothing was filed or closed."""
        return threads.journal_path(self.subject).read_bytes()

    def heard(self) -> list[dict[str, Any]]:
        """The thoughts the page was sent since the last call: what each `thoughts` event held."""
        return [data for name, data in self.sent() if name == "thoughts"]

    def snap(self) -> tuple[bytes, bytes]:
        """The thoughts file and the thread's journal as they are on disk, for `unchanged`."""
        return self.kept(), self.journal()

    def unchanged(self, before: tuple[bytes, bytes]) -> bool:
        """Nothing was written, filed or closed since that `snap`, and the page was told nothing."""
        return self.snap() == before and self.sent() == []

    def edits(self, text: str) -> None:
        """The owner saves the note with that text, and the server's watch sees it: the page is told."""
        self.text = text
        self.note.write_bytes(text.encode())
        riddle.tell_doc(self.signed, self.note)


_RENDERED: dict[bytes, str] = {}


@pytest.fixture()
def renders(monkeypatch: pytest.MonkeyPatch) -> None:
    """One render a version of a note, for the whole run: a render starts a process, and the bytes alone
    say what it answers."""
    real = render.render_bytes

    def once(raw: bytes) -> str:
        if raw not in _RENDERED:
            _RENDERED[raw] = real(raw)
        return _RENDERED[raw]

    monkeypatch.setattr(render, "render_bytes", once)


@pytest.fixture()
def worlds(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, renders: None) -> Iterator[Callable[..., World]]:
    """worlds(name, text, bound) -> a World of its own note in the test's folder. A bound one has a Claude
    session, which is a recorder: a session is reachable once it has an inbox, and a post lands there."""
    inboxes: dict[str, list[str]] = {}
    made: list[World] = []
    monkeypatch.setattr(claude, "socket_for", lambda session: session if session in inboxes else None)
    monkeypatch.setattr(claude, "post", lambda inbox, text: inboxes[inbox].append(text))

    def make(name: str = "launch.md", text: str = NOTE, bound: bool = True) -> World:
        made.append(World(tmp_path / name, text, inboxes, bound))
        return made[-1]

    yield make
    for one in made:
        deliver.unsubscribe(one.signed, one.told)


@pytest.fixture()
def world(worlds: Callable[..., World]) -> World:
    """A riddle note with a page open and a session bound."""
    return worlds()
