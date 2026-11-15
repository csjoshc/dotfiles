"""Claude Code delivery: each session binds a cross-session messaging inbox socket and
records it in <config>/sessions/<pid>.json. Posting is one JSON line on the unix socket.
Discovery mirrors ah (platform/session.ts): scan every config dir — CLAUDE_CONFIG_DIR
roots, the ones sessions report and ~/.claude — so pack profiles work."""

from __future__ import annotations

import json
import os
import socket
from dataclasses import dataclass
from pathlib import Path

from avlib import core, registry


@dataclass
class Process:
    pid: int
    session_id: str
    cwd: str
    status: str
    socket: str | None


def config_dirs() -> list[Path]:
    # A launcher sets CLAUDE_CONFIG_DIR for its own session, so the server rarely inherits it.
    named = [os.environ.get("CLAUDE_CONFIG_DIR"), *registry.config_dirs()]
    dirs = dict.fromkeys([Path(d) for d in named if d] + [Path.home() / ".claude"])
    return [d for d in dirs if (d / "sessions").is_dir()]


def processes() -> list[Process]:
    found = []
    for cfg in config_dirs():
        for f in (cfg / "sessions").glob("*.json"):
            try:
                pid = int(f.stem)
            except ValueError:
                continue
            if not core.pid_alive(pid):
                continue
            try:
                raw = json.loads(f.read_text())
            except (OSError, ValueError):
                continue  # mid-write
            if isinstance(raw.get("sessionId"), str):
                found.append(
                    Process(
                        pid,
                        raw["sessionId"],
                        str(raw.get("cwd") or ""),
                        str(raw.get("status") or ""),
                        raw.get("messagingSocketPath"),
                    )
                )
    return found


def by_session(session_id: str) -> Process | None:
    return next((p for p in processes() if p.session_id == session_id), None)


def socket_for(session_id: str) -> str | None:
    proc = by_session(session_id)
    return proc.socket if proc else None


def post(socket_path: str, text: str) -> None:
    """Write one message line to the session's inbox socket. Raises on failure — the
    caller leaves the request undelivered (held) rather than dropping it."""
    line = json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"
    conn = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        conn.settimeout(2.0)
        conn.connect(socket_path)
        conn.sendall(line.encode())
    finally:
        conn.close()
