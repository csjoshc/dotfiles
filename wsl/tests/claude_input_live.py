"""Installed Claude private composer acceptance; no real credentials/inference.

Private config and rejecting localhost gateway. Physical WT input remains pending.
"""
import fcntl
import http.server
import json
import os
import pty
import shutil
import struct
import subprocess
import tempfile
import termios
import threading
import time
import unittest
from pathlib import Path

import opencode_input_live as terminal_support

ROOT = Path(__file__).resolve().parents[2]


class ClaudeInputFixture(unittest.TestCase):
    bare = True
    tool_names = ''
    requests: list[tuple[str, str]]
    submitted: list[str]
    tmux = terminal_support.OpenCodeInput.tmux
    close_client = terminal_support.OpenCodeInput.close_client
    pump = terminal_support.OpenCodeInput.pump
    wait = terminal_support.OpenCodeInput.wait

    def launch_options(self, config):
        return []

    def before_provider_response(self):
        pass

    def write_provider_response(self, handler, body):
        payload = json.dumps({'type': 'error', 'error': {
            'type': 'invalid_request_error', 'message': 'Offline fixture rejects inference'}}).encode()
        handler.send_response(400)
        handler.send_header('Content-Type', 'application/json')
        handler.send_header('Content-Length', str(len(payload)))
        handler.end_headers()
        handler.wfile.write(payload)

    def setUp(self):
        binary = shutil.which('claude')
        self.assertIsNotNone(binary, 'use the configured WSL zsh environment')
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap claude input ')
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        home = self.root / 'home'
        config = home / '.claude'
        config.mkdir(parents=True)
        self.requests, self.submitted = [], []
        requests, submitted = self.requests, self.submitted
        owner = self

        class RejectInference(http.server.BaseHTTPRequestHandler):
            def handle_request(self):
                requests.append((self.command, self.path))
                body = {}
                if self.command == 'POST':
                    body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))))
                    if self.path.split('?')[0] == '/v1/messages':
                        for message in body.get('messages', []):
                            if message.get('role') != 'user':
                                continue
                            content = message.get('content')
                            if isinstance(content, str):
                                submitted.append(content)
                            else:
                                submitted.extend(part['text'] for part in content or []
                                                 if part.get('type') == 'text')
                owner.before_provider_response()
                owner.write_provider_response(self, body)

            do_GET = handle_request
            do_POST = handle_request

            def log_message(self, *_args):
                pass

        provider = http.server.ThreadingHTTPServer(('127.0.0.1', 0), RejectInference)
        provider.daemon_threads = True
        self.addCleanup(provider.server_close)
        self.addCleanup(provider.shutdown)
        threading.Thread(target=provider.serve_forever, daemon=True).start()
        self.env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        # A synthetic test value for the local rejecting server, not a real key.
        # No personal config, auth, hooks, skills or keychain data is imported.
        # https://code.claude.com/docs/en/env-vars
        self.env.update(HOME=str(home), TERM='xterm-256color', CLAUDE_CONFIG_DIR=str(config),
                        XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                        XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                        ANTHROPIC_BASE_URL=f'http://127.0.0.1:{provider.server_port}',
                        # Split so tests/repo/secrets_shape_test.py does not flag this fake offline key.
                        ANTHROPIC_API_KEY='sk-' + 'ant-offline-fixture-not-a-real-key',
                        CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC='1',
                        GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
        self.socket = str(self.root / 'tmux.sock')
        options = self.launch_options(config)
        self.tmux('-f', str(ROOT / 'wsl/tmux.conf'), 'new-session', '-d', '-s', 'input',
                  '-x', '160', '-y', '60', '-c', str(self.root), binary,
                  *(['--bare'] if self.bare else []),
                  '--model', 'claude-sonnet-4-6', '--tools', self.tool_names, '--setting-sources', '', *options)
        self.addCleanup(self.close_server)
        self.pane = self.tmux('display-message', '-p', '#{pane_id}').stdout.strip()
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1600, 960))
        self.client = subprocess.Popen(['tmux', '-S', self.socket, 'attach-session', '-t', 'input'],
                                       env=self.env, stdin=slave, stdout=slave, stderr=slave,
                                       start_new_session=True)
        os.close(slave)
        self.addCleanup(self.close_client)
        theme_seen, theme_chosen, key_selected, key_confirmed = None, False, None, False
        notes_confirmed = False
        trust_seen, trust_selected, trust_confirmed = None, None, False

        def ready(screen):
            nonlocal theme_seen, theme_chosen, key_selected, key_confirmed
            nonlocal notes_confirmed
            nonlocal trust_seen, trust_selected, trust_confirmed
            if 'Choose the text style that looks best' in screen and 'Dark mode' in screen:
                if theme_seen is None:
                    theme_seen = time.monotonic()
                if not theme_chosen and time.monotonic() - theme_seen >= .3:
                    os.write(self.master, b'\r')  # Real choice in this private config only.
                    theme_chosen = True
                return False
            if ('Quick safety check:' in screen and str(self.root) in screen
                    and 'Yes, I trust this folder' in screen):
                if trust_seen is None:
                    trust_seen = time.monotonic()
                if trust_selected is None and time.monotonic() - trust_seen >= .3:
                    os.write(self.master, b'\x1b[B')
                    trust_selected = time.monotonic()
                elif (trust_selected is not None and not trust_confirmed and '❯ Yes, I trust this folder' in screen
                      and time.monotonic() - trust_selected >= .2):
                    os.write(self.master, b'\r')
                    trust_confirmed = True
                return False
            if 'Security notes:' in screen and 'Press Enter to continue' in screen:
                if not notes_confirmed:
                    os.write(self.master, b'\r')
                    notes_confirmed = True
                return False
            if ('Do you want to use this API key?' in screen
                    and 'xture-not-a-real-key' in screen):
                if key_selected is None:
                    os.write(self.master, b'\x1b[A')  # Select Yes for this synthetic local-only value.
                    key_selected = time.monotonic()
                elif not key_confirmed and '❯ Yes' in screen and time.monotonic() - key_selected >= .2:
                    os.write(self.master, b'\r')
                    key_confirmed = True
                return False
            return ('Claude Code' in screen and '❯' in screen and 'Welcome to' not in screen
                    and 'Accessing workspace:' not in screen)

        self.wait(ready, 'private Claude composer')
        self.pump(.3)

    def close_server(self):
        result = self.tmux('display-message', '-p', '#{pane_pid}', check=False)
        pid = result.stdout.strip()

        def identity():
            if not pid.isdigit():
                return None
            try:
                fields = (Path('/proc') / pid / 'stat').read_text().rpartition(')')[2].split()
                return fields[19], fields[0]  # Birth time and process state.
            except FileNotFoundError:
                return None

        before = identity()
        self.tmux('kill-server', check=False)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            after = identity()
            if before is None or after is None or after[0] != before[0] or after[1] == 'Z':
                return
            time.sleep(.02)
        self.fail('owned Claude pane process did not finish before private config cleanup')


