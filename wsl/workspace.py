#!/usr/bin/env python3
"""Switch the originating tmux client to a session or a zoxide project."""
import hashlib
import re
import shlex
import subprocess
import sys
from pathlib import Path


def tmux(*args):
    return subprocess.check_output(['tmux', *args], text=True).rstrip('\n')


def validate_client(client, pane):
    if not re.fullmatch(r'%\d+', pane):
        raise ValueError('invalid originating pane')
    clients = dict(record.split('\t', 1) for record in tmux(
        'list-clients', '-F', '#{client_name}\t#{pane_id}').splitlines())
    if client not in clients:
        raise ValueError('originating client is no longer attached')
    if clients[client] != pane:
        raise ValueError('originating client changed panes')


def choose(client, pane):
    validate_client(client, pane)
    choices = {}
    for record in tmux('list-sessions', '-F', '#{session_id}\t#{session_name}').splitlines():
        session, name = record.split('\t', 1)
        if re.fullmatch(r'\$\d+', session) and name.isprintable():
            choices[f'Workspace: {name} ({session})'] = ('session', session)
    # Existing sessions remain usable if zoxide is unavailable.
    try:
        projects = subprocess.check_output(['zoxide', 'query', '-l'], text=True)
    except (OSError, subprocess.CalledProcessError):
        projects = ''
    for value in projects.splitlines():
        path = Path(value)
        if value.isprintable() and path.is_absolute() and path.is_dir():
            path = path.resolve()
            choices[f'Project: {path}'] = ('project', str(path))
    result = subprocess.run(['fzf', '--no-multi', '--prompt', 'Workspace> ', '--layout=reverse'],
                            input='\n'.join(choices) + '\n', text=True, stdout=subprocess.PIPE)
    if result.returncode in {1, 130}:
        return
    result.check_returncode()
    selected = result.stdout.removesuffix('\n')
    if selected not in choices:
        raise ValueError('picker returned an unknown workspace')
    validate_client(client, pane)
    kind, target = choices[selected]
    if kind == 'project':
        if not Path(target).is_dir():
            raise ValueError('project directory no longer exists')
        name = 'project-' + hashlib.sha256(target.encode()).hexdigest()[:16]
        sessions = tmux('list-sessions', '-F', '#{session_id}\t#{session_name}').splitlines()
        session = next((row.split('\t')[0] for row in sessions if row.endswith('\t' + name)), None)
        if session is None:
            session = tmux('new-session', '-d', '-s', name, '-c', target, '-P', '-F', '#{session_id}')
            subprocess.run(['tmux', 'set-option', '-t', session, '@bootstrap_project', target], check=True)
        elif tmux('show-options', '-qv', '-t', session, '@bootstrap_project') != target:
            raise ValueError('project session name is already in use by another workspace')
        target = session
    subprocess.run(['tmux', 'switch-client', '-c', client, '-t', target], check=True)


if __name__ == '__main__':
    try:
        if len(sys.argv) == 4 and sys.argv[1] == '--popup':
            client, pane = sys.argv[2:]
            validate_client(client, pane)
            command = shlex.join(['python3', str(Path(__file__).resolve()), client, pane])
            subprocess.run(['tmux', 'display-popup', '-c', client, '-t', pane, '-E',
                            '-w', '80%', '-h', '70%', command], check=True)
        elif len(sys.argv) == 3:
            choose(*sys.argv[1:])
        else:
            raise ValueError('usage: python3 bootstrap-workspace [--popup] <client> <pane>')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'workspace: {error}', file=sys.stderr)
        sys.exit(1)
