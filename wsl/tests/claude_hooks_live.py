"""Installed Claude lifecycle events into actual repo tmux notification hooks.

Private settings/gateway only, no real credentials or model inference.
"""
import json
import os
import shlex
import subprocess
import threading
import time
import unittest
from pathlib import Path

import claude_input_live as support


class ClaudeHookFixture(support.ClaudeInputFixture):
    bare = False

    def initial_settings(self):
        return {}

    def launch_options(self, config):
        binary = Path(self.env['HOME']) / '.local/bin/bootstrap-notify'
        binary.parent.mkdir(parents=True)
        binary.symlink_to(support.ROOT / 'wsl/notify.sh')
        settings = config / 'settings.json'
        initial = self.initial_settings()
        settings.write_text(json.dumps(initial) + '\n')
        defaults = self.root / 'omp-defaults-noop.sh'
        defaults.write_text('#!/usr/bin/env bash\nexit 0\n')
        env = dict(self.env, BOOTSTRAP_OMP_DEFAULTS=str(defaults))
        # Run the actual Claude merge; the unrelated OMP stage is outside this
        # fixture's boundary, as in test_layers.py.
        script = ('set -euo pipefail; REPO=$1; DRY=0; STAMP=live; HOOKS=1; '
                  'source "$REPO/wsl/lib/agents.sh"; wsl_agent_hooks')
        result = subprocess.run(['bash', '-c', script, 'test', str(support.ROOT)],
                                env=env, capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads((config / 'settings.json.pre-bootstrap.live').read_text()), initial)
        self.settings = settings
        return ['--settings', str(settings)]

    def state(self, pane, option='@bootstrap_agent'):
        return self.tmux('show-options', '-pv', '-t', pane, option, check=False).stdout.strip()

    def before_provider_response(self):
        gate = getattr(self, 'provider_gate', None)
        if gate is not None:
            gate.wait(timeout=15)

    def write_provider_response(self, handler, body):
        prompt = getattr(self, 'completion_prompt', None)
        texts = [part.get('text') for message in body.get('messages', [])
                 if message.get('role') == 'user'
                 for part in (message.get('content') if isinstance(message.get('content'), list)
                              else [{'text': message.get('content')}])]
        if not prompt or prompt not in texts or not body.get('stream'):
            return super().write_provider_response(handler, body)
        # Fixed local wire fixture, not generated model output.
        # https://platform.claude.com/docs/en/build-with-claude/streaming
        events = [
            {'type': 'message_start', 'message': {'id': 'msg_bootstrap_fixture', 'type': 'message',
                'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
                'stop_sequence': None, 'usage': {'input_tokens': 1, 'output_tokens': 0}}},
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
            {'type': 'content_block_delta', 'index': 0,
             'delta': {'type': 'text_delta', 'text': 'Offline completion fixture'}},
            {'type': 'content_block_stop', 'index': 0},
            {'type': 'message_delta', 'delta': {'stop_reason': 'end_turn', 'stop_sequence': None},
             'usage': {'output_tokens': 3}},
            {'type': 'message_stop'},
        ]
        payload = ''.join('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n'
                          for event in events).encode()
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream')
        handler.send_header('Content-Length', str(len(payload)))
        handler.end_headers()
        handler.wfile.write(payload)