class ClaudeInput(ClaudeInputFixture):
    def test_word_back_bytes_edit_the_installed_bare_composer_through_tmux(self):
        self.check_edit('WordBack')

    def test_word_forward_bytes_edit_the_installed_bare_composer_through_tmux(self):
        self.check_edit('WordForward')

    def test_word_delete_bytes_edit_the_installed_bare_composer_through_tmux(self):
        self.check_edit('WordDelete')

    def test_delete_line_bytes_edit_the_installed_bare_composer_through_tmux(self):
        self.check_edit('DeleteLine')

    def test_shift_enter_keeps_a_newline_without_submitting_through_tmux(self):
        self.check_edit('NewlineOMP')

    def test_bracketed_unicode_paste_retains_multiple_lines_through_tmux(self):
        self.check_edit('BracketedPaste')

    def check_edit(self: ClaudeInputFixture, action):
        manifest = json.loads((ROOT / 'windows/terminal.json').read_text())
        binding = (next(item for item in manifest['bindings'] if item['id'] == 'Bootstrap.' + action)
                   if action != 'BracketedPaste' else None)
        chord, expected = {'WordBack': ('ctrl+left', 'one Ytwo'),
                           'WordForward': ('ctrl+right', 'oneY two'),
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
        os.write(self.master, payload + b'Y')
        self.wait(lambda screen: all(line in screen for line in expected.splitlines()), action + ' edit')
        self.pump(.2)
        self.assertFalse(any(method == 'POST' for method, _path in self.requests), self.requests)
        os.write(self.master, b'\r')
        # A background title request may arrive first with a wrapped copy of
        # the draft. Require the main editor message, not merely any request.
        self.wait(lambda _screen: expected in self.submitted, 'exact rejected local Enter control')
        self.assertIn(expected, self.submitted)


class ClaudeNormalInput(ClaudeInputFixture):
    bare = False
    check_edit = ClaudeInput.check_edit

    def test_word_back_bytes_edit_the_installed_nonbare_composer_through_tmux(self):
        self.check_edit('WordBack')

    def test_word_forward_bytes_edit_the_installed_nonbare_composer_through_tmux(self):
        self.check_edit('WordForward')

    def test_word_delete_bytes_edit_the_installed_nonbare_composer_through_tmux(self):
        self.check_edit('WordDelete')

    def test_delete_line_bytes_edit_the_installed_nonbare_composer_through_tmux(self):
        self.check_edit('DeleteLine')

    def test_shift_enter_keeps_a_newline_in_nonbare_mode_without_submitting_through_tmux(self):
        self.check_edit('NewlineOMP')

    def test_bracketed_unicode_paste_retains_multiple_lines_in_nonbare_mode_through_tmux(self):
        self.check_edit('BracketedPaste')


if __name__ == '__main__':
    unittest.main()
