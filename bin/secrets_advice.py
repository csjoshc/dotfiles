"""Inspect literal env assignments for status advice, without executing shell code."""
from __future__ import annotations

import re
import shlex

ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def states(env_text: str) -> dict[str, str]:
    """Every name a store assigns and whether it has a value: set, empty, or unverified.

    sops' own sops_* lines are not names. A value holding $ or a backtick is unverified, since sourcing
    the store would expand it. The last assignment of a name wins, as it does when the store is sourced.
    """
    found: dict[str, str] = {}
    for line in env_text.splitlines():
        match = ASSIGNMENT.match(line.strip())
        if not match or match[1].startswith('sops_'):
            continue
        name, value = match.groups()
        try:
            lexer = shlex.shlex(name + '=' + value, posix=True, punctuation_chars=True)
            lexer.whitespace_split = True
            # shlex would start a comment at `A=#x`; Bash keeps `#x` and only a word-initial `#` comments.
            lexer.commenters = ''
            words = list(lexer)
            tokens = words[:next((i for i, word in enumerate(words) if i and word.startswith('#')), len(words))]
        except ValueError:
            tokens = []
        if (len(tokens) != 1 or not tokens[0].startswith(name + '=')
                or any(char in value for char in ('$', '`'))):
            found[name] = 'unverified'
        else:
            found[name] = 'set' if tokens[0].partition('=')[2] else 'empty'
    return found
