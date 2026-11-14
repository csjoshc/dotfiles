"""Per-file request threads: an append-only jsonl journal shared by pages and agents.

A request is a chat message or a selection comment from a page. The agent replies with
phases (start/progress/reply/done/needs-reply/error) through `av message respond`.
Requests the bound agent never received stay undelivered ("held") until a session can
take them; a `delivered` journal record is what survives a server restart, so a request
is only ever lost by a crash between socket write and journal append — never resent.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
from typing import Any

from avlib import core

KINDS = ("chat", "comment")
PHASES = ("start", "progress", "reply", "done", "needs-reply", "error")
DONE = ("done", "error", "interrupted")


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


def quote(path: str) -> str:
    return (
        f'"{path}"' if not path.replace("/", "").replace("_", "").replace("-", "").replace(".", "").isalnum() else path
    )


def format_request(req: Request) -> str:
    head = f"Request {req.id}"
    if req.reply_to:
        head += f", answering {req.reply_to}"
    if req.kind == "comment":
        sel = req.args.get("selection", "")
        where = ""
        if req.args.get("prefix") or req.args.get("suffix"):
            where = f' (after "{req.args.get("prefix", "")}", before "{req.args.get("suffix", "")}")'
        elif req.args.get("lines"):
            where = f" on lines {req.args['lines']}"
        return f'{head}: a comment on the passage "{sel}"{where}:\n{req.text}'
    return f"{head}: {req.text}"


class Thread:
    """One file's thread. `subject` is the file's absolute path."""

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
            if line.strip():
                self._apply(json.loads(line))

    def _apply(self, ev: dict[str, Any]) -> None:
        t = ev["type"]
        if t == "request":
            req = Request(ev["id"], ev["kind"], ev["text"], ev.get("args") or {}, ev["at"], ev.get("replyTo"))
            self.requests[req.id] = req
            self.order.append(req.id)
            self.entries.append(
                {"type": "request", **{k: getattr(req, k) for k in ("id", "kind", "text", "args", "at")}}
            )
        elif t == "delivered":
            for rid in ev["ids"]:
                if rid in self.requests:
                    self.requests[rid].delivered = True
        elif t == "phase":
            for rid in ev["ids"]:
                if rid in self.requests:
                    self.requests[rid].phases.append({"phase": ev["phase"], "text": ev.get("text"), "at": ev["at"]})
            self.entries.append(
                {"type": "phase", "ids": ev["ids"], "phase": ev["phase"], "text": ev.get("text"), "at": ev["at"]}
            )
        elif t == "interrupted":
            for rid in ev["ids"]:
                if rid in self.requests:
                    self.requests[rid].phases.append({"phase": "interrupted", "text": None, "at": ev["at"]})

    def _append(self, ev: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a") as f:
            f.write(json.dumps(ev) + "\n")
        self._apply(ev)

    def add_request(
        self, kind: str, text: str, args: dict[str, Any] | None = None, reply_to: str | None = None
    ) -> Request:
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {KINDS}")
        rid = secrets.token_hex(12)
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
            raise ValueError(f"phase must be one of {PHASES}")
        self._append({"type": "phase", "ids": ids, "phase": phase, "text": text, "at": _now()})

    def held(self) -> list[Request]:
        return [r for r in self.requests.values() if not r.delivered]

    def unfinished(self) -> list[Request]:
        return [r for r in self.requests.values() if r.status not in DONE]

    def interrupt_working(self) -> int:
        """Server (re)start: requests left `working` can never finish. Returns count."""
        ids = [r.id for r in self.requests.values() if r.status == "working"]
        if ids:
            self._append({"type": "interrupted", "ids": ids, "at": _now()})
        return len(ids)

    def outgoing(self, label: str) -> str:
        """The socket payload carrying every undelivered request, oldest first."""
        verb = "Doc" if label == "doc" else "Page"
        lines = [
            f"{verb} requests for {self.subject} (answer on the page with "
            f"av message respond {quote(self.subject)} <phase> <request ids>):"
        ]
        lines += [format_request(r) for r in self.held()]
        return "\n".join(lines)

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
