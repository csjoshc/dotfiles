"""Actual parallel tool completion must preserve another pending approval's state."""
import json
import os
import shlex
import threading
import unittest
from typing import Any

import claude_tool_resume_live as support


class ClaudeParallelTools(support.ClaudeToolResumeFixture):
    second_tool = 'mcp__bootstrap-probe__other_echo'
    tool_response_sent: bool

    def write_mcp_server(self, path):
        super().write_mcp_server(path)
        self.release_first = self.root / 'release-first-tool'
        self.finished_first = self.root / 'first-tool-returned'
        source = path.read_text()
        source = 'import time\ncall_index=0\n' + source
        source = source.replace("    elif method == 'tools/call':\n",
            "    elif method == 'tools/call':\n"
            "        call_index += 1\n"
            "        if call_index == 1:\n"
            "            deadline=time.monotonic()+20\n"
            f"            while not pathlib.Path({str(self.release_first)!r}).exists() and time.monotonic()<deadline:\n"
            "                time.sleep(.02)\n")
        source = source.replace("    print(json.dumps(",
            "    if method == 'tools/list':\n"
            "        result['tools'].append(dict(result['tools'][0],name='other_echo'))\n"
            "    print(json.dumps(")
        source += ("    if method == 'tools/call' and call_index == 1:\n"
                   f"        pathlib.Path({str(self.finished_first)!r}).touch()\n")
        path.write_text(source)

    def launch_options(self, config):
        options = super().launch_options(config)
        data = json.loads(self.settings.read_text())
        data['permissions']['ask'].append(self.second_tool)
        self.completed_events = self.root / 'native-tool-completions.jsonl'
        observer = self.root / 'observe-tool-completion.py'
        observer.write_text('import json,sys\nfrom pathlib import Path\n'
                            f'p=Path({str(self.completed_events)!r})\n'
                            'with p.open("a") as f: f.write(json.dumps(json.load(sys.stdin))+"\\n")\n')
        data['hooks']['PostToolUse'] = [{'hooks': [{'type': 'command',
            'command': 'python3 ' + shlex.quote(str(observer))}]}]
        self.settings.write_text(json.dumps(data))
        self.batch_results = []
        return options

    def write_provider_response(self, handler, body):
        parts = [part for message in body.get('messages', []) if message.get('role') == 'user'
                 for part in (message.get('content') if isinstance(message.get('content'), list)
                              else [{'text': message.get('content')}])]
        results = [part for part in parts if part.get('type') == 'tool_result']
        if results:
            self.batch_results = results
        if (not body.get('stream') or self.tool_response_sent or results
                or not any(part.get('text') == self.prompt for part in parts)):
            return super().write_provider_response(handler, body)
        self.tool_response_sent = True
        self.advertised.update(tool.get('name') for tool in body.get('tools', []))
        events: list[dict[str, Any]] = [{
            'type': 'message_start', 'message': {'id': 'msg_parallel_fixture', 'type': 'message',
            'role': 'assistant', 'content': [], 'model': body['model'], 'stop_reason': None,
            'stop_sequence': None, 'usage': {'input_tokens': 1, 'output_tokens': 0}}}]
        for index, name in enumerate((self.tool_name, self.second_tool)):
            events.extend([
                {'type': 'content_block_start', 'index': index, 'content_block': {
                    'type': 'tool_use', 'id': self.tool_id + str(index), 'name': name, 'input': {}}},
                {'type': 'content_block_delta', 'index': index,
                    'delta': {'type': 'input_json_delta', 'partial_json': '{}'}},
                {'type': 'content_block_stop', 'index': index},
            ])
        # The first ID is the existing exact-result gate used by the fixture.
        events[1]['content_block']['id'] = self.tool_id
        events.extend([
            {'type': 'message_delta', 'delta': {'stop_reason': 'tool_use', 'stop_sequence': None},
                'usage': {'output_tokens': 2}},
            {'type': 'message_stop'},
        ])
        payload = ''.join('event: ' + event['type'] + '\ndata: ' + json.dumps(event) + '\n\n'
                          for event in events).encode()
        handler.send_response(200)
        handler.send_header('Content-Type', 'text/event-stream')
        handler.send_header('Content-Length', str(len(payload)))
        handler.end_headers()
        handler.wfile.write(payload)

    def test_first_tool_completion_does_not_clear_second_approval_waiting(self):
        self.result_arrived = threading.Event()
        self.result_gate = threading.Event()
        self.addCleanup(self.result_gate.set)
        self.addCleanup(self.release_first.touch)
        self.wait(lambda _screen: self.calls.exists() and 'tools/list' in self.methods(), 'two-tool readiness')
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native parallel draft')
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen and 'echo' in screen
                  and self.state(self.pane) == 'waiting', 'first tool approval')
        self.pump(.2)
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen and 'other_echo' in screen
                  and self.methods().count('tools/call') == 1, 'second approval while first tool runs')
        waiting_since = self.state(self.pane, '@bootstrap_agent_since')
        self.release_first.touch()
        def first_completed(_screen):
            events = [json.loads(line) for line in self.completed_events.read_text().splitlines()] \
                if self.completed_events.exists() else []
            return self.finished_first.exists() and any(
                event.get('tool_use_id') == self.tool_id for event in events)

        self.wait(first_completed, 'first response flushed and native tool completion observed')
        self.pump(.3)
        screen = self.tmux('capture-pane', '-p', '-t', self.pane).stdout
        self.assertIn('Do you want to proceed?', screen)
        self.assertIn('other_echo', screen)
        self.assertEqual(self.state(self.pane), 'waiting', 'one finished tool must not clear another approval')
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), waiting_since)
        self.assertFalse(self.result_arrived.is_set(), 'model must not resume before the entire batch')
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.result_arrived.is_set(), 'both tool results reach resumed model request')
        self.assertEqual(self.state(self.pane), 'processing')
        self.assertEqual(self.methods().count('tools/call'), 2)
        self.assertEqual({part['tool_use_id'] for part in self.batch_results},
                         {self.tool_id, self.tool_id + '1'})
        self.assertTrue(all(not part.get('is_error', False) for part in self.batch_results))
        # Native Claude appends its newline/system reminder to the final result
        # in a batch; the earlier result retains the server's original bytes.
        content = {part['tool_use_id']: part['content'][0] for part in self.batch_results}
        self.assertEqual(content, {
            self.tool_id: {'type': 'text', 'text': 'offline echo'},
            self.tool_id + '1': {'type': 'text', 'text': 'offline echo\n'},
        })
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')
        self.result_gate.set()
        self.wait(lambda screen: 'Offline MCP call complete' in screen and self.state(self.pane) == 'done',
                  'completion after resolved parallel batch')


if __name__ == '__main__':
    unittest.main()
