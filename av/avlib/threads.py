"""Per-subject request threads: an append-only jsonl journal shared by pages and agents. A subject is
a file or a running app (subjects.py).

A request is a chat message or a selection comment from a page. The agent replies with
phases (start/progress/reply/done/needs-reply/error) through `av message respond`.
Requests the bound agent never received stay undelivered ("held") until a session can
take them; a `delivered` journal record is what survives a server restart, so a request
is only ever lost by a crash between socket write and journal append — never resent.
"""

from __future__ import annotations

import contextlib
import json
import os
import secrets
import threading
import time
import weakref
from collections.abc import Iterator
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from avlib import core, kinds, subjects

PHASES = ("start", "progress", "reply", "done", "needs-reply", "error")
DONE = ("done", "error", "interrupted")
# What a request's status can be, and the kinds of entry a thread shows. The page's client and its styles
# name them too (client/shell.js, pages.py); tests/av/contract_test.py fails when one side moves alone.
STATUSES = ("held", "waiting", "working", "done", "needs-reply", "error", "interrupted")
ENTRIES = ("request", "phase")
# What the panel says of a request a pull harness has taken, or not yet: the hook takes it for the
# agent's next turn, and the agent reading it is the turn itself.
NEXT_TURN = "held to next turn"


def label(status: str, pull: bool) -> str:
    """The word the panel shows for a request of this status, bound to a harness that pulls or not.

    A pull harness's hook taking a request is not the agent reading it: a held or waiting one is
    held to the next turn, never sent, however the hook recorded it. Any other harness is sent once
    the post reaches it (`waiting`); before that it is held, and after the agent starts its own phase
    is the word."""
    if pull and status in ("held", "waiting"):
        return NEXT_TURN
    return "sent" if status == "waiting" else status


# The third line of a message for a riddle note: its requests are answered as thoughts, not on the page.
RIDDLE_NOTE = "This is a riddle note: answer with the riddle skill, through av thought."


@dataclass
class Request:
    id: str
    kind: str
    text: str
    args: dict[str, Any]
    at: str
    reply_to: str | None = None
    delivered: bool = False
    phases: list[dict[str, Any]] = field(default_factory=list)

    @property
    def status(self) -> str:
        """waiting until the agent starts, working while it does, then its end phase."""
        if not self.phases:
            return "waiting" if self.delivered else "held"
        phase = self.phases[-1]["phase"]
        return "working" if phase in ("start", "progress", "reply") else phase


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime()) + f".{int(time.time() * 1000) % 1000:03d}"


def journal_path(subject: str) -> Path:
    return core.state_dir() / "threads" / (sha256(subject.encode()).hexdigest() + ".jsonl")


class _PathLock:
    """Weakrefable wrapper around a Lock so idle journal paths do not accumulate in _PATH_LOCKS."""

    __slots__ = ("lock", "__weakref__")

    def __init__(self) -> None:
        self.lock = threading.Lock()


_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: weakref.WeakValueDictionary[Path, _PathLock] = weakref.WeakValueDictionary()


@contextlib.contextmanager
def _path_lock(path: Path) -> Iterator[None]:
    """Serialize intra-process appends to the same journal file (e.g. respond vs interrupt_working)."""
    with _LOCKS_GUARD:
        holder = _PATH_LOCKS.get(path)
        if holder is None:
            holder = _PathLock()
            _PATH_LOCKS[path] = holder
    with holder.lock:
        yield


