"""Native interruption retains a partial streamed answer and clears own status."""
import json
import os
import threading
import unittest
from typing import Any

import claude_hooks_live as support


class ClaudeStreamInterruptFixture(support.ClaudeHookFixture):
    prompt = 'private streaming interruption proof'
    partial = 'Private streamed α response'
    interrupt = b'\x03'

    def launch_options(self, config):
        return [*super().launch_options(config), '--setting-sources', 'user']

    def write_provider_response(self, handler, body):
        texts = [part.get('text') for message in body.get('messages', [])
                 if message.get('role') == 'user'
                 for part in (message.get('content') if isinstance(message.get('content'), list)
                              else [{'text': message.get('content')}])]
        if not body.get('stream') or self.prompt not in texts:
            return super().write_provider_response(handler, body)
        # Valid fixed SSE is held after visible text, before block/message stop.
        # This exercises a different native phase from a canceled pre-header request.
        events: list[dict[str, Any]] = [
            {'type': 'message_start', 'message': {'id': 'msg_private_stream', 'type': 'message',
                'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
                'stop_sequence': None, 'usage': {'input_tokens': 1, 'output_tokens': 0}}},
            {'type': 'content_block_start', 'index': 0, 'content_block': {'type': 'text', 'text': ''}},
            {'type': 'content_block_delta', 'index': 0,
             'delta': {'type': 'text_delta', 'text': self.partial + '\n'}},
        ]
        payload = ''.join('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n'
                          for event in events).encode()
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream')
        handler.end_headers()
        try:
            handler.wfile.write(payload)
            handler.wfile.flush()
            self.stream_started.set()
            self.stream_gate.wait(timeout=15)
            handler.wfile.write(b': private stream released\n\n')
            handler.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass  # Expected after actual native user cancellation.

    def check_stream_interrupt(self):
        self.stream_started = threading.Event()
        self.stream_gate = threading.Event()
        self.addCleanup(self.stream_gate.set)
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native streaming draft')
        os.write(self.master, b'\r')
        self.wait(lambda screen: self.stream_started.is_set() and self.partial in screen
                  and self.state(self.pane) == 'processing', 'actual partial answer/processing')
        requests_before = list(self.requests)
        os.write(self.master, self.interrupt)
        self.wait(lambda screen: self.partial in screen and 'Interrupted' in screen
                  and self.state(self.pane) == '', 'native partial-stream interruption/clear')
        self.assertFalse(self.stream_gate.is_set(), 'server must still be holding unfinished response')
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), '')
        self.stream_gate.set()
        self.pump(.3)
        self.assertEqual(self.state(self.pane), '')
        self.assertEqual(self.requests, requests_before, 'interruption must not send another request')
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


class ClaudeStreamInterrupt(ClaudeStreamInterruptFixture):
    def test_ctrl_c_retains_partial_answer_and_clears_only_own_status(self):
        self.check_stream_interrupt()


class ClaudeStreamEscapeInterrupt(ClaudeStreamInterruptFixture):
    interrupt = b'\x1b'

    def test_escape_retains_partial_answer_and_clears_only_own_status(self):
        self.check_stream_interrupt()


if __name__ == '__main__':
    unittest.main()
