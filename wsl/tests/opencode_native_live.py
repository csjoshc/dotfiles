# live: linux-only (reads /proc through the WSL terminal target)
"""Installed offline OpenCode service events reach only the session's native PTY."""
import fcntl
import json
import os
import pty
import shutil
import socket
import struct
import subprocess
import termios
import time
import unittest
from typing import TYPE_CHECKING, cast

import test_terminal_target as owners

if TYPE_CHECKING:
    from pathlib import Path


class OpenCodeNative(unittest.TestCase):
    setUp = owners.TerminalTargetTests.setUp
    shell = owners.TerminalTargetTests.shell
    read = owners.TerminalTargetTests.read
    # Set by the borrowed TerminalTargetTests.setUp.
    root: 'Path'
    masters: dict[int, int]

    def test_real_form_events_follow_native_session_ownership_after_resume(self):
        self.check_routing()

    def test_interactive_client_forwards_native_ownership_without_api_injection(self):
        self.check_routing(interactive=True)

    def check_routing(self, interactive=False):
        binary = cast(str, shutil.which('opencode'))
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        stale, _, stale_token = self.shell()
        target, _, token = self.shell()
        resumed, _, resumed_token = self.shell()
        for process in (stale, target, resumed):
            self.read(self.masters[process.pid])
        home = self.root / 'service-home'
        plugin = home / '.config/opencode/plugins/bootstrap-notify.js'
        plugin.parent.mkdir(parents=True)
        plugin.symlink_to(owners.ROOT / 'wsl/opencode/bootstrap-notify.js')
        env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        env.update(HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                   XDG_DATA_HOME=str(home / '.local/share'), XDG_STATE_HOME=str(home / '.local/state'),
                   XDG_CACHE_HOME=str(home / '.cache'), TMUX='', TMUX_PANE='',
                   WT_SESSION='native-test', BOOTSTRAP_TERMINAL_TARGET=stale_token,
                   BOOTSTRAP_NOTIFY_BIN=str(owners.ROOT / 'wsl/notify.sh'))
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            port = probe.getsockname()[1]
        with (self.root / 'service.log').open('w+') as log:
            server = subprocess.Popen([binary, 'serve', '--service', '--hostname', '127.0.0.1', '--port', str(port)],
                                      cwd=self.root, env=env, stdout=log, stderr=log)
            try:
                def api(operation, body=None, session=None):
                    args = [binary, 'api', operation, '--param', f'location[directory]={self.root}']
                    if session:
                        args += ['--param', f'sessionID={session}']
                    if body is not None:
                        args += ['-d', json.dumps(body)]
                    reply = subprocess.run(args, cwd=self.root, env=env, capture_output=True, text=True, timeout=5)
                    self.assertEqual(reply.returncode, 0, reply.stderr)
                    return json.loads(reply.stdout)['data'] if reply.stdout.strip() else None
                deadline = time.monotonic() + 15
                while time.monotonic() < deadline:
                    self.assertIsNone(server.poll(), 'private OpenCode service exited')
                    if (home / '.local/state/opencode/service.json').exists():
                        entries = api('plugin.list')
                        if any(entry['id'] == 'bootstrap-terminal-notify' and
                               entry['state']['status'] == 'active' for entry in entries):
                            break
                    time.sleep(.1)
                else:
                    self.fail('private service did not activate the plugin')
                session = api('session.create', {'location': {'directory': str(self.root)}})['id']
                api('session.update', {'title': 'Native café task'}, session)
                for process, identity in ((target, token), (resumed, resumed_token)):
                    variables = {
                        'TMUX': '', 'TMUX_PANE': '', 'WT_SESSION': 'native-test',
                        'BOOTSTRAP_TERMINAL_TARGET': identity, 'PATH': env['PATH'], 'HOME': str(home)}
                    client = None
                    if interactive:
                        master, slave = pty.openpty()
                        self.addCleanup(os.close, master)
                        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 44, 160, 0, 0))
                        client = subprocess.Popen([binary, '--session', session],
                            cwd=self.root, env=dict(env, **variables, TERM='xterm-256color'),
                            stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
                        os.close(slave)
                        def close_client(client=client):
                            if client.poll() is None:
                                client.terminate()
                            try:
                                client.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                client.kill()
                                client.wait(timeout=5)
                        self.addCleanup(close_client)
                        deadline = time.monotonic() + 15
                        client_output = b''
                        while time.monotonic() < deadline:
                            client_output += self.read(master)
                            self.assertIsNone(client.poll(), 'private interactive OpenCode exited: ' +
                                              repr(client_output[-3000:]))
                            shell = api('shell.create', {'command': 'printf "%s\\n" "$BOOTSTRAP_TERMINAL_TARGET"',
                                'metadata': {'sessionID': session}})
                            time.sleep(.2)
                            reply = subprocess.run([binary, 'api', 'shell.output', '--param',
                                f'location[directory]={self.root}', '--param', f'id={shell["id"]}'],
                                cwd=self.root, env=env, capture_output=True, text=True, timeout=5)
                            self.assertEqual(reply.returncode, 0, reply.stderr)
                            if json.loads(reply.stdout)['data'].get('output', '').strip() == identity:
                                break
                        else:
                            self.fail('interactive client did not forward native ownership within 15 seconds')
                    else:
                        api('session.environment', {'variables': variables}, session)
                    api('session.form.create', {'title': 'Offline native routing',
                        'fields': [{'key': 'answer', 'type': 'string'}]}, session)
                    output = b''
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        output += self.read(self.masters[process.pid])
                        if b'\x1b]9;4;4;100\x07' in output:
                            break
                    self.assertIn('[waiting] OpenCode · '.encode(), output)
                    self.assertIn(' · Native café task'.encode(), output)
                    self.assertIn(b'\x1b]9;4;4;100\x07', output)
                    for other in (stale, target, resumed):
                        if other is not process:
                            self.assertEqual(self.read(self.masters[other.pid]), b'')
                    if client is not None:
                        close_client()
                for overrides in ({'BOOTSTRAP_TERMINAL_TARGET': ''},
                                  {'TMUX': '/tmp/invalid,1,0'},
                                  {'WT_SESSION': 'wrong-session'}):
                    variables = {'TMUX': '', 'TMUX_PANE': '', 'WT_SESSION': 'native-test',
                                 'BOOTSTRAP_TERMINAL_TARGET': token, 'PATH': env['PATH'], 'HOME': str(home)}
                    variables.update(overrides)
                    api('session.environment', {'variables': variables}, session)
                    api('session.form.create', {'title': 'Unowned routing must stay silent',
                        'fields': [{'key': 'answer', 'type': 'string'}]}, session)
                    time.sleep(.8)
                    for process in (stale, target, resumed):
                        self.assertEqual(self.read(self.masters[process.pid]), b'')
            finally:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
