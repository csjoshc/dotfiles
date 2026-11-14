"""opencode delivery: every TUI is a client of one background service that runs all the
sessions. The service writes its address and password to <state home>/opencode/service.json
(0600); posting to a session's prompt endpoint starts a turn or steers a busy one.
Mirrors ah (platform/session.ts), checked against opencode 2.2.7's /openapi.json."""

from __future__ import annotations

import base64
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from avlib import core


def service() -> dict[str, Any] | None:
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state")
    try:
        data = json.loads((state / "opencode" / "service.json").read_text())
        return {"url": str(data["url"]), "pid": int(data["pid"]), "password": str(data["password"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def alive() -> bool:
    """Sessions outlive their TUIs in the service, so the service running is as close as
    it gets to one being reachable."""
    svc = service()
    return bool(svc and core.pid_alive(svc["pid"]))


def post(session_id: str, text: str) -> None:
    """Raises OSError (an HTTP error status included) when the service doesn't take it."""
    svc = service()
    if not svc:
        raise OSError("opencode's service isn't running")
    auth = base64.b64encode(f"opencode:{svc['password']}".encode()).decode()
    req = urllib.request.Request(
        f"{svc['url']}/api/session/{urllib.parse.quote(session_id, safe='')}/prompt",
        data=json.dumps({"text": text}).encode(),
        headers={"Authorization": f"Basic {auth}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5):
        pass
