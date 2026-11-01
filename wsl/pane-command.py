#!/usr/bin/env python3
"""Write cwd and foreground argv as NUL-delimited fields for one real tmux pane."""
import os
import re
import subprocess
import sys
from pathlib import Path


def process(pid):
    base = Path('/proc') / str(pid)
    stat = (base / 'stat').read_text()
    fields = stat[stat.rindex(')') + 2:].split()
    return base, fields


def foreground(pane):
    if not re.fullmatch(r'%\d+', pane):
        raise ValueError('invalid pane id')
    pid = int(subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                       '#{pane_pid}'], text=True).strip())
    _, source = process(pid)
    pgid = int(source[5])  # /proc stat field 8: controlling terminal foreground pgrp.
    if pgid <= 0:
        raise ValueError('pane has no foreground process group')
    front, fields = process(pgid)
    if fields[4] != source[4]:  # field 7: controlling tty device number.
        raise ValueError('foreground process does not belong to the pane terminal')
    argv = [os.fsdecode(arg) for arg in (front / 'cmdline').read_bytes().split(b'\0') if arg]
    if not argv:
        raise ValueError('foreground argv is unavailable')
    cwd = os.readlink(front / 'cwd')
    # A shell has no program to replay; let tmux open a fresh shell in its cwd.
    if Path(argv[0]).name.lstrip('-') in {'sh', 'bash', 'zsh', 'dash', 'fish', 'ksh'}:
        argv = []
    return cwd, argv


def main():
    if len(sys.argv) != 2:
        raise ValueError('usage: pane-command.py %pane')
    cwd, argv = foreground(sys.argv[1])
    sys.stdout.buffer.write(b''.join(os.fsencode(item) + b'\0' for item in [cwd, *argv]))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'pane-command: {error}', file=sys.stderr)
        sys.exit(1)
