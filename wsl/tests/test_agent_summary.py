"""Aggregate status from real pane options across a disposable tmux server."""
import subprocess
import unittest

import test_shell as support


class AgentSummaryTests(unittest.TestCase):
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux

    def summary(self):
        return subprocess.run(['python3', str(support.ROOT / 'wsl/agent-summary.py')],
                              env=self.env, capture_output=True, text=True)

    def test_counts_all_panes_and_refreshes_after_clear(self):
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', 'waiting')
        for state in ('waiting', 'done', 'processing', 'error', 'idle'):
            pane = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
            self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent', state)
        result = self.summary()
        self.assertEqual(result.returncode, 0, result.stderr)
        for text in ('2 waiting', '1 done', '1 processing', '1 error'):
            self.assertIn(text, result.stdout)
        self.assertNotIn('idle', result.stdout)
        self.tmux('set-option', '-pu', '-t', self.pane, '@bootstrap_agent')
        result = self.summary()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('1 waiting', result.stdout)
        self.assertNotIn('2 waiting', result.stdout)

    def test_no_states_produces_no_badges(self):
        result = self.summary()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), '')


if __name__ == '__main__':
    unittest.main()
