#!/usr/bin/env python3
"""Refuse an approval prompt nobody is there to answer.

A prompt has no timeout. One shown at 00:43 held a whole drive until 07:43, for a command that only
read logs; the user was at the Mac, in other sessions, and had last written to that one 23 minutes
earlier. So two signs count: the keyboard and pointer idle past the threshold, or the user's last
message to this session older than it. Either way the prompt is answered "block" with what the agent
should do instead. Otherwise this prints nothing and the prompt shows as usual.

Two events, one script: UserPromptSubmit notes when the user wrote to a session, PermissionRequest
decides. A session with no note (it began before this was installed) is judged on idleness alone.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

THRESHOLD = 600.0  # seconds: idle this long, or this long since the user's last message
ENV = "UNATTENDED_PROMPT_SECONDS"  # another threshold for one run
KEEP = 7 * 86400.0  # a session's note is dropped a week after its last message


def idle_seconds() -> float | None:
    """Seconds since the last key or pointer input, from macOS; None where that cannot be read."""
    try:
        printed = subprocess.run(["ioreg", "-c", "IOHIDSystem"], capture_output=True, text=True,
                                 timeout=2, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r'"HIDIdleTime" = (\d+)', printed)
    return int(found[1]) / 1e9 if found else None


def note_of(session: object) -> Path | None:
    """Where a session's last-message time is kept. The id is the harness's, so it names no path."""
    if not isinstance(session, str) or not session:
        return None
    state = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state")
    return state / "unattended-prompt" / re.sub(r"[^A-Za-z0-9_-]", "_", session)[:120]


def note_message(session: object, now: float) -> None:
    note = note_of(session)
    if note is None:
        return
    note.parent.mkdir(parents=True, exist_ok=True)
    note.write_text(f"{now}\n")
    for other in note.parent.iterdir():
        try:
            if now - float(other.read_text()) > KEEP:
                other.unlink()
        except (OSError, ValueError):
            pass


def since_message(session: object, now: float) -> float | None:
    note = note_of(session)
    try:
        return now - float(note.read_text()) if note else None
    except (OSError, ValueError):
        return None


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return 0
    if not isinstance(payload, dict):
        return 0
    session, now = payload.get("session_id"), time.time()
    if payload.get("hook_event_name") == "UserPromptSubmit":
        try:
            note_message(session, now)
        except OSError:
            pass
        return 0
    try:
        threshold = float(os.environ.get(ENV, ""))
    except ValueError:
        threshold = THRESHOLD
    idle, quiet = idle_seconds(), since_message(session, now)
    if idle is not None and idle >= threshold:
        why = f"Nobody has touched this Mac for {int(idle // 60)} minutes"
    elif quiet is not None and quiet >= threshold:
        why = f"The user last wrote to this session {int(quiet // 60)} minutes ago"
    else:
        return 0
    print(json.dumps({"decision": "block", "reason": (
        f"{why}, so nobody is there to approve this and it was not run. Do not wait and do not send it "
        "again as written. Do the same work with one plain command per call (no loop, no `cd ... &&` "
        "chain, no command substitution), or carry on without it and say what you skipped.")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
