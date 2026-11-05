"""Inspect literal env assignments for status advice, without executing shell code."""
from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

ASSIGNMENT = re.compile(r"^(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$")


def states(env_text: str, template: str) -> dict[str, str]:
    declared: dict[str, str] = {}
    for line in template.splitlines():
        match = ASSIGNMENT.match(line)
        if match and not match[2]:
            declared.setdefault(match[1], 'empty')
    for line in env_text.splitlines():
        match = ASSIGNMENT.match(line.strip())
        if not match or match[1] not in declared:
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
            declared[name] = 'unverified'
        else:
            declared[name] = 'set' if tokens[0].partition('=')[2] else 'empty'
    return declared


def main() -> None:
    try:
        template = Path(sys.argv[2]).read_text(encoding='utf-8')
    except (OSError, UnicodeError):
        print('secrets: declaration names could not be read; values remain unverified')
        return
    try:
        values = states(Path(sys.argv[1]).read_text(encoding='utf-8'), template)
    except (OSError, UnicodeError):
        values = dict.fromkeys(states('', template), 'unverified')
    for name, state in values.items():
        print(state, name)


if __name__ == '__main__':
    main()
