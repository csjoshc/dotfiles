"""Private real tmux/Git/Treehouse fixture for the shared native desktop journey.

Setup, observation and owned cleanup use CLIs. Actions under test are exclusively
native input from run.ps1; this module never selects, splits or types on
behalf of a scenario. Nothing is installed into the user's HOME.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from fixtures.image import create_image
from fixtures.receipts import write_receipt

ROOT = Path(__file__).resolve().parents[4]


def command(argv, *, cwd=None, env=None):
    return subprocess.check_output(argv, cwd=cwd, env=env, text=True, timeout=30).strip()


def setup(directory, nonce):
    root = Path(tempfile.mkdtemp(prefix=f'bootstrap-ui-{nonce}-'))
    repo, home = root / 'source', root / 'home'
    repo.mkdir()
    command(['git', 'init', '-q', '-b', 'ui-source', str(repo)])
    command(['git', '-C', str(repo), 'config', 'core.hooksPath', '/dev/null'])
    (repo / 'tracked.txt').write_text('committed UI fixture\n')
    command(['git', '-C', str(repo), 'add', 'tracked.txt'])
    command(['git', '-C', str(repo), '-c', 'user.name=UI Acceptance', '-c',
             'user.email=ui@example.invalid', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'])
    (repo / 'private-uncommitted.txt').write_text('must remain in source\n')
    bindir = home / '.local/bin'
    bindir.mkdir(parents=True)
    scripts = {'clone': 'clone.sh', 'fanout': 'fanout.sh',
               'jump-agent': 'jump-agent.py', 'select-pane': 'select-pane.py',
               'quick-select': 'quick-select.py', 'workspace': 'workspace.py',
               'save-scrollback': 'scrollback.py', 'open-file': 'open-file.py'}
    for name, source in scripts.items():
        (bindir / ('bootstrap-' + name)).symlink_to(ROOT / 'wsl' / source)
    treehouse = shutil.which('treehouse') or str(Path.home() / '.local/bin/treehouse')
    if not Path(treehouse).is_file():
        raise ValueError('Real Treehouse is required for macro UI acceptance')
    (bindir / 'treehouse').symlink_to(treehouse)
    fixture = dict(nonce=nonce, root=str(root), repo=str(repo), home=str(home),
                   pool=str(root / 'pool'), socket=str(root / 'tmux.sock'),
                   head=command(['git', '-C', str(repo), 'rev-parse', 'HEAD']),
                   common=command(['git', '-C', str(repo), 'rev-parse', '--path-format=absolute', '--git-common-dir']))
    project = root / ('project-' + nonce)
    project.mkdir()
    fixture['project'] = str(project)
    command(['zoxide', 'add', str(project)], env=environment(fixture))
    write_receipt(directory / 'macro-fixture.json', fixture)
    return fixture


def load(directory, nonce):
    value = json.loads((directory / 'macro-fixture.json').read_text())
    root = Path(value['root']).resolve(strict=True)
    if value['nonce'] != nonce or root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith(f'bootstrap-ui-{nonce}-'):
        raise ValueError('Private macro fixture identity mismatch')
    for key in ('repo', 'home', 'pool', 'socket'):
        if not Path(value[key]).is_relative_to(root):
            raise ValueError('Macro resource outside its private fixture')
    return value


def environment(fixture):
    return dict(os.environ, HOME=fixture['home'], TREEHOUSE_ROOT=fixture['pool'],
                XDG_DATA_HOME=fixture['home'] + '/.local/share',
                PATH=fixture['home'] + '/.local/bin:' + str(Path.home() / '.local/bin') + ':/usr/bin:/bin',
                TERM='xterm-256color')


def tmux(fixture, *argv):
    return command(['tmux', '-S', fixture['socket'], *argv], env=environment(fixture))


def observe(directory, fixture):
    empty: dict[str, Any] = dict(panes=[], all_panes=[], workers=[], exports=[], active=None)
    if not Path(fixture['socket']).exists():
        return empty  # A real typed launch may not have created its server yet.
    clients = tmux(fixture, 'list-clients', '-F', '#{client_name}\t#{session_name}\t#{window_id}\t#{pane_id}').splitlines()
    if not clients:
        return empty
    if len(clients) != 1:
        raise ValueError('Private macro fixture must have exactly one attached client')
    client, session, window, active = clients[0].split('\t')
    fields = ('id', 'window', 'x', 'y', 'w', 'h', 'pid', 'cwd', 'agent', 'mode')
    formats = ('pane_id', 'window_id', 'pane_left', 'pane_top', 'pane_width', 'pane_height',
               'pane_pid', 'pane_current_path', '@bootstrap_agent', 'pane_in_mode')
    lines = tmux(fixture, 'list-panes', '-a', '-F', '\t'.join('#{' + item + '}' for item in formats))
    panes = []
    for line in lines.splitlines():
        row = dict(zip(fields, line.split('\t'), strict=True))
        for key in ('x', 'y', 'w', 'h', 'pid', 'mode'):
            row[key] = int(row[key])
        row['focused'] = row['id'] == active
        panes.append(row)
    receipts = []
    for path in directory.glob('macro-worker-*.json'):
        receipt = json.loads(path.read_text())
        if receipt.get('nonce') == fixture['nonce'] and not receipt.get('stopped_at') and Path('/proc', str(receipt['pid'])).exists():
            receipts.append(receipt)
    exports = [dict(path=str(path), text=path.read_text()) for path in Path(fixture['repo']).glob('.handoff/*.txt')]
    sessions = tmux(fixture, 'list-sessions', '-F', '#{session_id}\t#{session_name}').splitlines()
    return dict(client=client, session=session, sessions=sessions, active=active, window=window,
                panes=[row for row in panes if row['window'] == window], all_panes=panes,
                workers=receipts, exports=exports)


def cleanup(directory, fixture):
    # First stop recorder processes, then stop only this private tmux server.
    (directory / 'STOP').touch()
    time.sleep(.5)
    subprocess.run(['tmux', '-S', fixture['socket'], 'kill-server'], env=environment(fixture),
                   check=False, capture_output=True, timeout=5)
    env = environment(fixture)
    treehouse = str(Path(fixture['home']) / '.local/bin/treehouse')
    records = json.loads(command([treehouse, 'status', '--json'], cwd=fixture['repo'], env=env))
    returned = []
    for record in records:
        if not record.get('lease_id'):
            continue
        if not Path(record['path']).is_relative_to(fixture['pool']) or not record['lease_holder'].startswith('bootstrap-'):
            raise ValueError('Unexpected allocation retained for review')
        result = subprocess.run([treehouse, 'return', record['path'], '--if-lease-id=' + record['lease_id'],
                                 '--if-lease-holder=' + record['lease_holder']], cwd=fixture['repo'],
                                env=env, capture_output=True, text=True, timeout=30)
        returned.append(dict(path=record['path'], lease_id=record['lease_id'], holder=record['lease_holder'],
                             exit=result.returncode, error=result.stderr))
    return dict(returns=returned, source_private=(Path(fixture['repo']) / 'private-uncommitted.txt').exists())


def worker(directory, fixture):
    import select
    import termios
    import tty
    if not os.environ.get('TMUX') or not os.isatty(0):
        raise ValueError('Macro recorder requires its real tmux PTY')
    request = json.loads((directory / 'request.json').read_text(encoding='utf-8-sig'))
    wezterm = request['frontend'] == 'WezTerm'
    value = dict(nonce=fixture['nonce'], pid=os.getpid(), tty=os.ttyname(0), cwd=os.getcwd(),
                 profile=os.environ.get('WEZTERM_WSL_BRIDGE' if wezterm else 'WT_PROFILE_ID'),
                 pane_session=os.environ.get('WEZTERM_PANE' if wezterm else 'WT_SESSION'),
                 pane=os.environ['TMUX_PANE'], argv=sys.argv, data_hex='',
                 head=command(['git', 'rev-parse', 'HEAD']),
                 common=command(['git', 'rev-parse', '--path-format=absolute', '--git-common-dir']),
                 private_uncommitted=Path('private-uncommitted.txt').exists())
    path = directory / f'macro-worker-{os.getpid()}.json'
    previous = termios.tcgetattr(0)
    captured = bytearray()
    handled = ''
    viewer = None
    try:
        tty.setraw(0)
        os.write(1, f'\x1b[2J\x1b[HMACRO_{fixture["nonce"]}\r\n'.encode())
        write_receipt(path, value)
        deadline = time.monotonic() + 480
        while time.monotonic() < deadline and not (directory / 'STOP').exists():
            if viewer is not None:
                if viewer.poll() is None:
                    time.sleep(.1)
                    continue  # Only the foreground viewer may consume native keys.
                value['image']['returncode'] = viewer.returncode
                viewer = None
                tty.setraw(0)
                write_receipt(path, value)
            request = directory / f'macro-worker-{os.getpid()}.request'
            action = request.read_text(encoding='utf-8-sig').strip() if request.exists() else ''
            if action and action != handled:
                if action in {'waiting', 'done', 'processing', 'idle', 'error', 'clear'}:
                    subprocess.run(['bash', str(ROOT / 'wsl/notify.sh'), action], check=True,
                                   env=dict(os.environ, BOOTSTRAP_AGENT_NAME='UI-agent'), timeout=15)
                elif action == 'transcript':
                    os.write(1, f'\r\nTRACE_{fixture["nonce"]} literal $value;[x]\r\n'.encode())
                elif action == 'tokens':
                    os.write(1, f'\x1b[2J\x1b[HUI_TOKEN_{fixture["nonce"]}.txt\r\n'.encode())
                elif action == 'image':
                    image, digest = create_image(directory)
                    termios.tcsetattr(0, termios.TCSANOW, previous)
                    viewer = subprocess.Popen([sys.executable, str(ROOT / 'wsl/inline-image.py'),
                                               '--watch', str(image)])
                    value['image'] = dict(pid=viewer.pid, sha256=digest, mode='watch',
                                          encoder=shutil.which('chafa'),
                                          encoder_version=command(['chafa', '--version']).splitlines()[0],
                                          size=list(os.get_terminal_size(1)))
                else:
                    raise ValueError('Unknown macro recorder request')
                handled = value['action'] = action
                write_receipt(path, value)
                if viewer is not None:
                    continue
            if select.select([0], [], [], .1)[0]:
                block = os.read(0, 4096)
                if not block:
                    break
                captured.extend(block)
                value['data_hex'] = captured.hex()
                write_receipt(path, value)
    finally:
        if viewer is not None and viewer.poll() is None:
            viewer.terminate()
            viewer.wait(timeout=20)
        value['stopped_at'] = time.time()
        write_receipt(path, value)
        termios.tcsetattr(0, termios.TCSANOW, previous)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('operation', choices=('setup', 'start', 'observe', 'cleanup', 'worker'))
    parser.add_argument('directory', type=Path)
    parser.add_argument('nonce')
    args = parser.parse_args()
    if not args.nonce.isalnum():
        raise ValueError('Invalid run nonce')
    run = args.directory.resolve(strict=True)
    if args.operation == 'setup':
        print(json.dumps(setup(run, args.nonce)))
    else:
        fixture = load(run, args.nonce)
        if args.operation == 'start':
            env = environment(fixture)
            argv = ['tmux', '-S', fixture['socket'], '-f', str(ROOT / 'wsl/tmux.conf'),
                    'new-session', '-s', 'parity', '-c', fixture['repo'],
                    sys.executable, str(Path(__file__).resolve()), 'worker', str(run), args.nonce]
            os.execvpe('tmux', argv, env)
        elif args.operation == 'worker':
            worker(run, fixture)
        else:
            print(json.dumps(observe(run, fixture) if args.operation == 'observe' else cleanup(run, fixture)))
