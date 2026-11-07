"""Native Claude invokes only a private echo tool via fixed localhost wire data.

No real model inference, credentials, personal permissions or external servers.
"""
import json
import os
import unittest
from typing import Any

import claude_mcp_live as support


class ClaudeMcpCallFixture(support.ClaudeMcpFixture):
    tool_name = 'mcp__bootstrap-probe__echo'
    tool_id = 'toolu_private_echo_fixture'
    prompt = 'private MCP invocation proof'
    received_result: Any
    tool_response_sent: bool

    def launch_options(self, config):
        options = super().launch_options(config)
        self.advertised = set()
        self.received_result = None
        self.tool_response_sent = False
        (config / 'settings.json').write_text(json.dumps({
            'permissions': {'ask': [self.tool_name]}}))
        return [*options, '--permission-mode', 'default']

    def write_provider_response(self, handler, body):
        parts = [part for message in body.get('messages', [])
                 if message.get('role') == 'user'
                 for part in (message.get('content') if isinstance(message.get('content'), list)
                              else [{'type': 'text', 'text': message.get('content')}])]
        if not body.get('stream') or not any(part.get('text') == self.prompt for part in parts):
            return super().write_provider_response(handler, body)
        self.advertised.update(tool.get('name') for tool in body.get('tools', []))
        result = next((part for part in parts if part.get('type') == 'tool_result'
                       and part.get('tool_use_id') == self.tool_id), None)
        if result is not None:
            self.received_result = result
            block: dict[str, Any] = {'type': 'text', 'text': ''}
            delta = {'type': 'text_delta', 'text': 'Offline MCP call complete'}
            reason = 'end_turn'
        elif not self.tool_response_sent:
            self.tool_response_sent = True
            block = {'type': 'tool_use', 'id': self.tool_id, 'name': self.tool_name, 'input': {}}
            delta = {'type': 'input_json_delta', 'partial_json': '{}'}
            reason = 'tool_use'
        else:
            return super().write_provider_response(handler, body)
        events: list[dict[str, Any]] = [
            {'type': 'message_start', 'message': {'id': 'msg_echo_fixture', 'type': 'message',
                'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
                'stop_sequence': None, 'usage': {'input_tokens': 1, 'output_tokens': 0}}},
            {'type': 'content_block_start', 'index': 0, 'content_block': block},
            {'type': 'content_block_delta', 'index': 0, 'delta': delta},
            {'type': 'content_block_stop', 'index': 0},
            {'type': 'message_delta', 'delta': {'stop_reason': reason, 'stop_sequence': None},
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

    def methods(self):
        return [json.loads(line)['method'] for line in self.calls.read_text().splitlines()]


class ClaudeMcpCall(ClaudeMcpCallFixture):
    def test_native_permission_then_exact_echo_result_returns_to_local_gateway(self):
        self.wait(lambda _screen: self.calls.exists() and 'tools/list' in self.methods(), 'MCP readiness')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native tool-request draft')
        self.assertEqual(self.requests, [])
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen, 'native echo approval prompt')
        self.assertIn(self.tool_name, self.advertised)
        self.assertNotIn('tools/call', self.methods(), 'tool must not run before approval')
        self.pump(.2)
        os.write(self.master, b'\r')  # Approve this harmless private echo once.
        self.wait(lambda screen: self.received_result is not None
                  and 'Offline MCP call complete' in screen, 'exact native MCP result round trip')
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()
                 if json.loads(line)['method'] == 'tools/call']
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['params']['name'], 'echo')
        self.assertEqual(calls[0]['params']['arguments'], {})
        self.assertEqual(calls[0]['params']['_meta']['claudecode/toolUseId'], self.tool_id)
        self.assertFalse(self.received_result.get('is_error', False), self.received_result)
        content = self.received_result['content']
        # Native Claude appends a newline and may add separate system-reminder
        # blocks. Require the exact tool text block, not a substring in metadata.
        self.assertIsInstance(content, list)
        self.assertEqual(content[0], {'type': 'text', 'text': 'offline echo\n'})


if __name__ == '__main__':
    unittest.main()
