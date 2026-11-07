# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Installed Codex fork/clone acceptance in private stores; no model turn.

Native capability and scoped macro tests; physical input remains unverified.
Protocol fields come from the installed app-server's generated JSON schema.
"""
import fcntl
import http.server
import json
import os
import pty
import re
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
from typing import Any, cast


class CodexFork(unittest.TestCase):
    requests: list[tuple[str, str]]
    # A Popen while the app-server runs, None once stopped.
    proc: Any

    def setUp(self):
        binary = shutil.which('codex')
        self.assertIsNotNone(binary, 'run through configured Linux zsh')
        self.binary = cast(str, binary)
        tmp = tempfile.TemporaryDirectory(prefix='bootstrap codex fork ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'private home'
        self.store = self.home / '.codex'
        self.store.mkdir(parents=True)
        self.env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        self.env.update(HOME=str(self.home), CODEX_HOME=str(self.store), TERM='xterm-256color',
                        XDG_CONFIG_HOME=str(self.home / '.config'),
                        XDG_DATA_HOME=str(self.home / '.local/share'),
                        XDG_STATE_HOME=str(self.home / '.local/state'),
                        XDG_CACHE_HOME=str(self.home / '.cache'),
                        GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')
        self.requests = []
        requests = self.requests

        class NoInference(http.server.BaseHTTPRequestHandler):
            def handle_request(self):
                requests.append((self.command, self.path))
                self.send_response(503)
                self.end_headers()

            do_GET = handle_request
            do_POST = handle_request

            def log_message(self, *_args):
                pass

        self.http = http.server.ThreadingHTTPServer(('127.0.0.1', 0), NoInference)
        self.http.daemon_threads = True
        self.addCleanup(self.http.server_close)
        self.addCleanup(self.http.shutdown)
        threading.Thread(target=self.http.serve_forever, daemon=True).start()
        # Official custom-provider configuration; no API key or personal auth.
        # https://learn.chatgpt.com/docs/config-file/config-reference
        (self.store / 'config.toml').write_text('''check_for_update_on_startup = false
model = "gpt-5.2"
model_provider = "bootstrap-offline"
[model_providers.bootstrap-offline]
name = "Bootstrap offline fixture"
base_url = "http://127.0.0.1:''' + str(self.http.server_port) + '''/v1"
wire_api = "responses"
requires_openai_auth = false
[tui]
resume_cwd = "current"
''')
        self.source, self.lease = self.root / 'source repo', self.root / 'other worktree'
        self.git('init', '-q', str(self.source))
        self.git('-C', str(self.source), '-c', 'user.name=Test', '-c',
                 'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty')
        self.git('-C', str(self.source), 'worktree', 'add', '-qb', 'other', str(self.lease))
        self.log = (self.root / 'server.log').open('w+')
        self.addCleanup(self.log.close)
        self.proc, self.methods = None, []
        self.addCleanup(self.stop)
        self.start_server()

    def start_server(self):
        self.proc = subprocess.Popen([self.binary, '--no-daemon', 'app-server', '--listen', 'stdio://'],
                                     env=self.env, cwd=self.root, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=self.log, start_new_session=True)
        self.pending, self.sequence = b'', 0
        self.rpc('initialize', {'clientInfo': {'name': 'bootstrap_fork_acceptance', 'version': '1.0.0'},
                                'capabilities': {'experimentalApi': True}})
        self.send({'method': 'initialized', 'params': {}})

    def git(self, *args):
        return subprocess.check_output(['git', *args], env=self.env, text=True).strip()

    def stop(self):
        if self.proc is None:
            return
        if self.proc.poll() is None:
            os.killpg(self.proc.pid, signal.SIGTERM)
        try:
            self.proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            os.killpg(self.proc.pid, signal.SIGKILL)
            self.proc.communicate(timeout=5)

    def send(self, value):
        self.proc.stdin.write(json.dumps(value).encode() + b'\n')
        self.proc.stdin.flush()

    def rpc(self, method, params):
        self.sequence += 1
        identifier = self.sequence
        self.methods.append(method)
        self.send({'id': identifier, 'method': method, 'params': params})
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            while b'\n' in self.pending:
                line, self.pending = self.pending.split(b'\n', 1)
                response = json.loads(line)
                if response.get('id') == identifier:
                    self.assertNotIn('error', response, response)
                    return response['result']
            self.assertIsNone(self.proc.poll(), 'private app-server exited')
            if select.select([self.proc.stdout], [], [], .1)[0]:
                self.pending += os.read(self.proc.stdout.fileno(), 65536)
        self.log.flush()
        self.log.seek(0)
        self.fail('private Codex RPC timed out: ' + self.log.read()[-1600:])

    def test_native_fork_creates_a_distinct_thread_in_the_requested_worktree(self):
        self.check_native_fork()

    def test_native_fork_preserves_api_injected_stored_history_and_parent_bytes(self):
        self.check_native_fork(history=True)

    def check_native_fork(self, history=False):
        source = self.rpc('thread/start', {'cwd': str(self.source), 'historyMode': 'legacy',
                                         'sandbox': 'read-only', 'approvalPolicy': 'untrusted'})['thread']
        self.rpc('thread/name/set', {'threadId': source['id'], 'name': 'Offline fork source'})
        source_path = Path(source['path'])
        self.assertTrue(source_path.is_relative_to(self.store))
        self.assertTrue(source_path.is_file(), 'explicit naming must materialize the private session')
        expected = ['Offline user history Ω\nsecond line', 'Offline fixture acknowledgement']
        if history:
            self.rpc('thread/inject_items', {'threadId': source['id'], 'items': [
                {'type': 'message', 'role': role, 'content': [{'type': kind, 'text': text}]}
                for role, kind, text in [('user', 'input_text', expected[0]),
                                         ('assistant', 'output_text', expected[1])]]})
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                try:
                    if all(text in self.history_texts(source_path) for text in expected):
                        break
                except json.JSONDecodeError:
                    pass  # The native append writer may still be flushing.
                time.sleep(.02)
            self.assertTrue(all(text in self.history_texts(source_path) for text in expected),
                            'native injected history must actually be persisted')
        source_bytes = source_path.read_bytes()
        child = self.rpc('thread/fork', {'threadId': source['id'], 'cwd': str(self.lease),
                                       'excludeTurns': True})['thread']
        self.assertNotEqual(child['id'], source['id'])
        self.assertEqual(child['forkedFromId'], source['id'])
        self.assertEqual(child['cwd'], str(self.lease))
        child_path = Path(child['path'])
        self.assertNotEqual(child_path, source_path)
        self.assertTrue(child_path.is_file())
        if history:
            self.assertTrue(all(text in self.history_texts(child_path) for text in expected),
                            'actual native fork must retain the injected message texts')
        original = self.rpc('thread/read', {'threadId': source['id']})['thread']
        self.assertEqual(original['cwd'], str(self.source))
        self.assertEqual(original['id'], source['id'])
        self.assertEqual(source_path.read_bytes(), source_bytes)
        self.assertEqual(original['name'], 'Offline fork source')
        self.assertNotIn('turn/start', self.methods)
        self.assertFalse(any('responses' in path for _method, path in self.requests), self.requests)

    @staticmethod
    def history_texts(path):
        result: list[str] = []
        for line in path.read_text().splitlines():
            record = json.loads(line)
            if record.get('type') == 'response_item':
                result.extend(part['text'] for part in record['payload'].get('content', [])
                              if 'text' in part)
        return result

    def test_native_cli_fork_uses_current_worktree_without_reopening_the_parent(self):
        self.check_cli_fork('current')

    def test_explicit_cli_directory_wins_over_the_saved_session_cwd_policy(self):
        self.check_cli_fork('session')

    def test_without_explicit_directory_session_policy_reopens_the_original_worktree(self):
        self.check_cli_fork('session', explicit_directory=False)

    def test_bootstrap_clone_pins_the_logical_fork_workspace_to_its_actual_lease(self):
        self.check_cli_fork('session', explicit_directory=False, macro=True)

    def test_bootstrap_resume_clone_refuses_identity_reuse_before_leasing(self):
        self.check_cli_fork('session', explicit_directory=False, macro=True, mode='resume')

    def test_windows_word_back_bytes_edit_the_installed_composer_through_repo_tmux(self):
        self.check_cli_fork('current', composer_action='WordBack')

    def test_windows_word_forward_bytes_edit_the_installed_composer_through_repo_tmux(self):
        self.check_cli_fork('current', composer_action='WordForward')

    def test_windows_word_delete_bytes_edit_the_installed_composer_through_repo_tmux(self):
        self.check_cli_fork('current', composer_action='WordDelete')

    def test_windows_delete_line_bytes_edit_the_installed_composer_through_repo_tmux(self):
        self.check_cli_fork('current', composer_action='DeleteLine')

    def test_windows_shift_enter_bytes_insert_a_newline_through_repo_tmux(self):
        self.check_cli_fork('current', composer_action='NewlineOMP')

    def test_bracketed_unicode_paste_retains_multiple_lines_through_repo_tmux(self):
        self.check_cli_fork('current', composer_action='BracketedPaste')

    def check_cli_fork(self, policy, explicit_directory=True, macro=False, mode='fork',
                       composer_action=None):
        launch_cwd = self.source if macro else self.lease
        expected_cwd = launch_cwd if explicit_directory or policy == 'current' else self.source
        source = self.rpc('thread/start', {'cwd': str(self.source), 'historyMode': 'legacy',
                                         'sandbox': 'read-only', 'approvalPolicy': 'untrusted'})['thread']
        self.rpc('thread/name/set', {'threadId': source['id'], 'name': 'Offline CLI fork source'})
        source_path = Path(source['path'])
        before = source_path.read_bytes()
        if mode == 'resume':
            # Release only this fixture's initial owner. A second live owner is
            # correctly blocked by Codex's conversation-ownership gate.
            self.stop()
            self.start_server()
        socket = str(self.root / 'cli.sock')

        def tmux(*args, check=True):
            return subprocess.run(['tmux', '-S', socket, *args], env=self.env, check=check,
                                  capture_output=True, text=True, timeout=5)

        config = str(Path(__file__).resolve().parents[1] / 'tmux.conf') if composer_action else '/dev/null'
        tmux('-f', config, 'new-session', '-d', '-s', 'cli', '-x', '160', '-y', '60',
             '-c', str(launch_cwd), shutil.which('codex'), '--no-daemon', '--no-alt-screen',
             '-c', 'tui.resume_cwd=' + json.dumps(policy),
             *(['-C', str(self.lease)] if explicit_directory else []), mode, source['id'])
        self.addCleanup(lambda: tmux('kill-server', check=False))
        pane = tmux('display-message', '-p', '#{pane_id}').stdout.strip()
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1600, 960))
        client = subprocess.Popen(['tmux', '-S', socket, 'attach-session', '-t', 'cli'],
                                  env=self.env, stdin=slave, stdout=slave, stderr=slave,
                                  start_new_session=True)
        os.close(slave)

        def close_client():
            if client.poll() is None:
                os.killpg(client.pid, signal.SIGTERM)
                try:
                    client.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    os.killpg(client.pid, signal.SIGKILL)
                    client.wait(timeout=3)

        self.addCleanup(close_client)
        def identify(target):
            deadline, trusted, screen, status_sent = time.monotonic() + 15, False, '', False
            typed_at, submitted, trust_seen = None, False, None
            while time.monotonic() < deadline:
                while select.select([master], [], [], 0)[0]:
                    os.read(master, 65536)
                screen = tmux('capture-pane', '-p', '-t', target, check=False).stdout
                # Only acknowledge trust for the test-created private repo.
                # No personal configuration, hook trust or auth is copied.
                if (not trusted and 'Trust this folder?' in screen
                        and '1. Trust and continue' in screen and str(self.source) in screen):
                    if trust_seen is None:
                        trust_seen = time.monotonic()
                    if time.monotonic() - trust_seen >= .3:
                        os.write(master, b'\r')
                        trusted = True
                ready = ('Thread forked from' in screen or
                         (mode == 'resume' and 'Trust this folder?' not in screen))
                if not status_sent and ready and 'gpt-5.2' in screen:
                    os.write(master, b'/status')
                    status_sent = True
                    typed_at = time.monotonic()
                if (status_sent and not submitted and '/status' in screen
                        and time.monotonic() - cast(float, typed_at) >= .3):
                    os.write(master, b'\r')
                    submitted = True
                match = re.search(r'Session(?: ID)?:\s*([0-9a-f-]{36})', screen)
                if match:
                    return self.rpc('thread/read', {'threadId': match.group(1)})['thread'], screen
                time.sleep(.1)
            self.fail('private CLI did not create its fork: ' + screen[-2400:])

        child, screen = identify(pane)
        if composer_action:
            manifest = json.loads((Path(__file__).resolve().parents[2] / 'windows/terminal.json').read_text())
            binding = (next(item for item in manifest['bindings'] if item['id'] == 'Bootstrap.' + composer_action)
                       if composer_action != 'BracketedPaste' else None)
            chord, expected = {'WordBack': ('ctrl+left', 'one Ytwo'),
                               'WordForward': ('ctrl+right', 'oneY two'),
                               'WordDelete': ('ctrl+backspace', 'one Y'),
                               'DeleteLine': ('alt+backspace', 'Y'),
                               'NewlineOMP': ('shift+enter', 'one two\nY'),
                               'BracketedPaste': (None, 'one twoα β\nγY')}[composer_action]
            if binding:
                self.assertEqual(binding['keys'], chord)
                self.assertEqual(binding['command']['action'], 'sendInput')

            def wait_draft(expected):
                deadline, draft_screen = time.monotonic() + 5, ''
                while time.monotonic() < deadline:
                    while select.select([master], [], [], 0)[0]:
                        os.read(master, 65536)
                    draft_screen = tmux('capture-pane', '-p', '-t', pane).stdout
                    lines = [line.strip() for line in draft_screen.splitlines()]
                    wanted = expected.splitlines()
                    wanted[0] = '› ' + wanted[0]
                    if any(lines[index:index + len(wanted)] == wanted for index in range(len(lines))):
                        return
                    time.sleep(.05)
                self.fail('composer did not render ' + repr(expected) + ': ' + draft_screen[-2400:])

            os.write(master, b'one two')
            wait_draft('one two')
            # Positive cursor control: without the mapping, typing appends.
            os.write(master, b'X')
            wait_draft('one twoX')
            os.write(master, b'\x7f')
            wait_draft('one two')
            if composer_action == 'WordForward':
                os.write(master, b'\x01')  # Put the test cursor at the start.
            payload = (binding['command']['input'].encode() if binding else
                       b'\x1b[200~' + 'α β\nγ'.encode() + b'\x1b[201~')
            os.write(master, payload + b'Y')
            wait_draft(expected)
            self.assertEqual(self.history_texts(Path(child['path'])), [])
        if mode == 'resume':
            before = source_path.read_bytes()  # Snapshot the now-owning source CLI.
        if mode == 'fork':
            self.assertNotEqual(child['id'], source['id'])
            self.assertEqual(child['forkedFromId'], source['id'])
        else:
            self.assertEqual(child['id'], source['id'])
        self.assertEqual(child['cwd'], str(expected_cwd))
        probe_env = dict(self.env, TMUX=tmux('display-message', '-p', '#{socket_path},#{pid},0').stdout.strip(),
                         TMUX_PANE=pane)
        captured = subprocess.run(['python3', str(Path(__file__).resolve().parents[1] / 'pane-command.py'), pane],
                                  env=probe_env, check=True, capture_output=True, timeout=5).stdout
        fields = [os.fsdecode(value) for value in captured.split(b'\0') if value]
        # Codex's logical workspace can change without chdir'ing the process.
        # /proc cwd alone therefore cannot establish its agent workspace.
        self.assertEqual(fields[0], str(launch_cwd))
        self.assertIn(str(expected_cwd), screen)
        self.assertIn(mode, fields)
        self.assertIn(source['id'], fields)
        if macro:
            treehouse = shutil.which('treehouse')
            self.assertIsNotNone(treehouse)
            macro_env = dict(probe_env, TREEHOUSE_ROOT=str(self.root / 'pool'))
            child_before = Path(child['path']).read_bytes()
            result = subprocess.run(['bash', str(Path(__file__).resolve().parents[1] / 'clone.sh')],
                                    env=macro_env, cwd=self.root, capture_output=True, text=True, timeout=45)
            if mode == 'resume':
                self.assertNotEqual(result.returncode, 0, 'must not relaunch the same session identity')
                self.assertIn('Codex', result.stderr)
                self.assertIn('resume', result.stderr)
                self.assertFalse((self.root / 'pool').exists(), 'must refuse before acquiring a lease')
                self.assertEqual(tmux('list-panes', '-F', '#{pane_id}').stdout.split(), [pane])
                self.assertEqual(source_path.read_bytes(), before)
                self.assertFalse(any('responses' in path for _method, path in self.requests), self.requests)
                return
            self.assertEqual(result.returncode, 0, result.stderr)
            clone_pane = result.stdout.strip()
            self.assertRegex(clone_pane, r'^%\d+$')
            pool = json.loads(subprocess.check_output([cast(str, treehouse), 'status', '--json'],
                                                     cwd=self.source, env=macro_env, text=True))
            leased = [entry for entry in pool if entry['status'] == 'leased']
            self.assertEqual(len(leased), 1)
            lease = leased[0]['path']
            tmux('select-pane', '-t', clone_pane)
            cloned, _screen = identify(clone_pane)
            self.assertEqual(cloned['cwd'], lease)
            self.assertNotIn(cloned['id'], {child['id'], source['id']})
            self.assertEqual(cloned['forkedFromId'], source['id'])
            self.assertEqual(Path(child['path']).read_bytes(), child_before)
            self.assertEqual(self.rpc('thread/read', {'threadId': child['id']})['thread']['cwd'], str(self.source))
        self.assertEqual(source_path.read_bytes(), before)
        self.assertEqual(self.rpc('thread/read', {'threadId': source['id']})['thread']['cwd'], str(self.source))
        self.assertNotIn('turn/start', self.methods)
        self.assertFalse(any('responses' in path for _method, path in self.requests), self.requests)


if __name__ == '__main__':
    unittest.main()
