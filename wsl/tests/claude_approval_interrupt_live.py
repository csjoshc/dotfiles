"""Native interruption of a pending approval must not run its private MCP tool."""
import os
import unittest

import claude_mcp_call_live as call
import claude_tool_resume_live as support


class ClaudeApprovalInterrupt(support.ClaudeToolResumeFixture):
    write_provider_response = call.ClaudeMcpCallFixture.write_provider_response

    def test_escape_cancels_pending_approval_and_clears_only_own_status(self):
        self.wait(lambda _screen: self.calls.exists() and 'tools/list' in self.methods(),
                  'private MCP readiness')
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native draft')
        os.write(self.master, b'\r')
        self.wait(lambda screen: 'Do you want to proceed?' in screen
                  and self.state(self.pane) == 'waiting', 'real pending approval/waiting')
        self.assertNotIn('tools/call', self.methods())
        requests_before = list(self.requests)
        self.pump(.2)
        waiting_since = self.state(self.pane, '@bootstrap_agent_since')
        # This native dialog explicitly advertises Esc. Ctrl+C leaves the
        # approval pending; it must neither approve nor clear waiting state.
        os.write(self.master, b'\x03')
        self.pump(.3)
        self.assertIn('Do you want to proceed?', self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        self.assertEqual(self.state(self.pane), 'waiting')
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), waiting_since)
        self.assertNotIn('tools/call', self.methods())
        os.write(self.master, b'\x1b')
        self.wait(lambda screen: 'Do you want to proceed?' not in screen
                  and self.state(self.pane) == '', 'approval interrupted and status cleared')
        self.pump(.3)
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), '')
        self.assertNotIn('tools/call', self.methods(), 'interrupted approval must not execute')
        self.assertIsNone(self.received_result, 'interrupted approval must not resume the model')
        self.assertEqual(self.requests, requests_before, 'cancellation must not send another gateway request')
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
