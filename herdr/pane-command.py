#!/usr/bin/env python3
"""Write cwd and foreground argv as NUL-delimited fields for one real tmux pane."""
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import procinfo
from herdr_backend import Client, active


def foreground(pane, env=None):
    env = os.environ if env is None else env
    if active(env):
        pid = Client(env).process_id(pane)
    else:
        if not re.fullmatch(r'%\d+', pane):
            raise ValueError('invalid pane id')
        pid = int(subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                           '#{pane_pid}'], text=True).strip())
    source = procinfo.stat(pid)
    if active(env) and source.uid != os.getuid():
        raise ValueError('Herdr process belongs to another user')
    pgid = source.tpgid
    if pgid <= 0:
        raise ValueError('pane has no foreground process group')
    if procinfo.stat(pgid).tty != source.tty:
        raise ValueError('foreground process does not belong to the pane terminal')
    argv = procinfo.argv(pgid)
    if not argv:
        raise ValueError('foreground argv is unavailable')
    cwd = procinfo.cwd(pgid)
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
