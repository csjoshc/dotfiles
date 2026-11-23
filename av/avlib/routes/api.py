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
from avlib import acp, core, deliver, harness, registry
from avlib.routes import riddle
from avlib.routes.common import VERSION, _body, _Handler, _host_ok


class Api(_Handler):
    def _ok(self, data: Any) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(data).encode())

    def _guard(self) -> bool:
        if not _host_ok(self, core.api_port()):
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
        try:
            if parsed.path == "/health":
                return self._ok({"ok": True, "version": VERSION})
            if parsed.path == "/api/pending":
                return self._ok({"requests": deliver.pending(deliver.thread_of({name: values[0] for name, values in qs.items()}))})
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
                return self._ok({"threads": deliver.thread_rows()})
            if parsed.path == "/api/tasks":
                return self._ok(acp.held(qs["project"][0]))
            if parsed.path == "/api/tb":
                return self._ok(avlib.pickup.tasks(Path(qs["project"][0])))
            return self._reject(404, "not found")
        except (KeyError, IndexError, ValueError) as e:
            return self._reject(400, str(e))

    def do_POST(self) -> None:
        if not self._guard():
            return
        parsed = urllib.parse.urlparse(self.path)
        try:
            body = _body(self)
            if parsed.path == "/api/show":
                return self._ok(
                    deliver.show(
                        deliver.row_of(body),
                        body.get("harness"),
                        body.get("session_id"),
                        body.get("rex_block"),
                        body.get("pid"),
                        body.get("agent"),
                        body.get("config_dir"),
                        deliver.route_of(body["url"]) if "url" in body else "/",
                    )
                )
            if parsed.path == "/api/request":
                riddle.no_call([body])  # as a page's own post is asked (shell._filed)
                return self._ok(
                    deliver.submit_request(deliver.thread_of(body), body["kind"], body["text"], body.get("args"), body.get("replyTo"))
                )
            if parsed.path == "/api/respond":
                deliver.respond(deliver.thread_of(body), body["phase"], body.get("ids") or [], body.get("text"))
                return self._ok({})
            if parsed.path == "/api/hook":
                notices = deliver.handle_hook(
                    body.get("event", ""),
                    harness.check(body.get("harness")),
                    body.get("session_id") or "",  # a hook that names no session sends null
                    body.get("rex_block"),
                    body.get("cwd"),
                    body.get("pid"),
                    body.get("socket"),
                    body.get("config_dir"),
                )
                return self._ok({"notices": notices})
            if parsed.path == "/api/tb/take":
                return self._ok(self._take(body))
            if parsed.path == "/api/send":
                return self._ok(self._send(body))
            if parsed.path == "/api/thought":
                return self._ok(riddle.thought(body))
            return self._reject(404, "not found")
        except (KeyError, ValueError) as e:
            return self._reject(400, str(e))
        except OSError as e:
            return self._reject(502, str(e))

    def _take(self, body: dict[str, Any]) -> dict[str, Any]:
        """`av tb take`: bind the caller's agent session to one of the project's tasks."""
        pid = body.get("pid") or 0
        if not isinstance(pid, int):
            raise ValueError("a take's pid is a number")
        if not isinstance(body.get("project"), str):
            raise ValueError("a take names the project the task is in")
        if not isinstance(body.get("bead"), str) or not isinstance(body.get("session"), str) or not body["session"]:
            raise ValueError("a take names the bead and the session that takes")
        return avlib.pickup.take(
            Path(body["project"]), body["bead"], harness.check(body["harness"]), body["session"], pid
        )

    def _send(self, body: dict[str, Any]) -> dict[str, Any]:
        """`av message send`: a comment into a file's thread, or a plain message to a
        pane's agent (what a fresh plugin would call)."""
        text = body.get("text", "")
        if not text:
            raise ValueError("send: empty text")
        if body.get("file"):
            path = str(Path(body["file"]).resolve())
            kind = "comment" if (body.get("selection") or body.get("lines")) else "chat"
            args = {k: body[k] for k in ("selection", "lines") if body.get(k)}
            header = (
                "From the user, through av: treat it as typed here and answer "
                "in the terminal, not with SendMessage.\n\n"
            )
            return deliver.submit_request(path, kind, header + text, args)
        block, agent = body.get("block"), body.get("agent")
        if not block:
            raise ValueError("send: --file or a Rex block is required")
        sid, _ = deliver.pane_session(block, agent)
        row = registry.session(sid) if sid else None
        # A pull harness reads requests from a file's thread; a bare message has none to wait in.
        if not sid or not row or row["harness"] in harness.PULL or not harness.reachable(sid, row):
            return {"agentConnected": False}
        header = "From the user, through av: treat it as typed here.\n\n"
        harness.post(sid, row, header + text)
        return {"agentConnected": True}
