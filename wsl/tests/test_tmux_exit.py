"""Actual tmux process-exit behavior, isolated from personal servers."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.slow  # every case drives a real tmux server for about 4 s
@unittest.skipUnless(shutil.which('tmux'), 'requires Linux tmux')
class TmuxExitTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap-exit-')
        self.addCleanup(temporary.cleanup)
        self.env = dict(os.environ, HOME=temporary.name)
        self.env.pop('TMUX', None)
        self.env.pop('TMUX_PANE', None)
        self.socket = 'bootstrap-exit-' + uuid.uuid4().hex
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.keeper = self.tmux(
            'new-session', '-d', '-s', 'exit-test', '-P', '-F', '#{pane_id}',
            '/bin/sleep 120').stdout.strip()

    def tmux(self, *args, check=True):
        return subprocess.run(
            ['tmux', '-L', self.socket, '-f', str(ROOT / 'lib/tmux/base.conf'), *args],
            env=self.env, text=True, capture_output=True, check=check, timeout=8)

    def panes(self):
        return self.tmux('list-panes', '-a', '-F',
                         '#{pane_id}|#{pane_dead}|#{pane_dead_status}').stdout.splitlines()

    def wait_for(self, predicate):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            value = predicate()
            if value:
                return value
            time.sleep(.03)
        self.fail('tmux exit condition timed out; panes: ' + repr(self.panes()))

    def dead(self, pane):
        # tmux 3.4 can leave a dead pane unreaped with no exit status, so the dead flag
        # is the observable; requiring the status races a delivery that may never come.
        return any(row.split('|')[:2] == [pane, '1'] for row in self.panes())

    def launch(self, command, split=False):
        return self.tmux(
            'split-window' if split else 'new-window', '-d', '-t',
            self.keeper if split else 'exit-test:',
            '-P', '-F', '#{pane_id}', command).stdout.strip()

    def test_failed_exit_retains_diagnostics_and_can_be_respawned(self):
        pane = self.launch("printf 'failed-command-diagnostic\\n'; sleep .15; exit 7")
        self.wait_for(lambda: self.dead(pane))
        captured = self.tmux('capture-pane', '-p', '-S', '-', '-t', pane).stdout
        self.assertIn('failed-command-diagnostic', captured)
        self.assertIn(self.keeper + '|0|', self.panes())
        self.tmux('respawn-pane', '-t', pane, '/bin/sleep 120')
        self.wait_for(lambda: pane + '|0|' in self.panes())
        self.tmux('kill-pane', '-t', pane)
        self.assertNotIn(pane, [row.split('|')[0] for row in self.panes()])
        self.assertIn(self.keeper + '|0|', self.panes())

    def test_clean_exit_closes_only_its_pane(self):
        pane = self.launch('sleep .15; exit 0', split=True)
        self.wait_for(lambda: pane not in [row.split('|')[0] for row in self.panes()])
        self.assertEqual(self.panes(), [self.keeper + '|0|'])

    def test_failed_split_retains_neighbor_and_explicit_close_still_works(self):
        pane = self.launch("printf 'split-failure\\n'; sleep .15; exit 23", split=True)
        self.wait_for(lambda: self.dead(pane))
        self.assertIn('split-failure', self.tmux('capture-pane', '-p', '-S', '-', '-t', pane).stdout)
        self.assertIn(self.keeper + '|0|', self.panes())
        self.tmux('kill-pane', '-t', pane)
        self.assertEqual(self.panes(), [self.keeper + '|0|'])


if __name__ == '__main__':
    unittest.main()
