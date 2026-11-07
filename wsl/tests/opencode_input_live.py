# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Installed OpenCode composer through a private attached tmux PTY.

No credentials or model inference; Enter controls hit a rejecting localhost provider.
Windows physical input remains a human gate.
"""
import fcntl
import http.server
import json
import os
import pty
import select
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class OpenCodeInput(unittest.TestCase):
    requests: list[tuple[str, str]]
    submitted: list[str]

    def launch_arguments(self):
        return ['--standalone', str(self.root)]

    def composer_ready(self, screen):
        return 'Ask anything' in screen and 'Offline fixture' in screen

    def setUp(self):
        binary = shutil.which('opencode')
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap opencode input ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        home = self.root / 'home'
        self.record = self.root / 'events.jsonl'
        plugin = home / '.config/opencode/plugins/input-proof.js'
        plugin.parent.mkdir(parents=True)
        self.requests = []
        requests = self.requests
        self.submitted = []
        submitted = self.submitted

        class RejectInference(http.server.BaseHTTPRequestHandler):
            def handle_request(self):
                requests.append((self.command, self.path))
                if self.command == 'POST':
                    body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                    for message in body.get('messages', []):
                        if message.get('role') == 'user':
                            content = message.get('content')
                            if isinstance(content, str):
                                submitted.append(content)
                            else:
                                submitted.extend(part['text'] for part in content or []
                                                 if part.get('type') == 'text')
                self.send_response(503)
                self.end_headers()

            do_GET = handle_request
            do_POST = handle_request

            def log_message(self, *_args):
                pass

        provider = http.server.ThreadingHTTPServer(('127.0.0.1', 0), RejectInference)
        provider.daemon_threads = True
        self.addCleanup(provider.server_close)
        self.addCleanup(provider.shutdown)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        # Documented provider allowlist and local custom-provider config.
        # https://opencode.ai/docs/config/#enabled-providers
        # https://opencode.ai/docs/providers/#custom-provider
        (plugin.parent.parent / 'opencode.json').write_text(json.dumps({
            'enabled_providers': ['bootstrap-offline'], 'model': 'bootstrap-offline/fixture',
            'autoupdate': False, 'provider': {'bootstrap-offline': {
                'npm': '@ai-sdk/openai-compatible', 'name': 'Bootstrap offline',
                'options': {'baseURL': f'http://127.0.0.1:{provider.server_port}/v1'},
                'models': {'fixture': {'name': 'Offline fixture',
                                       'limit': {'context': 8192, 'output': 512}}}}}}))
        plugin.write_text('import {appendFileSync} from "node:fs";\n'
                          'export default {id:"input-proof",setup(ctx){\n'
                          f'const report=x=>appendFileSync({json.dumps(str(self.record))},JSON.stringify(x)+"\\n");\n'
                          'report("ready"); const stop=new AbortController();\n'
                          '(async()=>{for await(const e of ctx.event.subscribe({signal:stop.signal}))'
                          '{report(e.type)}})().catch(()=>{});\n'
                          'return ()=>stop.abort(); }};\n')
        self.env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        self.env.update(HOME=str(home), TERM='xterm-256color',
                        XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                        XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                        GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
        self.socket = str(self.root / 'tmux.sock')
        self.tmux('-f', str(ROOT / 'wsl/tmux.conf'), 'new-session', '-d', '-s', 'input',
                  '-x', '160', '-y', '60', '-c', str(self.root),
                  binary, *self.launch_arguments())
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.pane = self.tmux('display-message', '-p', '#{pane_id}').stdout.strip()
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1600, 960))
        self.client = subprocess.Popen(['tmux', '-S', self.socket, 'attach-session', '-t', 'input'],
                                       env=self.env, stdin=slave, stdout=slave, stderr=slave,
                                       start_new_session=True)
        os.close(slave)
        self.addCleanup(self.close_client)
        self.wait(lambda screen: self.record.exists() and 'ready' in self.record.read_text()
                  and self.composer_ready(screen),
                  'private composer readiness')
        self.pump(.3)

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', self.socket, *args], env=self.env,
                              capture_output=True, text=True, check=check, timeout=5)

    def close_client(self):
        if self.client.poll() is None:
            os.killpg(self.client.pid, signal.SIGTERM)
            try:
                self.client.wait(timeout=3)
            except subprocess.TimeoutExpired:
                os.killpg(self.client.pid, signal.SIGKILL)
                self.client.wait(timeout=3)

    def pump(self, duration=.05):
        deadline = time.monotonic() + duration
        while time.monotonic() < deadline:
            if select.select([self.master], [], [], .02)[0]:
                os.read(self.master, 65536)

    def wait(self, condition, description):
        deadline, screen = time.monotonic() + 15, ''
        while time.monotonic() < deadline:
            self.pump()
            screen = self.tmux('capture-pane', '-p', '-t', self.pane, check=False).stdout
            if condition(screen):
                return screen
        self.fail(description + ': ' + screen[-3000:])

    def test_word_back_bytes_move_the_installed_composer_cursor_through_tmux(self):
        self.check_edit('WordBack')

    def test_word_forward_bytes_move_the_installed_composer_cursor_through_tmux(self):
        self.check_edit('WordForward')

    def test_word_delete_bytes_edit_the_installed_composer_through_tmux(self):
        self.check_edit('WordDelete')

    def test_delete_line_bytes_edit_the_installed_composer_through_tmux(self):
        self.check_edit('DeleteLine')

    def test_shift_enter_inserts_a_newline_without_submitting_through_tmux(self):
        self.check_edit('NewlineOMP')

    def test_bracketed_unicode_paste_retains_multiple_lines_through_tmux(self):
        self.check_edit('BracketedPaste')

    def check_edit(self, action):
        manifest = json.loads((ROOT / 'windows/terminal.json').read_text())
        binding = (next(item for item in manifest['bindings'] if item['id'] == 'Bootstrap.' + action)
                   if action != 'BracketedPaste' else None)
        chord, expected = {'WordBack': ('ctrl+left', 'one Ytwo'),
                           # OpenCode's native forward action stops at the next
                           # word start, unlike Codex's end-of-word boundary.
                           'WordForward': ('ctrl+right', 'one Ytwo'),
                           'WordDelete': ('ctrl+backspace', 'one Y'),
                           'DeleteLine': ('alt+backspace', 'Y'),
                           'NewlineOMP': ('shift+enter', 'one two\nY'),
                           'BracketedPaste': (None, 'one twoα β\nγY')}[action]
        if binding:
            self.assertEqual(binding['keys'], chord)
            self.assertEqual(binding['command']['action'], 'sendInput')
        os.write(self.master, b'one two')
        self.wait(lambda screen: 'one two' in screen, 'initial draft')
        if action == 'WordForward':
            os.write(self.master, b'\x01')  # Fixture setup: cursor to line start.
        payload = (binding['command']['input'].encode() if binding else
                   b'\x1b[200~' + 'α β\nγ'.encode() + b'\x1b[201~')
        if action == 'BracketedPaste':
            os.write(self.master, payload)
            # OpenCode inserts paste asynchronously. Retention acceptance waits
            # for completion; immediate-following-key reordering is separate.
            self.wait(lambda screen: 'one twoα β' in screen and 'γ' in screen,
                      'completed multiline paste')
            os.write(self.master, b'Y')
        else:
            os.write(self.master, payload + b'Y')
        self.wait(lambda screen: all(line in screen for line in expected.splitlines()), action + ' edit')
        self.pump(.2)
        events = [json.loads(line) for line in self.record.read_text().splitlines()]
        self.assertNotIn('session.execution.started', events)
        self.assertFalse(any(method == 'POST' for method, _path in self.requests), self.requests)
        self.assertFalse((Path(self.env['XDG_STATE_HOME']) / 'opencode/service.json').exists())
        # Positive Enter control proves the monitor sees actual submission and
        # verifies the native editor buffer, without invoking any real model.
        os.write(self.master, b'\r')
        self.wait(lambda _screen: bool(self.submitted), 'local submission control')
        self.assertIn(expected, self.submitted)
        events = [json.loads(line) for line in self.record.read_text().splitlines()]
        self.assertIn('session.execution.started', events)


if __name__ == '__main__':
    unittest.main()
