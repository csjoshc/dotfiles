"""What was said in an agent's session, read from the agent's own files.

A full-screen agent draws on the terminal's alternate screen, which keeps no scrollback, so a capture of
its pane is one page and the conversation has to come from the agent. Claude Code is the one read here.
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import procinfo

SESSION_ID = re.compile(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}")


def spoken(record: object) -> str:
    """The text a transcript record adds to the conversation: none for a tool call or its result,
    thinking, a record the harness injected, or a subagent's turn."""
    if not isinstance(record, dict) or record.get("type") not in ("user", "assistant"):
        return ""
    if record.get("isMeta") or record.get("isSidechain") or not isinstance(record.get("message"), dict):
        return ""
    content = record["message"].get("content")
    if isinstance(content, str):
        return content.strip()
    if not isinstance(content, list):
        return ""
    return "\n".join(block["text"] for block in content if isinstance(block, dict)
                     and block.get("type") == "text" and isinstance(block.get("text"), str)).strip()


def claude(pid: int) -> str | None:
    """The conversation of the Claude Code session running as pid, oldest turn first; None when pid is not one.

    Claude Code records a running session in <config>/sessions/<pid>.json (av/avlib/claude.py reads the same
    record) and appends each turn to <config>/projects/<cwd slug>/<session id>.jsonl. The config directory is
    the process's own CLAUDE_CONFIG_DIR: a launcher sets it per session, so this caller's environment lacks it.
    """
    try:
        env = procinfo.environ(pid, {"CLAUDE_CONFIG_DIR", "HOME"})
        config = Path(env.get("CLAUDE_CONFIG_DIR") or Path(env.get("HOME") or Path.home()) / ".claude")
        session = json.loads((config / "sessions" / f"{pid}.json").read_text(encoding="utf-8")).get("sessionId")
        if not isinstance(session, str) or not SESSION_ID.fullmatch(session):
            return None
        path = next(config.glob(f"projects/*/{session}.jsonl"), None)
        if path is None:
            return None
        # Not splitlines: it also breaks on U+2028, which JSON carries unescaped inside a string.
        lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
    except (OSError, ValueError, AttributeError):
        return None
    turns = [f"Claude Code session {session}, from {path}"]
    for line in lines:
        try:
            record = json.loads(line)
        except ValueError:
            continue  # the session is still writing its last line
        text = spoken(record)
        if text:
            turns.append(f"[{record['type']}]\n{text}")
    return "\n\n".join(turns) + "\n"
