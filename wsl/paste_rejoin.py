#!/usr/bin/env python3
"""Rejoin a pasted command block that an agent's TUI hard-wrapped: stdin to stdout, exit 1 if unchanged.

An agent TUI wraps long lines itself, printing real newlines and an indent, so a copied command pastes
as several rows and the shell runs each one. The clipboard does not say which line breaks were wraps,
so this guesses: the pane was as wide as the longest row, and a break is a wrap when the next row's
first word would not have fit. A row that starts with a command stays apart, since the longest line of
a block always looks full. Devin cuts a row at a fixed column instead, inside a word if need be, so
there a full row joins the next with no space. zsh/paste-rejoin.zsh runs this on a multi-line paste
and can undo it.
"""
import shutil
import sys
from itertools import pairwise

# Rows shorter than this were never wrapped: no agent pane is that narrow.
MIN_WIDTH = 40
# Devin indents a code row by three spaces and cuts it at a fixed column; Claude Code indents by two
# and breaks at a space (Devin CLI v3000.12.57 in a 69-column pane, 2026-11-14).
HARD_CUT_INDENT = 3
# Words that start a shell line but are not files on PATH.
SHELL_WORDS = frozenset(
    ". [[ { } alias builtin case cd command declare do done elif else esac eval exec exit export fi for function "
    "if local popd pushd read return select set source then trap typeset unalias unset until wait while".split())


def begins_line(word: str) -> bool:
    return word in SHELL_WORDS or word.startswith("#") or shutil.which(word) is not None


def indent(row: str) -> int:
    return len(row) - len(row.lstrip(" "))


def rejoin(text: str) -> str:
    rows = [row.rstrip() for row in text.split("\n")]
    while rows and not rows[-1]:
        rows.pop()
    if not rows:
        return ""
    # A selection usually starts at the first word, so the agent's indent shows on the rows after it.
    pad = min((indent(row) for row in rows[1:] if row), default=indent(rows[0]))
    if indent(rows[0]):
        pad = min(pad, indent(rows[0]))
    hard_cut = pad == HARD_CUT_INDENT
    rows = [row[min(pad, indent(row)):] for row in rows]
    width = max(map(len, rows))
    # One full row may just be the longest line; two were cut.
    cut_twice = sum(len(row) == width for row in rows) > 1
    out = rows[:1]
    for prev, row in pairwise(rows):
        first = row.split(" ", 1)[0]
        # After && or | the next word is a command either way, so there it says nothing about the break.
        starts_line = begins_line(first) and not prev.endswith(("&&", "|"))
        if width < MIN_WIDTH or not prev or not row or prev[-1] == "\\":
            out.append(row)
        elif hard_cut:
            if indent(row) > 1:
                out.append(row)  # a cut leaves one space at most, so this indent is the agent's
            elif len(prev) == width and (cut_twice or not starts_line):
                out[-1] += row  # one space at the start of the row is the command's own
            elif len(prev) == width - 1 and not starts_line and not indent(row):
                out[-1] += " " + row  # the cut fell after a space, which the copy dropped
            else:
                out.append(row)
        elif row[0].isspace() or starts_line:
            out.append(row)  # a row with its own indent is a line the agent wrote
        elif len(prev) >= width and len(prev.rsplit(" ", 1)[-1]) + len(first) > width:
            out[-1] += row  # a token longer than the pane, cut at its edge
        elif len(prev) + 1 + len(first) > width:
            out[-1] += " " + row
        else:
            out.append(row)
    return "\n".join(out)


if __name__ == "__main__":
    copied = sys.stdin.read()
    result = rejoin(copied)
    if result == copied.rstrip("\n"):
        sys.exit(1)
    sys.stdout.write(result)
