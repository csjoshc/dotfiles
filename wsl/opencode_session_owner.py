"""Prove ownership of an explicitly resumed local OpenCode session before cloning.

No fork/move/lease occurs here. Startup argv identifies the requested session;
this does not infer which session an interactive switcher currently displays.
"""
import json
import os
import re
import stat
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "herdr"))
import procinfo
from herdr_backend import Client as HerdrClient
from herdr_backend import active as in_herdr


def source_pane(env):
    if in_herdr(env):
        return env.get('HERDR_ACTIVE_PANE_ID') or env['HERDR_PANE_ID']
    return env.get('TMUX_PANE', '')


def pane_environment(env, pane):
    if in_herdr(env):
        return dict(env, HERDR_ACTIVE_PANE_ID=pane, HERDR_PANE_ID=pane)
    return dict(env, TMUX_PANE=pane)


def process(pid):
    info = procinfo.stat(pid)
    if info.uid != os.getuid():
        raise ValueError('OpenCode process belongs to another user')
    return info


def explicit_session(argv, *, required=True):
    """Parse only verified v2 root/mini forms; do not mistake prompt text for flags."""
    mini = len(argv) > 1 and argv[1] == 'mini'
    index = 2 if mini else 1
    session = None
    directories = 0
    while index < len(argv):
        value = argv[index]
        if value == '--':
            if len(argv) - index - 1 + directories > int(not mini):
                raise ValueError('OpenCode source has unsupported trailing arguments')
            if not required and index + 1 < len(argv) and not Path(argv[index + 1]).is_dir():
                raise ValueError('OpenCode project directory is unavailable')
            break
        if value == '--standalone' and not required:
            index += 1
            continue
        if value in {'--standalone', '--continue', '-c', '--fork', '--server'} or value.startswith('--server='):
            raise ValueError('OpenCode source is not an explicit local shared-service session')
        if value in {'--session', '-s'}:
            index += 1
            if index >= len(argv):
                raise ValueError('OpenCode session argument is incomplete')
            found = argv[index]
        elif value.startswith('--session='):
            found = value.partition('=')[2]
        elif value.startswith('-s') and not value.startswith('--'):
            found = value[2:]
        elif value in {'--prompt', '--log-level', '--model', '-m', '--agent', '--replay-limit'}:
            if not mini and value not in {'--prompt', '--log-level'}:
                raise ValueError('OpenCode root option is unsupported')
            index += 1
            if index >= len(argv):
                raise ValueError('OpenCode option is incomplete')
            index += 1
            continue
        elif value in {'--auto', '--print-logs'} or value.startswith(('--prompt=', '--log-level=')):
            index += 1
            continue
        elif mini and (value in {'--replay', '--no-replay'} or value.startswith(
                ('--model=', '--agent=', '--replay-limit='))):
            index += 1
            continue
        elif value.startswith('-'):
            raise ValueError('OpenCode source option is unsupported')
        else:
            if mini or directories:
                raise ValueError('OpenCode source has unsupported positional arguments')
            if value in {
                    'upgrade', 'update', 'uninstall', 'acp', 'api', 'debug', 'auth', 'mcp', 'plugin',
                    'models', 'stats', 'mini', 'run', 'session', 'service', 'reload', 'pair', 'serve'}:
                raise ValueError('OpenCode source is not a supported TUI')
            if not required and not Path(value).is_dir():
                raise ValueError('OpenCode project directory is unavailable')
            directories += 1
            index += 1
            continue
        if session is not None or not re.fullmatch(r'ses_[A-Za-z0-9]{1,128}', found):
            raise ValueError('OpenCode session argument is invalid or ambiguous')
        session = found
        index += 1
    if session is None and required:
        raise ValueError('OpenCode source has no explicit session')
    return session


def snapshot(binary, pane, env):
    client, identity = None, {}
    if in_herdr(env):
        client = HerdrClient(env)
        current = client.get(pane)
        caller = client.get(source_pane(env))
        if (current['pane_id'], current['terminal_id']) != (caller['pane_id'], caller['terminal_id']):
            raise ValueError('OpenCode source pane does not match the caller')
        identity = dict(server=client.identity, terminal_id=current['terminal_id'])
        pane = current['pane_id']
        pane_pid = client.process_id(pane)
    else:
        if not re.fullmatch(r'%\d+', pane) or env.get('TMUX_PANE') != pane or not env.get('TMUX'):
            raise ValueError('OpenCode source pane does not match the caller')
        pane_pid = int(subprocess.check_output(
            ['tmux', 'display-message', '-p', '-t', pane, '#{pane_pid}'], env=env, text=True, timeout=3))
    shell = process(pane_pid)
    pid = shell.tpgid  # Controlling terminal foreground process group.
    if pid <= 0:
        raise ValueError('OpenCode pane has no foreground process')
    fields = process(pid)
    if fields.tty != shell.tty or int(fields.tty) == 0:
        raise ValueError('OpenCode foreground process has the wrong terminal')
    argv = procinfo.argv(pid)
    if (not argv or Path(argv[0]).name != 'opencode'
            or os.path.realpath(procinfo.executable(pid)) != os.path.realpath(binary)):
        raise ValueError('OpenCode source executable does not match')
    selected = procinfo.environ(pid, {'HOME', 'XDG_STATE_HOME'})
    for key in ('HOME', 'XDG_STATE_HOME'):
        if selected.get(key, '') != env.get(key, ''):
            raise ValueError('OpenCode source uses a different service home')
    if client:
        after = client.get(pane)
        if (after['pane_id'] != pane or after['terminal_id'] != identity['terminal_id']
                or client.process_id(pane) != pane_pid):
            raise ValueError('OpenCode pane changed during snapshot')
    return {**identity, 'pid': pid, 'start': fields.start, 'tty': fields.tty,
            'directory': os.path.realpath(procinfo.cwd(pid)), 'argv': argv, 'pane': pane}


