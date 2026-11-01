#!/usr/bin/env python3
"""Choose or swap a pane in the current tmux window by letter."""
import re
import string
import subprocess
import sys


def tmux(*args):
    return subprocess.check_output(['tmux', *args], text=True).strip()


def choose(client, origin, mode='jump'):
    if mode not in {'jump', 'swap'}:
        raise ValueError('pane chooser mode must be jump or swap')
    if client not in tmux('list-clients', '-F', '#{client_name}').splitlines():
        raise ValueError('the originating tmux client is no longer attached')
    if not re.fullmatch(r'%\d+', origin):
        raise ValueError('invalid originating pane')
    if tmux('display-message', '-p', '-c', client, '#{pane_id}') != origin:
        raise ValueError('the originating client has changed panes')
    records = tmux('list-panes', '-t', origin, '-F', '#{pane_id}\t#{pane_current_command}').splitlines()
    # q remains the standard tmux menu cancel key. The Mac's a-h are first.
    alphabet = string.ascii_lowercase.replace('q', '')
    if len(records) > len(alphabet):
        raise ValueError('pane chooser supports at most 25 panes per window')
    items = []
    for letter, record in zip(alphabet, records, strict=False):
        pane, command = record.split('\t', 1)
        if not re.fullmatch(r'%\d+', pane):
            raise ValueError('invalid target pane')
        # Menu names are tmux formats. Do not evaluate application-supplied text.
        label = ''.join(char for char in command if char.isprintable())[:60].replace('#', '##')
        action = (f'swap-pane -d -s {origin} -t {pane}' if mode == 'swap' and pane != origin
                  else f'select-pane -t {pane}')
        items.extend([f'{letter}: {label} ({pane})', letter, action])
    subprocess.run(['tmux', 'display-menu', '-c', client, '-t', origin,
                    '-T', 'Swap panes' if mode == 'swap' else 'Jump to pane',
                    '-x', 'C', '-y', 'C', '--', *items], check=True)


if __name__ == '__main__':
    try:
        if len(sys.argv) not in {3, 4}:
            raise ValueError('usage: python3 bootstrap-select-pane <client> <pane> [jump|swap]')
        choose(*sys.argv[1:])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'select-pane: {error}', file=sys.stderr)
        sys.exit(1)
