#!/usr/bin/env python3
"""Stop (Claude Code, Codex): a reply over the word cap goes back once for a rewrite.

Usage: reply-gate.py --max-words N   (N comes from harness/managed.json)
Mode: block once. The harness sets stop_hook_active on the rewrite turn, which always passes,
so a reply that must be long costs one extra turn, never a loop.
Words are counted outside fenced code blocks; code, diffs and logs are not prose.
Never halts a session by accident: a bad payload or a bad option exits 1 (a non-blocking error
on every harness) and only the JSON verdict below blocks. Exit 2 is never used.
"""
from __future__ import annotations

import json
import re
import sys

# An unclosed fence runs to the end of the text, as markdown renderers treat it.
FENCE = re.compile(r"^(```|~~~).*?(?:^\1[^\n]*$|\Z)", re.DOTALL | re.MULTILINE)
REASON = (
    "Your reply is {words} words; the cap is {cap}. Rewrite it shorter: lead with the answer or the "
    "decision needed, cut process narration and recaps of output the user can see, state a caveat once. "
    "Only if the user asked for a long document, write it to a file and reply with the path."
)


def prose_words(text: str) -> int:
    return len(FENCE.sub("", text).split())


def max_words(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "--max-words" and argv[2].isdigit() and int(argv[2]) > 0:
        return int(argv[2])
    raise ValueError("usage: reply-gate.py --max-words N")


def main(argv: list[str]) -> int:
    try:
        cap = max_words(argv)
        payload = json.load(sys.stdin)
        text = payload["last_assistant_message"]  # null on a tool-only turn
    except (ValueError, KeyError, TypeError) as exc:
        print(f"reply-gate: {exc!r}", file=sys.stderr)
        return 1
    if payload.get("stop_hook_active") or not isinstance(text, str):
        return 0
    words = prose_words(text)
    if words > cap:
        print(json.dumps({"decision": "block", "reason": REASON.format(words=words, cap=cap)}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
