"""One definition of a unified-diff hunk header and body.

The gates and the av diff renderer all read `git diff` output; each spelled the header format
itself (three regexes, three edge-case behaviours). This module owns the format: `parse_header`
for line-at-a-time readers, `headers` for whole-text scans, and `hunks` for readers that count
body lines against the header and refuse a truncated diff."""
from __future__ import annotations

import re
from collections.abc import Iterator

HEADER = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_header(line: str) -> tuple[int, int, int, int] | None:
    """(old start, old count, new start, new count) of a hunk header line, or None.

    An omitted count is 1, as git writes it; an explicit `,0` is 0 (a pure insertion or deletion,
    whose start names the line before the gap)."""
    match = HEADER.match(line)
    if not match:
        return None
    return (int(match[1]), int(match[2]) if match[2] is not None else 1,
            int(match[3]), int(match[4]) if match[4] is not None else 1)


def headers(diff: str) -> Iterator[tuple[int, int, int, int]]:
    """Every hunk header in a diff, in order, without reading bodies."""
    for line in diff.splitlines():
        if parsed := parse_header(line):
            yield parsed


def hunks(diff: str) -> list[tuple[int, int, int, int, list[str]]] | None:
    """Each hunk as old start, old count, new start, new count and its body tags, in order.

    A hunk is read by its counts, not by where the next header appears, so a body cut short gives
    None: a truncated or hand-made diff cannot be trusted to have kept every changed line. Lines
    outside hunks (file headers, `\\ No newline at end of file`) are skipped."""
    lines = diff.splitlines()
    found: list[tuple[int, int, int, int, list[str]]] = []
    at = 0
    while at < len(lines):
        parsed = parse_header(lines[at])
        if parsed is None:
            at += 1
            continue
        old_start, old_count, new_start, new_count = parsed
        at += 1
        body: list[str] = []
        old_left, new_left = old_count, new_count
        while at < len(lines) and (old_left or new_left):
            tag = lines[at][:1] or " "
            if tag == "\\":  # "\ No newline at end of file": it says nothing about lines
                at += 1
                continue
            if tag == "-":
                old_left -= 1
            elif tag == "+":
                new_left -= 1
            elif tag == " ":
                old_left -= 1
                new_left -= 1
            else:
                break
            body.append(tag)
            at += 1
        if old_left or new_left:
            return None
        found.append((old_start, old_count, new_start, new_count, body))
    return found