class Service:
    """Connect to an existing verified loopback service; never implicitly start it."""
    def __init__(self, binary, env):
        self.binary, self.env = binary, dict(env)
        self.path = Path(env.get('XDG_STATE_HOME') or Path(env['HOME']) / '.local/state') / 'opencode/service.json'
        metadata = self.path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != os.getuid() or metadata.st_mode & 0o077:
            raise ValueError('OpenCode service discovery is not private')
        self.original = self.path.read_bytes()
        data = json.loads(self.original)
        url = urlsplit(data['url'])
        if (url.scheme != 'http' or url.hostname not in {'127.0.0.1', '::1'} or not url.port
                or url.username or url.password or url.path not in {'', '/'} or url.query or url.fragment):
            raise ValueError('OpenCode service is not a plain loopback endpoint')
        self.url, self.pid, self.identity = data['url'], data['pid'], data['id']
        fields = process(self.pid)
        argv = procinfo.argv(self.pid)
        if (os.path.realpath(procinfo.executable(self.pid)) != os.path.realpath(binary)
                or 'serve' not in argv or '--service' not in argv):
            raise ValueError('OpenCode service executable does not match')
        self.start = fields.start
        # The local service password stays in child environment, never argv/logs.
        self.env.update(OPENCODE_PASSWORD=data['password'], OPENCODE_SERVER_PASSWORD=data['password'])
        self.env['NO_PROXY'] = '127.0.0.1,::1,localhost'

    def check(self):
        if process(self.pid).start != self.start or self.path.read_bytes() != self.original:
            raise ValueError('OpenCode service changed during ownership verification')

    def api(self, operation, body=None, **params):
        self.check()
        args = [self.binary, 'api', '--server', self.url, operation]
        for key, value in params.items():
            args += ['--param', key + '=' + value]
        if body is not None:
            args += ['-d', json.dumps(body)]
        result = subprocess.run(args, env=self.env, capture_output=True, text=True, timeout=4)
        self.check()
        if result.returncode:
            raise ValueError('OpenCode ownership request failed: ' + operation)
        return json.loads(result.stdout)['data'] if result.stdout.strip() else None


def verify(binary, session, pane, env):
    before = snapshot(binary, pane, env)
    if explicit_session(before['argv']) != session:
        raise ValueError('OpenCode session does not match the foreground launch')
    service = Service(binary, env)
    info = service.api('session.get', sessionID=session)
    if info['id'] != session or os.path.realpath(info['location']['directory']) != before['directory']:
        raise ValueError('OpenCode session directory does not match the foreground process')
    if session in service.api('session.active'):
        raise ValueError('OpenCode source session is processing')
    params = {'location[directory]': before['directory']}
    command = ('printf "%s\\n" "$HERDR_SOCKET_PATH" "$HERDR_PANE_ID"' if in_herdr(env)
               else 'printf "%s\\n" "$TMUX" "$TMUX_PANE"')
    receipt = service.api('shell.create', {
        'command': command, 'metadata': {'sessionID': session}}, **params)
    shell = receipt['id']
    try:
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            output = service.api('shell.output', id=shell, **params).get('output', '')
            if output.endswith('\n'):
                break
            time.sleep(.05)
        else:
            raise ValueError('OpenCode source environment receipt timed out')
        values = output.replace('\r\n', '\n').splitlines()
        if in_herdr(env):
            if len(values) != 2 or values[0] != env['HERDR_SOCKET_PATH']:
                raise ValueError('OpenCode session environment belongs to another terminal')
            client = HerdrClient(env)
            receipt_pane = client.get(values[1])
            matches = (client.identity == before['server']
                       and receipt_pane['terminal_id'] == before['terminal_id']
                       and receipt_pane['pane_id'] == before['pane'])
        else:
            matches = values == [env['TMUX'], pane]
        if not matches:
            raise ValueError('OpenCode session environment belongs to another terminal')
    finally:
        service.api('shell.remove', id=shell, **params)
    if snapshot(binary, pane, env) != before:
        raise ValueError('OpenCode foreground process changed during verification')
    return {**before, 'session': session, 'service_pid': service.pid,
            'service_start': service.start, 'service_id': service.identity}


if __name__ == '__main__':
    try:
        print(explicit_session(sys.argv[1:], required=False) or '')
    except (ValueError, IndexError) as error:
        print('clone: ' + str(error), file=sys.stderr)
        sys.exit(1)
