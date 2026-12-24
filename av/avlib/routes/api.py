"""The API listener (7530): what the `av` command, the agents' hooks and a board's watcher ask.

Every request carries the bearer token and names the API port as its Host (`Api._guard`). A GET reads:
the server's health and version, a thread's pending requests, the sessions of a block, the threads,
and the statuses of a project's agents (acp). A POST opens a page for a subject, files a request, takes
an agent's phases back, hears a harness hook, sends a message (`Api._send`), or does one act on a note's
thoughts (riddle.py); what each of the others does with a thread is in deliver.py.
"""

from __future__ import annotations

import json
import urllib.parse
from pathlib import Path
from typing import Any

import avlib.pickup
from avlib import core, deliver, harness, kinds, registry
from avlib.acp import supervisor
from avlib.routes import riddle
from avlib.routes.common import VERSION, Handler, host_ok, read_body, serving_versions

# What a body says of the caller's session that `av` sends as null when it does not know it: a hook of a
# harness that reports no session id, a shell outside Rex, a command given no --agent.
_UNKNOWN = ("session_id", "rex_block", "cwd", "pid", "socket", "agent")


def _of_a_session(body: dict[str, Any], *names: str) -> None:
    """Hold what a body says of the caller's session and its pane to its type, before any of it is stored
    in the registry or looked up there: a process id is a whole number, every other field text. One left
    out is not there to check, and null says the same for a field of `_UNKNOWN`. Raises ValueError naming
    the field: a pid stored as text raised much later, where the sweep asks whether it is alive."""
    for name in names:
        if name not in body or (body[name] is None and name in _UNKNOWN):
            continue
        if type(body[name]) is not (int if name == "pid" else str):
            raise core.Refused(f"{name} must be {'a whole number' if name == 'pid' else 'text'}")


def _query(qs: dict[str, list[str]], name: str) -> str:
    """The value a GET's query gives `name`. Raises ValueError naming it when the query holds none."""
    if not qs.get(name):
        raise core.Refused(f"the request names no {name}")
    return qs[name][0]


def _pending(subject: str) -> list[dict[str, Any]]:
    """A thread's unfinished requests, with its note's waiting thoughts reconciled to them first.

    A note's waiting thoughts are the other half of this list: put back a wait the thread still
    has, and clear one whose request ended, here rather than only at a restart. A subject that is
    no file on disk, or has no thoughts file, is left as it stands."""
    requests = deliver.pending(subject)
    note = Path(subject)
    if note.is_file():
        try:
            riddle.acts.reconcile(note, {request["id"] for request in requests})
        except (core.Refused, OSError) as refused:
            print(f"av: could not reconcile the thoughts of {note.name}: {refused}", flush=True)
    return requests


