# live: linux-only (reads /proc through the WSL terminal target)
"""Native Codex approval waiting with fixed localhost tool-call SSE."""
import json
import os
import shlex
import threading
import time
import unittest
from typing import Any

import codex_hooks_live as support
from codex_completion_live import response_events


def tool_response(model, command):
    messages = [json.loads(block.split('\ndata: ', 1)[1])
                for block in response_events(model, 'unused').decode().strip().split('\n\n')]
    item = {'id': 'fc_private_permission', 'type': 'function_call',
            'call_id': 'call_private_permission', 'name': 'exec_command',
            'arguments': json.dumps({'cmd': command, 'max_output_tokens': 200,
                'sandbox_permissions': 'require_escalated',
                'justification': 'Allow the private fixture marker write?'}), 'status': 'completed'}
    completed = dict(messages[-1]['response'], output=[item])
    events = [messages[0],
        {'type': 'response.output_item.added', 'output_index': 0,
         'item': dict(item, arguments='', status='in_progress')},
        {'type': 'response.function_call_arguments.delta', 'output_index': 0,
         'item_id': item['id'], 'delta': item['arguments']},
        {'type': 'response.function_call_arguments.done', 'output_index': 0,
         'item_id': item['id'], 'arguments': item['arguments']},
        {'type': 'response.output_item.done', 'output_index': 0, 'item': item},
        {'type': 'response.completed', 'response': completed}]
    for index, event in enumerate(events):
        event['sequence_number'] = index
    return ''.join('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n'
                   for event in events).encode()


class CodexPermissionFixture(support.CodexHookFixture):
    observer_events: tuple[str, ...] = ('UserPromptSubmit', 'PermissionRequest')
    allowed_events = support.CodexHookFixture.allowed_events | {'PermissionRequest'}
    second_requests: list[dict[str, Any]]

    def configure_gateway(self):
        self.marker = self.lease / 'private-permission-marker'
        self.command = 'printf parity > ' + shlex.quote(str(self.marker))
        self.first_gate, self.second_gate = threading.Event(), threading.Event()
        self.addCleanup(self.first_gate.set)
        self.addCleanup(self.second_gate.set)
        self.second_requests = []
        owner, original = self, self.http.RequestHandlerClass

        class FixedTool(original):  # type: ignore[misc, valid-type]  # the base is the fixture's live handler class
            def do_POST(handler):
                owner.requests.append(('POST', handler.path))
                body = json.loads(handler.rfile.read(int(handler.headers.get('Content-Length', 0))))
                texts = [part.get('text') for item in body.get('input', []) if item.get('role') == 'user'
                         for part in item.get('content', []) if part.get('type') == 'input_text']
                second = 'private second hook routing proof' in texts
                try:
                    if not second:
                        owner.first_gate.wait(timeout=40)
                        handler.send_response(503)
                        handler.end_headers()
                        return
                    owner.second_requests.append(body)
                    if len(owner.second_requests) > 1:
                        payload = owner.continuation_response(body)
                        if payload is None:
                            handler.send_response(503)
                            handler.end_headers()
                            return  # Never repeat the tool call after an unexpected execution.
                    else:
                        owner.second_gate.wait(timeout=25)
                        payload = tool_response(body['model'], owner.command)
                    handler.send_response(200)
                    handler.send_header('Content-Type', 'text/event-stream')
                    handler.send_header('Content-Length', str(len(payload)))
                    handler.end_headers()
                    handler.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass

        self.http.RequestHandlerClass = FixedTool

    def continuation_response(self, body):
        return None

    def check_pending_permission(self):
        second, submitted, neighbor = self.check_prompts(spoof=False)
        first_since = self.state(self.first, '@bootstrap_agent_since')
        processing_since = self.state(second, '@bootstrap_agent_since')
        self.second_gate.set()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            permissions = [event for event in records if event['hook_event_name'] == 'PermissionRequest']
            screen = self.tmux('capture-pane', '-p', '-t', second)
            if permissions and 'Would you like to run' in screen:
                break
        else:
            self.fail('native permission event/dialog absent: ' + screen[-3000:] + repr(records))
        self.assertEqual(len(permissions), 1)
        event = permissions[0]
        self.assertEqual(event['session_id'], submitted[1]['session_id'])
        self.assertEqual(event['turn_id'], submitted[1]['turn_id'])
        self.assertEqual(event['probe_pane'], second)
        self.assertEqual(event['tool_name'], 'Bash')
        self.assertEqual(event['tool_input']['command'], self.command)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(second) != 'waiting':
            self.pump(.1)
        self.assertEqual(self.state(second), 'waiting', 'actual pending approval must leave processing')
        self.assertNotEqual(self.state(second, '@bootstrap_agent_since'), processing_since)
        self.assertIn('printf parity', screen)
        self.assertFalse(self.marker.exists(), 'status hook must not approve or execute the command')
        self.assertEqual(len(self.second_requests), 1, 'no model continuation before approval')
        self.assertEqual(self.state(self.first), 'processing')
        self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')
        self.pump(.5)
        self.assertFalse(self.marker.exists())
        self.assertIn('Would you like to run', self.tmux('capture-pane', '-p', '-t', second))
        self.assertEqual(self.state(second), 'waiting')
        return second, submitted[1], neighbor


class CodexPermission(CodexPermissionFixture):
    def test_actual_permission_dialog_marks_only_source_waiting_without_deciding(self):
        self.check_pending_permission()


class CodexPermissionDecline(CodexPermissionFixture):
    observer_events = ('UserPromptSubmit', 'PermissionRequest', 'Interrupt', 'Stop')

    def test_escape_cancels_pending_approval_and_clears_only_its_source(self):
        second, submitted, neighbor = self.check_pending_permission()
        first_since = self.state(self.first, '@bootstrap_agent_since')
        os.write(self.master, b'\x1b')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            interrupted = [event for event in records if event['hook_event_name'] == 'Interrupt']
            screen = self.tmux('capture-pane', '-p', '-t', second)
            if interrupted and 'Would you like to run' not in screen:
                break
        else:
            self.fail('native pending-approval cancellation absent: ' + repr(records) + screen[-2400:])
        self.assertEqual(len(interrupted), 1)
        self.assertEqual(interrupted[0]['session_id'], submitted['session_id'])
        self.assertEqual(interrupted[0]['turn_id'], submitted['turn_id'])
        self.assertEqual(interrupted[0]['probe_pane'], second)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(second) != '':
            self.pump(.1)
        self.pump(.5)
        self.assertEqual(self.state(second), '')
        self.assertEqual(self.state(second, '@bootstrap_agent_since'), '')
        self.assertNotIn('Would you like to run', self.tmux('capture-pane', '-p', '-t', second))
        self.assertFalse(self.marker.exists())
        self.assertEqual(len(self.second_requests), 1)
        self.assertEqual(self.state(self.first), 'processing')
        self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
