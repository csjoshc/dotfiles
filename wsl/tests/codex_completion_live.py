# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Native Codex completion via fixed local Responses SSE, without model inference."""
import json
import threading
import time
import unittest
from typing import Any

import codex_hooks_live as support


def response_events(model, text):
    # https://developers.openai.com/api/reference/resources/responses/streaming-events
    part = {'type': 'output_text', 'text': text, 'annotations': [], 'logprobs': []}
    item = {'id': 'msg_private_fixture', 'type': 'message', 'role': 'assistant',
            'status': 'completed', 'content': [part]}
    base = {'id': 'resp_private_fixture', 'object': 'response', 'created_at': 1,
        'status': 'in_progress', 'error': None, 'incomplete_details': None,
        'instructions': None, 'max_output_tokens': None, 'model': model, 'output': [],
        'parallel_tool_calls': True, 'previous_response_id': None, 'store': False,
        'temperature': 1, 'text': {'format': {'type': 'text'}}, 'tool_choice': 'auto',
        'tools': [], 'top_p': 1, 'truncation': 'disabled', 'usage': None, 'user': None, 'metadata': {}}
    completed = dict(base, status='completed', output=[item], usage={'input_tokens': 1,
        'output_tokens': 1, 'total_tokens': 2, 'input_tokens_details': {'cached_tokens': 0},
        'output_tokens_details': {'reasoning_tokens': 0}})
    common = {'output_index': 0, 'content_index': 0, 'item_id': item['id']}
    events: list[dict[str, Any]] = [
        {'type': 'response.created', 'response': base},
        {'type': 'response.output_item.added', 'output_index': 0,
         'item': dict(item, status='in_progress', content=[])},
        dict(common, type='response.content_part.added', part=dict(part, text='')),
        dict(common, type='response.output_text.delta', delta=text, logprobs=[]),
        dict(common, type='response.output_text.done', text=text, logprobs=[]),
        dict(common, type='response.content_part.done', part=part),
        {'type': 'response.output_item.done', 'output_index': 0, 'item': item},
        {'type': 'response.completed', 'response': completed},
    ]
    for index, event in enumerate(events):
        event['sequence_number'] = index
    return ''.join('event: ' + e['type'] + '\ndata: ' + json.dumps(e) + '\n\n' for e in events).encode()


class CodexCompletion(support.CodexHookFixture):
    observer_events = ('UserPromptSubmit', 'Stop')
    allowed_events = support.CodexHookFixture.allowed_events
    answer = 'Private Codex completion fixture'
    model_requests: list[dict[str, Any]]

    def configure_gateway(self):
        self.first_requested, self.first_returned = threading.Event(), threading.Event()
        self.second_requested = threading.Event()
        self.first_gate, self.second_gate = threading.Event(), threading.Event()
        self.addCleanup(self.first_gate.set)
        self.addCleanup(self.second_gate.set)
        self.model_requests = []
        owner, original = self, self.http.RequestHandlerClass

        class FixedResponse(original):  # type: ignore[misc, valid-type]  # the base is the fixture's live handler class
            def do_POST(handler):
                owner.requests.append(('POST', handler.path))
                body = json.loads(handler.rfile.read(int(handler.headers.get('Content-Length', 0))))
                owner.model_requests.append(body)
                texts = [part.get('text') for item in body.get('input', []) if item.get('role') == 'user'
                         for part in item.get('content', []) if part.get('type') == 'input_text']
                second = 'private second hook routing proof' in texts
                try:
                    if not second:
                        owner.first_requested.set()
                        owner.first_gate.wait(timeout=30)
                        owner.first_returned.set()
                        handler.send_response(503)
                        handler.end_headers()
                        return
                    owner.second_requested.set()
                    owner.second_gate.wait(timeout=20)
                    payload = response_events(body['model'], owner.answer)
                    handler.send_response(200)
                    handler.send_header('Content-Type', 'text/event-stream')
                    handler.send_header('Content-Length', str(len(payload)))
                    handler.end_headers()
                    handler.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # Private requests are canceled during fixture cleanup.

        self.http.RequestHandlerClass = FixedResponse

    def test_native_successful_stop_marks_only_completed_turn_done(self):
        second, events, neighbor = self.check_prompts(spoof=False)
        first_since = self.state(self.first, '@bootstrap_agent_since')
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and not (self.first_requested.is_set() and self.second_requested.is_set()):
            self.pump(.1)
        self.assertTrue(self.first_requested.is_set())
        self.assertTrue(self.second_requested.is_set())
        self.assertEqual(self.state(second), 'processing')
        second_since = self.state(second, '@bootstrap_agent_since')
        self.second_gate.set()
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            self.pump(.1)
            records = [json.loads(line) for line in self.events.read_text().splitlines()]
            stopped = [e for e in records if e['hook_event_name'] == 'Stop']
            if stopped:
                break
        else:
            self.fail('actual native successful Stop was not observed')
        self.assertEqual(len(stopped), 1)
        self.assertEqual(stopped[0]['session_id'], events[1]['session_id'])
        self.assertEqual(stopped[0]['turn_id'], events[1]['turn_id'])
        self.assertEqual(stopped[0]['last_assistant_message'], self.answer)
        self.assertFalse(stopped[0]['stop_hook_active'])
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline and self.state(second) != 'done':
            self.pump(.1)
        self.assertEqual(self.state(second), 'done', 'actual successful Stop must leave processing')
        self.assertNotEqual(self.state(second, '@bootstrap_agent_since'), second_since)
        self.assertIn(self.answer, self.tmux('capture-pane', '-p', '-t', second))
        self.assertFalse(self.first_gate.is_set())
        self.assertFalse(self.first_returned.is_set(), 'the other actual model request must still be held')
        self.assertEqual(self.state(self.first), 'processing')
        self.assertEqual(self.state(self.first, '@bootstrap_agent_since'), first_since)
        self.assertEqual(self.state(neighbor), 'idle')
        self.assertEqual(self.state(neighbor, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