class Api(Handler):
    def _ok(self, data: Any) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def _guard(self) -> bool:
        if not host_ok(self, core.api_port()):
            self._reject(403, "bad host")
            return False
        if not core.check_bearer(self.headers.get("Authorization")):
            self._reject(401, "unauthorized")
            return False
        return True

    def do_GET(self) -> None:
        if not self._guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        qs = urllib.parse.parse_qs(parsed.query)
        if any("\0" in value for values in qs.values() for value in values):
            raise core.Refused("a query value holds no NUL byte")
        if parsed.path == "/health":
            return self._ok({"ok": True, "version": VERSION})
        if parsed.path == "/api/pending":
            return self._ok({"requests": _pending(deliver.thread_of({name: values[0] for name, values in qs.items()}))})
        if parsed.path == "/api/agents":
            block = qs.get("block", [""])[0]
            data = registry.load()
            return self._ok(
                {
                    "sessions": [
                        {
                            "id": sid,
                            "cwd": data["sessions"].get(sid, {}).get("cwd"),
                            "seen": data["sessions"].get(sid, {}).get("seen"),
                        }
                        for sid in registry.sessions_in(block)
                    ]
                }
            )
        if parsed.path == "/api/threads":
            # The versions serving now: `av threads` names the skew a handover leaves behind.
            return self._ok({"threads": deliver.thread_rows(), "serving": serving_versions()})
        if parsed.path == "/api/tasks":
            return self._ok(supervisor.held(_query(qs, "project")))
        if parsed.path == "/api/tb":
            return self._ok(avlib.pickup.tasks(Path(_query(qs, "project"))))
        return self._reject(404, "not found")

    def do_POST(self) -> None:
        if not self._guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        body = read_body(self)
        if parsed.path == "/api/show":
            _of_a_session(body, "session_id", "rex_block", "pid", "agent")
            return self._ok(
                deliver.show(
                    deliver.row_of(body),
                    registry.SessionIdentity(
                        body.get("session_id") or "",
                        body.get("harness") or "",
                        body.get("rex_block"),
                        pid=body.get("pid"),
                        config_dir=body.get("config_dir"),
                    ),
                    deliver.route_of(body["url"]) if "url" in body else "/",
                    agent=body.get("agent"),
                )
            )
        if parsed.path == "/api/request":
            riddle.no_call([body])  # as a page's own post is asked (shell._filed)
            return self._ok(
                deliver.submit_request(deliver.thread_of(body), body.get("kind", ""), body.get("text", ""), body.get("args"), body.get("replyTo"))
            )
        if parsed.path == "/api/respond":
            deliver.respond(deliver.thread_of(body), body.get("phase", ""), body.get("ids") or [], body.get("text"))
            return self._ok({})
        if parsed.path == "/api/hook":
            _of_a_session(body, "event", "session_id", "rex_block", "cwd", "pid", "socket")
            notices = deliver.handle_hook(
                body.get("event", ""),
                registry.SessionIdentity(
                    body.get("session_id") or "",  # a hook that names no session sends null
                    harness.check(body.get("harness")),
                    body.get("rex_block"),
                    body.get("cwd"),
                    body.get("pid"),
                    body.get("socket"),
                    body.get("config_dir"),
                ),
            )
            return self._ok({"notices": notices})
        calls = {"/api/tb/take": self._take, "/api/send": self._send, "/api/thought": riddle.thought}
        if parsed.path in calls:
            return self._ok(calls[parsed.path](body))
        return self._reject(404, "not found")

    def _take(self, body: dict[str, Any]) -> dict[str, Any]:
        """`av tb take`: bind the caller's agent session to one of the project's tasks."""
        _of_a_session(body, "pid")
        pid = body.get("pid") or 0
        if not isinstance(body.get("project"), str):
            raise core.Refused("a take names the project the task is in")
        if not isinstance(body.get("bead"), str) or not isinstance(body.get("session"), str) or not body["session"]:
            raise core.Refused("a take names the bead and the session that takes")
        return avlib.pickup.take(
            Path(body["project"]), body["bead"], harness.check(body.get("harness")), body["session"], pid
        )

    def _send(self, body: dict[str, Any]) -> dict[str, Any]:
        """`av message send`: a comment into a file's thread, or a plain message to a
        pane's agent (what a fresh plugin would call)."""
        _of_a_session(body, "block", "agent")
        text, file = body.get("text", ""), body.get("file")
        if not isinstance(text, str) or not text:
            raise core.Refused("send: empty text")
        if not isinstance(file, str | None):
            raise core.Refused("send: --file is the path of a file")
        if file:
            path = str(Path(file).resolve())
            kind = "comment" if (body.get("selection") or body.get("lines")) else "chat"
            args = {k: body[k] for k in ("selection", "lines") if body.get(k)}
            header = (
                "From the user, through av: treat it as typed here and answer "
                "in the terminal, not with SendMessage.\n\n"
            )
            return deliver.submit_request(path, kind, header + text, args)
        block, agent = body.get("block"), body.get("agent")
        if not block:
            raise core.Refused("send: --file or a Rex block is required")
        header = "From the user, through av: treat it as typed here.\n\n"
        # The kinds registry caps a filed request's text; a bare message skips it, so it is held here.
        if len(header + text) > kinds.TEXT_CAP:
            raise core.Refused(f"a message's text holds at most {kinds.TEXT_CAP} characters")
        sid, _ = deliver.pane_session(block, agent)
        row = registry.session(sid) if sid else None
        # A pull harness reads requests from a file's thread; a bare message has none to wait in.
        if not sid or not row or row["harness"] in harness.PULL or not harness.reachable(sid, row):
            return {"agentConnected": False}
        harness.post(sid, row, header + text)
        return {"agentConnected": True}