class ClaudeHooks(ClaudeHookFixture):
    def test_actual_prompt_submission_marks_only_its_own_pane_processing(self):
        self.provider_gate = threading.Event()
        self.addCleanup(self.provider_gate.set)
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        self.assertEqual(self.state(self.pane), '')
        os.write(self.master, b'private processing hook proof')
        self.wait(lambda screen: 'private processing hook proof' in screen, 'native draft')
        self.assertFalse(any(method == 'POST' for method, _path in self.requests), self.requests)
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.state(self.pane) == 'processing'
                  and 'private processing hook proof' in self.submitted, 'actual processing hook')
        self.assertRegex(self.state(self.pane, '@bootstrap_agent_since'), r'^\d{15,}$')
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')

    def test_actual_completed_turn_marks_only_its_own_pane_done(self):
        self.check_completed_turn()

    def check_completed_turn(self):
        self.completion_prompt = 'private completion hook proof'
        self.provider_gate = threading.Event()
        self.addCleanup(self.provider_gate.set)
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.completion_prompt.encode())
        self.wait(lambda screen: self.completion_prompt in screen, 'native draft')
        self.assertFalse(any(method == 'POST' for method, _path in self.requests), self.requests)
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.state(self.pane) == 'processing'
                  and self.completion_prompt in self.submitted, 'processing before local stream')
        processing_since = self.state(self.pane, '@bootstrap_agent_since')
        self.provider_gate.set()
        self.wait(lambda screen: self.state(self.pane) == 'done' and 'Offline completion fixture' in screen,
                  'native completion must publish done')
        self.assertNotEqual(self.state(self.pane, '@bootstrap_agent_since'), processing_since)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')
        return other

    def test_actual_api_error_moves_only_its_own_pane_from_processing_to_waiting(self):
        self.provider_gate = threading.Event()
        self.addCleanup(self.provider_gate.set)
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, b'private error hook proof')
        self.wait(lambda screen: 'private error hook proof' in screen, 'native draft')
        self.assertFalse(any(method == 'POST' for method, _path in self.requests), self.requests)
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.state(self.pane) == 'processing'
                  and 'private error hook proof' in self.submitted, 'processing before rejected response')
        processing_since = self.state(self.pane, '@bootstrap_agent_since')
        self.provider_gate.set()
        try:
            self.wait(lambda screen: self.state(self.pane) == 'waiting' and '400' in screen,
                      'API-error hook must leave processing and become waiting')
        except AssertionError as error:
            self.fail(str(error) + '\nActual final pane state: ' + self.state(self.pane))
        self.assertNotEqual(self.state(self.pane, '@bootstrap_agent_since'), processing_since)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


class ClaudePermissionFixture(ClaudeHookFixture):
    tool_names = 'Bash'
    excluded_hook = 'Notification'

    def launch_options(self, config):
        options = super().launch_options(config)
        data = json.loads(self.settings.read_text())
        # Isolate the hook under test from the other permission callback.
        data['hooks'].pop(self.excluded_hook, None)
        self.settings.write_text(json.dumps(data))
        self.marker = self.root / 'unapproved-command-ran'
        return [*options, '--permission-mode', 'default']

    def write_provider_response(self, handler, body):
        prompt = getattr(self, 'permission_prompt', None)
        texts = [part.get('text') for message in body.get('messages', [])
                 if message.get('role') == 'user'
                 for part in (message.get('content') if isinstance(message.get('content'), list)
                              else [{'text': message.get('content')}])]
        if (not body.get('stream') or not prompt or prompt not in texts
                or getattr(self, 'tool_response_sent', False)):
            return super().write_provider_response(handler, body)
        self.tool_response_sent = True
        command = 'printf private-fixture > ' + shlex.quote(str(self.marker))
        events = [
            {'type': 'message_start', 'message': {'id': 'msg_permission_fixture', 'type': 'message',
                'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
                'stop_sequence': None, 'usage': {'input_tokens': 1, 'output_tokens': 0}}},
            {'type': 'content_block_start', 'index': 0, 'content_block': {
                'type': 'tool_use', 'id': 'toolu_permission_fixture', 'name': 'Bash', 'input': {}}},
            {'type': 'content_block_delta', 'index': 0, 'delta': {'type': 'input_json_delta',
                'partial_json': json.dumps({'command': command, 'description': 'Private permission fixture'})}},
            {'type': 'content_block_stop', 'index': 0},
            {'type': 'message_delta', 'delta': {'stop_reason': 'tool_use', 'stop_sequence': None},
                'usage': {'output_tokens': 1}},
            {'type': 'message_stop'},
        ]
        payload = ''.join('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n'
                          for event in events).encode()
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream')
        handler.send_header('Content-Length', str(len(payload)))
        handler.end_headers()
        handler.wfile.write(payload)

    def check_permission_request(self):
        self.permission_prompt = 'private permission hook proof'
        self.provider_gate = threading.Event()
        self.addCleanup(self.provider_gate.set)
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.permission_prompt.encode())
        self.wait(lambda screen: self.permission_prompt in screen, 'native draft')
        self.assertFalse(any(method == 'POST' for method, _path in self.requests), self.requests)
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.state(self.pane) == 'processing'
                  and self.permission_prompt in self.submitted, 'processing before tool request')
        processing_since = self.state(self.pane, '@bootstrap_agent_since')
        self.provider_gate.set()
        self.wait(lambda screen: 'Do you want to proceed?' in screen
                  and self.state(self.pane) == 'waiting', 'native permission dialog and waiting hook')
        self.assertFalse(self.marker.exists(), 'unapproved command must not execute')
        self.assertNotEqual(self.state(self.pane, '@bootstrap_agent_since'), processing_since)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')
        os.write(self.master, b'\x1b')  # Cancel this request; never grant persistent permission.
        self.wait(lambda screen: 'Do you want to proceed?' not in screen, 'permission cancellation')
        self.assertFalse(self.marker.exists())


