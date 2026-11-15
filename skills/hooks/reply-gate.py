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

# A fence opens with 3+ backticks or tildes, indented when nested in a list; a backtick fence's
# info string holds no backtick, so a line like ```foo``` is prose.
OPEN = re.compile(r"^[ \t]*(`{3,}|~{3,})(.*)$")
REASON = (
    "Your reply is {words} words; the cap is {cap}. Rewrite it shorter: lead with the answer or the "
    "decision needed, cut process narration and recaps of output the user can see, state a caveat once. "
    "Only if the user asked for a long document, write it to a file and reply with the path."
)


def prose_words(text: str) -> int:
    """Words outside fenced code. A fence closes on a line of only its own character, at least as
    long as the opener; an unclosed fence runs to the end, as markdown renderers treat it."""
    count, fence = 0, ""
    for line in text.splitlines():
        if fence:
            bare = line.strip()
            if len(bare) >= len(fence) and set(bare) == {fence[0]}:
                fence = ""
            continue
        opener = OPEN.match(line)
        if opener and not (opener.group(1)[0] == "`" and "`" in opener.group(2)):
            fence = opener.group(1)
            continue
        count += len(line.split())
    return count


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
