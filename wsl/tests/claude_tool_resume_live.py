"""Native tool approval/result must resume processing before the turn completes."""
import json
import os
import threading
import unittest

import claude_hooks_live as hooks
import claude_mcp_call_live as support


class ClaudeToolResumeFixture(support.ClaudeMcpCallFixture):
    state = hooks.ClaudeHookFixture.state
    initial_settings = hooks.ClaudeHookFixture.initial_settings
    expected_error = False
    expected_text = 'offline echo\n'

    def launch_options(self, config):
        options = super().launch_options(config)
        permissions = json.loads((config / 'settings.json').read_text())['permissions']
        options.extend(hooks.ClaudeHookFixture.launch_options(self, config))
        data = json.loads(self.settings.read_text())
        data['permissions'] = permissions
        self.settings.write_text(json.dumps(data))
        return options

    def write_provider_response(self, handler, body):
        # Hold the resumed model response, so a quick Stop/done cannot conceal
        # stale waiting state after a tool has actually finished.
        result = any(part.get('type') == 'tool_result' and part.get('tool_use_id') == self.tool_id
                     for message in body.get('messages', [])
                     for part in (message.get('content') if isinstance(message.get('content'), list) else []))
        if result:
            self.result_arrived.set()
            self.result_gate.wait(timeout=15)
        return super().write_provider_response(handler, body)

    def check_tool_resume(self):
        self.result_arrived = threading.Event()
        self.result_gate = threading.Event()
        self.addCleanup(self.result_gate.set)
        self.wait(lambda _screen: self.calls.exists() and 'tools/list' in self.methods(), 'MCP readiness')
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native draft')
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen
                  and self.state(self.pane) == 'waiting', 'actual approval waiting state')
        waiting_since = self.state(self.pane, '@bootstrap_agent_since')
        self.assertNotIn('tools/call', self.methods())
        self.pump(.2)
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.result_arrived.is_set(), 'actual tool result reaches resumed request')
        self.assertEqual(self.state(self.pane), 'processing', 'completed tool must leave approval waiting')
        self.assertNotEqual(self.state(self.pane, '@bootstrap_agent_since'), waiting_since)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')
        self.result_gate.set()
        self.wait(lambda screen: 'Offline MCP call complete' in screen and self.state(self.pane) == 'done',
                  'actual completion after resumed processing')
        content = self.received_result['content']
        if self.expected_error:
            # Native failure results are strings with optional appended system
            # reminders; successful results use separate typed text blocks.
            self.assertIsInstance(content, str)
            self.assertEqual(content.partition('\n\n<system-reminder>')[0], self.expected_text)
        else:
            self.assertEqual(content[0], {'type': 'text', 'text': self.expected_text})
        self.assertEqual(self.received_result.get('is_error', False), self.expected_error)
        self.assertEqual(self.methods().count('tools/call'), 1)


class ClaudeToolResume(ClaudeToolResumeFixture):
    def test_native_tool_result_resumes_only_own_pane_processing_before_completion(self):
        self.check_tool_resume()


class ClaudeToolFailureResume(ClaudeToolResumeFixture):
    expected_error = True
    expected_text = 'offline tool failure'

    def write_mcp_server(self, path):
        super().write_mcp_server(path)
        source = path.read_text()
        original = "result = {'content':[{'type':'text','text':'offline echo'}]}"
        self.assertEqual(source.count(original), 1)
        path.write_text(source.replace(original,
            "result = {'isError':True,'content':[{'type':'text','text':'offline tool failure'}]}"))

    def test_native_failed_tool_resumes_only_own_pane_processing_before_completion(self):
        self.check_tool_resume()


if __name__ == '__main__':
    unittest.main()
