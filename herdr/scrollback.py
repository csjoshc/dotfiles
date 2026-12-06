#!/usr/bin/env python3
"""Export the current tmux pane history into repo/.agent-local/handoff (or ~/.agent-local/handoff)."""
import os
import re
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
from herdr_backend import Client, active, copy_text


def git(cwd, *args):
    return subprocess.check_output(['git', '-C', str(cwd), *args], stderr=subprocess.DEVNULL,
                                   text=True).strip()


def save():
    pane = os.environ.get('TMUX_PANE', '')
    herdr = active(os.environ)
    if herdr:
        client = Client()
        current = client.current()
        cwd = current.get('foreground_cwd') or current['cwd']
        history = client.history(current['pane_id']).encode('utf-8')
    else:
        if not os.environ.get('TMUX') or not re.fullmatch(r'%\d+', pane):
            raise ValueError('run inside a tmux or Herdr pane')
        cwd = subprocess.check_output(['tmux', 'display-message', '-p', '-t', pane,
                                        '#{pane_current_path}'], text=True).strip()
        history = subprocess.check_output(['tmux', 'capture-pane', '-p', '-S', '-', '-t', pane])
    name = export(cwd, history)
    # Update tmux's buffer and request OSC 52 clipboard delivery to an attached client.
    if herdr:
        try:
            copy_text(name)
        except (OSError, ValueError, subprocess.SubprocessError):
            print('scrollback saved at ' + name + '; clipboard delivery failed', file=sys.stderr)
    else:
        subprocess.run(['tmux', 'set-buffer', '-w', name], check=False, capture_output=True)
        subprocess.run(['tmux', 'display-message', '-l', '-d', '8000', '-t', pane, 'Saved scrollback: ' + name],
                       check=False, capture_output=True)
    return name


def export(cwd: str, history: bytes) -> str:
    """Write history into the handoff directory of cwd's repository, or of home outside one; its path."""
    try:
        root = Path(git(cwd, 'rev-parse', '--show-toplevel'))
    except subprocess.CalledProcessError:
        root = Path.home()
    else:
        ignored = subprocess.run(['git', '-C', str(root), 'check-ignore', '-q', '.agent-local/handoff/probe'],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if ignored.returncode not in (0, 1):
            raise ValueError('cannot check the local handoff ignore rule')
        exclude = Path(git(cwd, 'rev-parse', '--path-format=absolute', '--git-path', 'info/exclude'))
        local_rules = exclude.read_text().splitlines() if exclude.exists() else []
        if ignored.returncode == 1 or not any(rule in {'.agent-local/handoff/', '/.agent-local/handoff/'} for rule in local_rules):
            exclude.parent.mkdir(parents=True, exist_ok=True)
            with exclude.open('a') as stream:
                stream.write('\n.agent-local/handoff/\n')
    directory = root / '.agent-local' / 'handoff'
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%SZ-')
    fd, name = tempfile.mkstemp(prefix='scrollback-' + stamp, suffix='.txt', dir=directory)
    with os.fdopen(fd, 'wb') as stream:
        stream.write(history.rstrip(b'\r\n') + b'\n')
    return name


if __name__ == '__main__':
    try:
        print(save())
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'scrollback: {error}', file=sys.stderr)
        sys.exit(1)