class ClaudePermission(ClaudePermissionFixture):
    def test_actual_permission_prompt_marks_only_its_own_pane_waiting(self):
        self.check_permission_request()


class ClaudePermissionExistingMatcher(ClaudePermissionFixture):
    def initial_settings(self):
        notify = Path(self.env['HOME']) / '.local/bin/bootstrap-notify'
        return {'hooks': {'PermissionRequest': [{'matcher': 'Read', 'hooks': [
            {'type': 'command', 'command': shlex.quote(str(notify)) + ' waiting'}]}]}}

    def test_filtered_user_hook_does_not_hide_bash_permission(self):
        self.check_permission_request()
        groups = json.loads(self.settings.read_text())['hooks']['PermissionRequest']
        self.assertEqual(groups[0], self.initial_settings()['hooks']['PermissionRequest'][0])
        self.assertNotIn('matcher', groups[1])


class ClaudeNotification(ClaudePermissionFixture):
    excluded_hook = 'PermissionRequest'

    def test_actual_delayed_permission_notification_marks_own_pane_waiting(self):
        self.check_permission_request()


class ClaudeIdleNotification(ClaudeHookFixture):
    check_completed_turn = ClaudeHooks.check_completed_turn

    def launch_options(self, config):
        options = super().launch_options(config)
        self.notifications = self.root / 'native-notifications.jsonl'
        observer = self.root / 'observe-notification.py'
        observer.write_text('import json,sys\nfrom pathlib import Path\n'
                            f'p=Path({str(self.notifications)!r})\n'
                            'with p.open("a") as f: f.write(json.dumps(json.load(sys.stdin))+"\\n")\n')
        data = json.loads(self.settings.read_text())
        data['hooks']['Notification'].append({'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(observer))}]})
        self.settings.write_text(json.dumps(data))
        return options

    def test_actual_idle_notification_preserves_completed_state_and_age(self):
        other = self.check_completed_turn()
        done_since = self.state(self.pane, '@bootstrap_agent_since')
        # Native idle_prompt arrives after about 60 seconds without input.
        # Observe the actual event; a lack of callbacks cannot pass this check.
        deadline = time.monotonic() + 75
        while time.monotonic() < deadline:
            self.pump(.1)
            events = [json.loads(line) for line in self.notifications.read_text().splitlines()] \
                if self.notifications.exists() else []
            if any(event.get('notification_type') == 'idle_prompt' for event in events):
                break
        else:
            self.fail('native idle_prompt event did not arrive')
        self.assertEqual(self.state(self.pane), 'done')
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), done_since)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
