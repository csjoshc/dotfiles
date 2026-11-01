#!/usr/bin/env python3
"""Publish a native Windows Terminal title through the hook's own controlling tty."""
import os
import sqlite3
import subprocess
import sys

from native_toast import dispatch
from project_label import agent_title
from terminal_target import open_target


def notify(state):
    if state not in {'waiting', 'done', 'processing', 'idle', 'error', 'clear'}:
        raise ValueError('invalid notification state')
    if not os.environ.get('WT_SESSION') or os.environ.get('TMUX'):
        return
    try:
        token = os.environ.get('BOOTSTRAP_TERMINAL_TARGET')
        fd = open_target(token) if token else os.open('/dev/tty', os.O_WRONLY | os.O_NOCTTY)
    except (OSError, ValueError, IndexError):
        return  # Never fall back from a stale explicit target to the service tty.
    try:
        title = agent_title(state)
        message = title.removeprefix(f'[{state}] ')
        os.write(fd, ('\x1b]0;' + title + '\x1b\\').encode())
        # WT's native tab/taskbar progress transport. Completion and idle must
        # remove a previous indeterminate/warning/error indicator.
        progress = {'processing': '3;0', 'waiting': '4;100', 'error': '2;100'}.get(state, '0;0')
        os.write(fd, ('\x1b]9;4;' + progress + '\x07').encode())
        try:
            dispatch(state, message)
        except (OSError, ValueError, sqlite3.Error, subprocess.SubprocessError) as error:
            # Optional notifications cannot break existing title/progress hooks.
            print('native-toast: '+type(error).__name__, file=sys.stderr)
    finally:
        os.close(fd)


if __name__ == '__main__':
    try:
        if len(sys.argv) != 2:
            raise ValueError('usage: native-notify.py <state>')
        notify(sys.argv[1])
    except (OSError, ValueError) as error:
        print(f'native-notify: {error}', file=sys.stderr)
        sys.exit(1)
