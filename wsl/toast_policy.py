#!/usr/bin/env python3
"""Consume one tmux state observation and report whether a toast is eligible.

No delivery occurs here. Focused, detached and stale observations are consumed
too, so losing focus or attaching later cannot resurrect an old notification.
"""
import os
import re
import subprocess
import sys
import time


def tmux(*args):
    return subprocess.check_output(['tmux', *args], text=True, timeout=.5).rstrip('\n')


def validate_pane(pane):
    if not os.environ.get('TMUX') or not re.fullmatch(r'%[0-9]+', pane):
        raise ValueError('expected an explicit tmux pane and server')


def eligible(pane, token):
    """Recheck age/current state and attached-client focus before delivery."""
    validate_pane(pane)
    if not re.fullmatch(r'(waiting|done):[0-9]{1,20}', token):
        raise ValueError('invalid notification observation')
    state, since = token.split(':')
    if not 0 <= time.time_ns() - int(since) <= 30_000_000_000:
        return False
    row = tmux('display-message', '-p', '-t', pane,
               '#{pane_id}\t#{window_id}\t#{@bootstrap_agent}:#{@bootstrap_agent_since}')
    actual, window, current = row.split('\t')
    if actual != pane or current != token or not re.fullmatch(r'@[0-9]+', window):
        return False
    if tmux('show-options', '-gv', 'focus-events') != 'on':
        return False
    sessions = {session for win, session in
                (line.split('\t') for line in tmux('list-windows', '-a', '-F',
                                                   '#{window_id}\t#{session_id}').splitlines())
                if win == window}
    attached = False
    for row in tmux('list-clients', '-F', '#{session_id}\t#{client_flags}').splitlines():
        session, raw_flags = row.split('\t')
        flags = set(raw_flags.split(','))
        if session not in sessions or 'control-mode' in flags:
            continue
        if 'focused' in flags or 'suspended' in flags or 'attached' not in flags:
            return False
        attached = True
    current = tmux('display-message', '-p', '-t', pane,
                   '#{@bootstrap_agent}:#{@bootstrap_agent_since}')
    return attached and current == token and 0 <= time.time_ns() - int(since) <= 30_000_000_000


def claim(pane):
    validate_pane(pane)
    row = tmux('display-message', '-p', '-t', pane,
               '#{pane_id}\t#{window_id}\t#{@bootstrap_agent}\t#{@bootstrap_agent_since}')
    actual, window, state, since = row.split('\t')
    if actual != pane or not re.fullmatch(r'@[0-9]+', window):
        raise ValueError('tmux did not resolve the exact originating pane')
    if state not in ('waiting', 'done') or not re.fullmatch(r'[0-9]{1,20}', since):
        return None
    token = state + ':' + since
    # One server command queue compares current state, age and prior observation
    # before recording the token. Only the winning observer receives the marker.
    # Every interpolated value is from the narrow validated alphabets above.
    condition = ('#{&&:#{==:#{@bootstrap_agent},' + state + '},#{&&:'
                 '#{==:#{@bootstrap_agent_since},' + since + '},'
                 '#{!=:#{@bootstrap_toast_observed},' + token + '}}}')
    claimed = tmux('if-shell', '-F', '-t', pane, condition,
                   f'set-option -p -t {pane} @bootstrap_toast_observed {token} ; display-message -p claimed')
    if claimed != 'claimed':
        return None
    return token if eligible(pane, token) else None


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: python3 toast_policy.py <pane>')
        result = claim(sys.argv[1])
        if result:
            print(result.split(':')[0])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'toast-policy: {error}', file=sys.stderr)
        sys.exit(1)
