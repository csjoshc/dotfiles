"""The status bar's agent counts, from real pane options across a disposable tmux server."""
import unittest

import test_shell as support


class AgentSummaryTests(unittest.TestCase):
    pane: str
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux

    def summary(self):
        return self.tmux('display-message', '-p', '-t', self.pane, '#{E:status-right}').stdout

    def test_counts_panes_in_every_session_and_refreshes_after_clear(self):
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', 'waiting')
        for state in ('waiting', 'done', 'processing', 'error', 'idle'):
            pane = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
            self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent', state)
        other = self.tmux('new-session', '-d', '-P', '-F', '#{pane_id}', '-s', 'other', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-p', '-t', other, '@bootstrap_agent', 'done')
        summary = self.summary()
        for text in ('2 waiting', '2 done', '1 processing', '1 error'):
            self.assertIn(text, summary)
        self.assertNotIn('idle', summary)
        self.tmux('set-option', '-pu', '-t', self.pane, '@bootstrap_agent')
        self.assertIn('1 waiting', self.summary())

    def test_no_states_produces_no_badges(self):
        self.assertRegex(self.summary(), r'^\S+ \d\d:\d\d$')


if __name__ == '__main__':
    unittest.main()
