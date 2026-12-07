#!/usr/bin/env python3
"""Focus the oldest waiting agent, then oldest done agent, for one tmux client."""
import subprocess
import sys


def tmux(*args):
    return subprocess.check_output(['tmux', *args], text=True).strip()


def jump(client):
    if client not in tmux('list-clients', '-F', '#{client_name}').splitlines():
        raise ValueError('the originating tmux client is no longer attached')
    current = tmux('display-message', '-p', '-c', client, '#{pane_id}')
    records = tmux('list-panes', '-a', '-F',
                   '#{pane_id}\t#{session_id}\t#{window_id}\t#{@bootstrap_agent}\t#{@bootstrap_agent_since}')
    candidates = []
    for line in records.splitlines():
        # Empty timestamps from an older notifier count as the oldest entries.
        fields = line.split('\t')
        fields += [''] * (5 - len(fields))
        pane, session, window, state, since = fields
        if pane == current or state not in {'waiting', 'done'}:
            continue
        candidates.append((0 if state == 'waiting' else 1,
                           int(since) if since.isdigit() else 0, int(pane[1:]), pane, session, window))
    if not candidates:
        subprocess.run(['tmux', 'display-message', '-c', client, 'No waiting or finished agents'], check=True)
        return
    _, _, _, pane, session, window = min(candidates)
    tmux('select-window', '-t', window)
    tmux('select-pane', '-t', pane)
    tmux('switch-client', '-c', client, '-t', session)
    tmux('set-option', '-pu', '-t', pane, '@bootstrap_agent')
    tmux('set-option', '-pu', '-t', pane, '@bootstrap_agent_since')


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: bootstrap-jump-agent <originating-client>')
        jump(sys.argv[1])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'jump-agent: {error}', file=sys.stderr)
        sys.exit(1)
