"""Actual native interruption cancels a pending stdio MCP request, without inference."""
import json
import os
import unittest

import claude_mcp_call_live as call
import claude_tool_resume_live as support


class ClaudeToolInterrupt(support.ClaudeToolResumeFixture):
    write_provider_response = call.ClaudeMcpCallFixture.write_provider_response

    def write_mcp_server(self, path):
        super().write_mcp_server(path)
        source = path.read_text()
        original = "        result = {'content':[{'type':'text','text':'offline echo'}]}"
        self.assertEqual(source.count(original), 1)
        # Hold the request open while the real stdio loop keeps reading, so it
        # can record the client's actual notifications/cancelled. No fake reply
        # or server-generated cancellation is used.
        path.write_text(source.replace(original, '        continue'))

    def messages(self, method):
        return [message for line in self.calls.read_text().splitlines()
                if (message := json.loads(line)).get('method') == method]

    def test_ctrl_c_cancels_approved_tool_request_and_clears_only_own_status(self):
        self.wait(lambda _screen: self.calls.exists() and 'tools/list' in self.methods(), 'MCP readiness')
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native tool-request draft')
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen
                  and self.state(self.pane) == 'waiting', 'native private echo approval')
        self.assertEqual(self.messages('tools/call'), [])
        self.pump(.2)
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' not in screen
                  and bool(self.messages('tools/call')), 'approved request is pending at real MCP server')
        calls = self.messages('tools/call')
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]['params']['name'], 'echo')
        self.assertEqual(calls[0]['params']['arguments'], {})
        self.assertEqual(calls[0]['params']['_meta']['claudecode/toolUseId'], self.tool_id)
        self.assertNotEqual(self.state(self.pane), '')
        # Approved in-flight processing vs waiting is a separate pending gate;
        # this test accepts cancellation/ownership, not that intermediate label.
        requests_before = list(self.requests)
        os.write(self.master, b'\x03')
        self.wait(lambda screen: 'Interrupted' in screen and self.state(self.pane) == ''
                  and bool(self.messages('notifications/cancelled')), 'actual MCP cancellation/own clear')
        cancellations = self.messages('notifications/cancelled')
        self.assertEqual(len(cancellations), 1)
        self.assertEqual(cancellations[0]['params']['requestId'], calls[0]['id'])
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), '')
        self.pump(.3)
        self.assertEqual(self.state(self.pane), '')
        self.assertEqual(self.requests, requests_before, 'interrupt must not resume inference')
        self.assertIsNone(self.received_result)
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
