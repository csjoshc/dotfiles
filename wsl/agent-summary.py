#!/usr/bin/env python3
"""Render current tmux agent counts; the status interval refreshes focus clears."""
import os
import subprocess
import sys
from collections import Counter

COLORS = {'waiting': '#f5a142', 'done': '#a6e3a1', 'processing': '#89b4fa', 'error': '#f38ba8'}


def summary():
    if not os.environ.get('TMUX'):
        return ''
    states = subprocess.check_output(['tmux', 'list-panes', '-a', '-F', '#{@bootstrap_agent}'], text=True)
    counts = Counter(states.splitlines())
    return ' '.join(f'#[fg={color}]{counts[state]} {state}#[default]'
                    for state, color in COLORS.items() if counts[state])


if __name__ == '__main__':
    try:
        print(summary())
    except (OSError, subprocess.SubprocessError) as error:
        print(f'agent-summary: {error}', file=sys.stderr)
        sys.exit(1)
