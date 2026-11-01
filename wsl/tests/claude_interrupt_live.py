# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Native user interruption must clear only the interrupted main pane's status."""
import os
import threading
import unittest

import claude_hooks_live as support


class ClaudeInterrupt(support.ClaudeHookFixture):
    prompt = 'private interruption status proof'

    def launch_options(self, config):
        options = super().launch_options(config)
        self.debug_log = self.root / 'mod-debug.log'
        return [*options, '--setting-sources', 'user', '--debug-file', str(self.debug_log)]

    def write_provider_response(self, handler, body):
        try:
            return super().write_provider_response(handler, body)
        except (BrokenPipeError, ConnectionResetError):
            texts = [part.get('text') for message in body.get('messages', [])
                     if message.get('role') == 'user'
                     for part in (message.get('content') if isinstance(message.get('content'), list)
                                  else [{'text': message.get('content')}])]
            if self.prompt in texts:
                self.cancelled_request.set()

    def test_actual_ctrl_c_interrupt_clears_only_its_own_processing_status(self):
        self.cancelled_request = threading.Event()
        self.provider_gate = threading.Event()
        self.addCleanup(self.provider_gate.set)
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 60').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'idle')
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent_since', '123')
        os.write(self.master, self.prompt.encode())
        self.wait(lambda screen: self.prompt in screen, 'native draft')
        os.write(self.master, b'\r')
        self.wait(lambda _screen: self.prompt in self.submitted and self.state(self.pane) == 'processing',
                  'held real native request/processing')
        os.write(self.master, b'\x03')
        self.pump(.3)
        self.provider_gate.set()
        self.wait(lambda screen: self.cancelled_request.is_set() and self.prompt in screen,
                  'actual native Ctrl+C closes its request and restores the draft')
        self.assertEqual(self.state(self.pane), '', 'interrupted main turn must not remain processing')
        self.assertEqual(self.state(self.pane, '@bootstrap_agent_since'), '')
        self.assertEqual(self.state(other), 'idle')
        self.assertEqual(self.state(other, '@bootstrap_agent_since'), '123')


if __name__ == '__main__':
    unittest.main()
