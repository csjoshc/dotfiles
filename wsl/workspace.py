#!/usr/bin/env python3
"""Switch the originating tmux client to a session or a zoxide project."""
import hashlib
import json
import re
import shlex
import subprocess
import sys
import tempfile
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


def pick(client, pane):
    """The chosen (kind, target), or None when the picker is cancelled."""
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
    return choices[selected]


def switch(client, pane, chosen):
    """Switches the client to a chosen (kind, target), reusing a project's session."""
    validate_client(client, pane)
    kind, target = chosen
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


def popup(client, pane):
    """Picks in a popup, then switches the client once the popup has closed.

    Switching from inside the popup changed the session while the popup was still open,
    and the next ^B W went to that popup instead of the key binding (issue #961).
    """
    validate_client(client, pane)
    with tempfile.NamedTemporaryFile(prefix='bootstrap-workspace-', suffix='.json', delete=False) as record:
        pass
    try:
        command = shlex.join(['python3', str(Path(__file__).resolve()), '--pick', client, pane, record.name])
        subprocess.run(['tmux', 'display-popup', '-c', client, '-t', pane, '-E',
                        '-w', '80%', '-h', '70%', command], check=True)
        picked = Path(record.name).read_text()
    finally:
        Path(record.name).unlink(missing_ok=True)
    if picked:
        switch(client, pane, json.loads(picked))


if __name__ == '__main__':
    try:
        if len(sys.argv) == 5 and sys.argv[1] == '--pick':
            chosen = pick(*sys.argv[2:4])
            Path(sys.argv[4]).write_text('' if chosen is None else json.dumps(chosen))
        elif len(sys.argv) == 4 and sys.argv[1] == '--popup':
            popup(*sys.argv[2:])
        elif len(sys.argv) == 3:
            chosen = pick(*sys.argv[1:])
            if chosen is not None:
                switch(sys.argv[1], sys.argv[2], chosen)
        else:
            raise ValueError('usage: python3 bootstrap-workspace [--popup] <client> <pane>')
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f'workspace: {error}', file=sys.stderr)
        sys.exit(1)
