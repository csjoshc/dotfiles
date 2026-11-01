# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Native one-time command approval and completion in a disposable Codex pane."""
import json
import os
import threading
import time
import unittest

from codex_completion_live import response_events
from codex_permission_live import CodexPermissionFixture


class CodexApprovedCompletion(CodexPermissionFixture):
    observer_events = ('UserPromptSubmit', 'PermissionRequest', 'PostToolUse', 'Stop')
    allowed_events = CodexPermissionFixture.allowed_events | {'PostToolUse'}
    answer = 'Private approved command completed'

    def configure_gateway(self):
        super().configure_gateway()
        self.result_ready = threading.Event()
        self.answer_gate = threading.Event()
        self.addCleanup(self.answer_gate.set)

    def continuation_response(self, body):
        if len(self.second_requests) != 2:
            return None
        self.result_ready.set()
        self.answer_gate.wait(timeout=20)
        return response_events(body['model'], self.answer)

    def test_one_time_approval_executes_once_and_only_its_completion_marks_done(self):
        second, submitted, neighbor = self.check_pending_permission()
        first_since = self.state(self.first, '@bootstrap_agent_since')
        waiting_since = self.state(second, '@bootstrap_agent_since')
        screen = self.tmux('capture-pane', '-p', '-t', second)
        self.assertIn('Yes, proceed', screen)
        # The native default selection is one-time approval, never a persistent rule.
        self.assertTrue(any(line.strip().startswith('› 1.') and 'Yes, proceed' in line
                            for line in screen.splitlines()), screen[-2400:])
        os.write(self.master, b'\r')
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline and not self.result_ready.is_set():
            self.pump(.1)
        self.assertTrue(self.result_ready.is_set(), 'actual tool result must reach the next model request')
        self.assertEqual(self.marker.read_text(), 'parity')
        self.assertEqual(len(self.second_requests), 2)
        results = [item for item in self.second_requests[1].get('input', [])
                   if item.get('type') == 'function_call_output'
                   and item.get('call_id') == 'call_private_permission']
        self.assertEqual(len(results), 1)
        self.assertIn('Process exited with code 0', results[0]['output'])
        records = [json.loads(line) for line in self.events.read_text().splitlines()]
        completed = [event for event in records if event['hook_event_name'] == 'PostToolUse']
        self.assertEqual(len(completed), 1)
        self.assertEqual(completed[0]['session_id'], submitted['session_id'])
        self.assertEqual(completed[0]['turn_id'], submitted['turn_id'])
        self.assertEqual(completed[0]['probe_pane'], second)
        self.assertEqual(completed[0]['tool_name'], 'Bash')
        self.assertEqual(completed[0]['tool_input']['command'], self.command)
        self.assertFalse(any(event['hook_event_name'] == 'Stop' for event in records))
        # Approved/in-flight labeling is a separate unresolved boundary. This
        # gate accepts the real result and successful Stop, not that label.
        self.answer_gate.set()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            stopped = [event for event in records if event['hook_event_name'] == 'Stop']
            if stopped:
                break
        else:
            self.fail('native Stop after approved command absent')
        self.assertEqual(len(stopped), 1)
        self.assertEqual(stopped[0]['session_id'], submitted['session_id'])
        self.assertEqual(stopped[0]['turn_id'], submitted['turn_id'])
        self.assertEqual(stopped[0]['probe_pane'], second)
        self.assertEqual(stopped[0]['last_assistant_message'], self.answer)
        self.assertFalse(stopped[0]['stop_hook_active'])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(second) != 'done':
            self.pump(.1)
        self.assertEqual(self.state(second), 'done', 'successful approved turn must leave waiting')
        self.assertNotEqual(self.state(second, '@bootstrap_agent_since'), waiting_since)
        self.assertEqual(len(self.second_requests), 2)
        self.assertIn(self.answer, self.tmux('capture-pane', '-p', '-t', second))
        self.assertEqual(self.state(self.first), 'processing')
        self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