class Thread:
    """One subject's thread. `subject` is the subject as it is stored (subjects.spell): a file's
    canonical path, or an app with its project and its origin in one spelling (subjects.one)."""

    def __init__(self, subject: str):
        self.subject = subject
        self.path = journal_path(subject)
        self.requests: dict[str, Request] = {}
        self.order: list[str] = []
        self.entries: list[dict[str, Any]] = []
        try:
            lines = self.path.read_text().splitlines()
        except FileNotFoundError:
            lines = []
        for line in lines:
            if not line.strip():
                continue
            try:
                ev = json.loads(line)
            except ValueError:
                continue  # a write cut short by a kill: one lost event, not a thread that never loads again
            if ev["type"] == "request" and ev["id"] in self.requests:
                # Two servers that wrote during a restart can each file one sent id. The first is the request:
                # it may be delivered or answered by now, and a second would list it again as new.
                continue
            self._apply(ev)

    def _apply_request(self, ev: dict[str, Any]) -> None:
        req = Request(ev["id"], ev["kind"], ev["text"], ev.get("args") or {}, ev["at"], ev.get("replyTo"))
        self.requests[req.id] = req
        self.order.append(req.id)
        self.entries.append(
            {"type": "request", **{k: getattr(req, k) for k in ("id", "kind", "text", "args", "at")}}
        )

    def _apply_delivered(self, ev: dict[str, Any]) -> None:
        for rid in ev["ids"]:
            if rid in self.requests:
                self.requests[rid].delivered = True

    def _apply_phase(self, ev: dict[str, Any]) -> None:
        for rid in ev["ids"]:
            if rid in self.requests:
                self.requests[rid].phases.append({"phase": ev["phase"], "text": ev.get("text"), "at": ev["at"]})
        self.entries.append(
            {"type": "phase", "ids": ev["ids"], "phase": ev["phase"], "text": ev.get("text"), "at": ev["at"]}
        )

    def _apply_interrupted(self, ev: dict[str, Any]) -> None:
        for rid in ev["ids"]:
            if rid in self.requests:
                self.requests[rid].phases.append({"phase": "interrupted", "text": None, "at": ev["at"]})

    def _apply(self, ev: dict[str, Any]) -> None:
        t = ev["type"]
        if t == "request":
            self._apply_request(ev)
        elif t == "delivered":
            self._apply_delivered(ev)
        elif t == "phase":
            self._apply_phase(ev)
        elif t == "interrupted":
            self._apply_interrupted(ev)

    def _append(self, ev: dict[str, Any]) -> None:
        with _path_lock(self.path):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with self.path.open("ab+") as f:
                # A write cut short left no newline: start a new line, or this event joins the torn one.
                f.seek(max(f.seek(0, os.SEEK_END) - 1, 0))
                torn = f.read(1) not in (b"", b"\n")
                f.write(b"\n" * torn + json.dumps(ev).encode() + b"\n")
            self._apply(ev)

    def add_request(
        self,
        kind: str,
        text: str,
        args: dict[str, Any] | None = None,
        reply_to: str | None = None,
        rid: str | None = None,
    ) -> Request:
        """File a request. `rid` is the id its sender made for it; with none, one is made here. A request
        whose id the thread has was sent before: nothing is written, and the one that is there is the answer."""
        if kind not in kinds.NAMES:
            raise core.Refused(f"kind must be one of {kinds.NAMES}")
        if rid in self.requests:
            return self.requests[rid]
        rid = rid or secrets.token_hex(12)
        self._append(
            {
                "type": "request",
                "id": rid,
                "kind": kind,
                "text": text,
                "args": args or {},
                "replyTo": reply_to,
                "at": _now(),
            }
        )
        return self.requests[rid]

    def mark_delivered(self, ids: list[str]) -> None:
        if ids:
            self._append({"type": "delivered", "ids": ids, "at": _now()})

    def phase(self, ids: list[str], phase: str, text: str | None = None) -> None:
        if phase not in PHASES:
            raise core.Refused(f"phase must be one of {PHASES}")
        self._append({"type": "phase", "ids": ids, "phase": phase, "text": text, "at": _now()})

    def held(self) -> list[Request]:
        # One that was answered before it was sent (the agent found it by asking what waits) is closed: it is not sent later.
        return [r for r in self.requests.values() if not r.delivered and r.status not in DONE]

    def unfinished(self) -> list[Request]:
        return [r for r in self.requests.values() if r.status not in DONE]

    def interrupt_working(self) -> int:
        """Server (re)start: requests left `working` can never finish. Returns count."""
        ids = [r.id for r in self.requests.values() if r.status == "working"]
        if ids:
            self._append({"type": "interrupted", "ids": ids, "at": _now()})
        return len(ids)

    def snapshot(self, connected: bool) -> dict[str, Any]:
        return {
            "type": "thread",
            "subject": self.subject,
            "entries": self.entries,
            "requests": {
                r.id: {"kind": r.kind, "status": r.status, "delivered": r.delivered} for r in self.requests.values()
            },
            "agentConnected": connected,
        }


def _is_riddle_note(subject: str) -> bool:
    """The subject is a file of UTF-8 text whose front matter has a `riddle:` key. One that cannot be
    read is no riddle note, and neither is one of other bytes: every thought act refuses it."""
    read = subjects.read(subject)
    if not isinstance(read, subjects.File):
        return False
    try:
        raw = Path(read.path).read_bytes()
        raw.decode()
    except (OSError, UnicodeDecodeError):
        return False
    from avlib.riddle import setup  # deferred: only a riddle note's doc label needs it
    return setup.is_riddle(raw)


def outgoing(th: Thread, label: str) -> str:
    """The message carrying every undelivered request, oldest first: its header, the line that
    says which lines are data, for a riddle note the line that says how to answer, then the requests."""
    verb = "Doc" if label == "doc" else "Page"
    shown, argument = subjects.names(th.subject)
    lines = [
        f"{verb} requests for {shown} (answer on the page with av message respond {argument} <phase> <request ids>):",
        kinds.WHAT_IS_DATA,
    ]
    # Only a markdown file is a note: an HTML page has the other label.
    if label == "doc" and _is_riddle_note(th.subject):
        lines.append(RIDDLE_NOTE)
    lines += [kinds.render(r) for r in th.held()]
    return "\n".join(lines)
