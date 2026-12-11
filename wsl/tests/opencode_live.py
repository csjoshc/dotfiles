"""Explicit local OpenCode v2 loader acceptance; no model requests or user HOME writes."""
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[2]


class OpenCodeLoader(unittest.TestCase):
    def test_service_routes_a_real_form_event_to_the_session_pane(self):
        binary = cast(str, shutil.which('opencode'))
        self.assertIsNotNone(binary, 'run from the configured WSL zsh environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap opencode loader ') as scratch:
            root = Path(scratch)
            home = root / 'home'
            plugin = home / '.config/opencode/plugins/bootstrap-notify.js'
            plugin.parent.mkdir(parents=True)
            plugin.symlink_to(ROOT / 'wsl/opencode/bootstrap-notify.js')
            env = dict(os.environ, HOME=str(home), XDG_CONFIG_HOME=str(home / '.config'),
                       XDG_DATA_HOME=str(home / '.local/share'), XDG_STATE_HOME=str(home / '.local/state'),
                       XDG_CACHE_HOME=str(home / '.cache'), TMUX='', TMUX_PANE='')
            tmux_socket = str(root / 'tmux.sock')
            def tmux(*args):
                return subprocess.check_output(['tmux', '-S', tmux_socket, *args], text=True).strip()
            tmux('-f', '/dev/null', 'new-session', '-d', '-s', 'notify', 'sleep 120')
            stale = tmux('display-message', '-p', '#{pane_id}')
            target = tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120')
            tmux_env = tmux('display-message', '-p', '#{socket_path},#{pid},0')
            env.update(TMUX=tmux_env, TMUX_PANE=stale,
                       BOOTSTRAP_NOTIFY_BIN=str(ROOT / 'lib' / 'notify-tmux.sh'))
            env.pop('OPENCODE_PASSWORD', None)
            with socket.socket() as port_probe:
                port_probe.bind(('127.0.0.1', 0))
                port = port_probe.getsockname()[1]
            with (root / 'server.log').open('w+') as log:
                server = subprocess.Popen([binary, 'serve', '--service', '--hostname', '127.0.0.1', '--port', str(port)],
                                          cwd=root, env=env, stdout=log, stderr=log)
                try:
                    deadline = time.monotonic() + 15
                    result = None
                    while time.monotonic() < deadline:
                        self.assertIsNone(server.poll(), 'isolated OpenCode server exited')
                        if not (home / '.local/state/opencode/service.json').exists():
                            time.sleep(.1)
                            continue
                        result = subprocess.run([binary, 'api', 'plugin.list', '--param',
                                                 f'location[directory]={root}'], cwd=root, env=env,
                                                capture_output=True, text=True, timeout=5)
                        if result.returncode == 0:
                            entries = json.loads(result.stdout)['data']
                            match = next((entry for entry in entries if entry['id'] == 'bootstrap-terminal-notify'), None)
                            if match:
                                self.assertEqual(match['state']['status'], 'active')
                                break
                        time.sleep(.2)
                    else:
                        log.flush()
                        log.seek(0)
                        details = '\n'.join(line for line in log.read().splitlines()
                                            if 'password' not in line.lower() and
                                            any(word in line.lower() for word in ('plugin', 'error', 'failed')))
                        self.fail('runtime did not activate the notification plugin within 15 seconds: ' +
                                  (result.stderr if result else '') + details[-2000:])
                    def api(operation, body=None, session=None):
                        args = [binary, 'api', operation, '--param', f'location[directory]={root}']
                        if session:
                            args += ['--param', f'sessionID={session}']
                        if body is not None:
                            args += ['-d', json.dumps(body)]
                        reply = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=5)
                        self.assertEqual(reply.returncode, 0, reply.stderr)
                        return json.loads(reply.stdout) if reply.stdout.strip() else None
                    session = api('session.create', {'location': {'directory': str(root)}})['data']['id']
                    title = 'Repair #[fg=red] café'
                    api('session.update', {'title': title}, session)
                    api('session.environment', {'variables': {'TMUX': tmux_env, 'TMUX_PANE': target,
                                                              'PATH': os.environ['PATH'], 'HOME': str(home)}}, session)
                    api('session.form.create', {'title': 'Offline waiting regression',
                                               'fields': [{'key': 'answer', 'type': 'string'}]}, session)
                    deadline = time.monotonic() + 10
                    while time.monotonic() < deadline:
                        if (tmux('show-options', '-pqv', '-t', target, '@bootstrap_agent') == 'waiting' and
                            tmux('show-options', '-pqv', '-t', target, '@bootstrap_agent_name') == 'OpenCode' and
                            tmux('show-options', '-pqv', '-t', target, '@bootstrap_agent_task') == title.replace('#', '##')):
                            break
                        time.sleep(.1)
                    else:
                        self.fail('real OpenCode form event did not label the session-owned pane with its name/task/state')
                    self.assertEqual(tmux('show-options', '-pqv', '-t', stale, '@bootstrap_agent'), '')
                    self.assertEqual(tmux('show-options', '-pqv', '-t', stale, '@bootstrap_agent_name'), '')
                    self.assertEqual(tmux('show-options', '-pqv', '-t', stale, '@bootstrap_agent_task'), '')
                finally:
                    server.terminate()
                    try:
                        server.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(timeout=5)
                    subprocess.run(['tmux', '-S', tmux_socket, 'kill-server'], capture_output=True)


if __name__ == '__main__':
    unittest.main()
