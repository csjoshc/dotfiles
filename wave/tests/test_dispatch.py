"""Shared notification routing keeps native Wave and nested tmux distinct."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == 'linux', 'requires Linux bash executable fixtures')
class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.calls = self.directory / 'calls.jsonl'
        for name in ('python3', 'tmux'):
            executable = self.directory / name
            executable.write_text('#!/usr/bin/python3\nimport json,os,sys\n'
                                  'with open(os.environ["CALLS"],"a") as f:\n'
                                  ' f.write(json.dumps(sys.argv)+"\\n")\n')
            executable.chmod(0o700)
        self.env = dict(os.environ, PATH=str(self.directory) + ':/usr/bin:/bin', CALLS=str(self.calls),
                        TMUX='', TMUX_PANE='', WEZTERM_PANE='', WT_SESSION='old-inherited-wt',
                        WAVETERM_BLOCKID='11111111-1111-4111-8111-111111111111',
                        WAVETERM_CONN='wsl://Ubuntu-24.04', BOOTSTRAP_WAVE_TARGET='frozen-generation')

    def run_notify(self, state='waiting'):
        result = subprocess.run(['bash', str(ROOT / 'wsl/notify.sh'), state], env=self.env,
                                capture_output=True, text=True, timeout=5)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()] if self.calls.exists() else []
        return result, calls

    def test_native_wave_precedes_inherited_terminal_markers(self):
        result, calls = self.run_notify('ready')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(calls), 1)
        self.assertEqual([str(Path(calls[0][1]).resolve()), *calls[0][2:]],
                         [str(ROOT / 'wave/cli.py'), 'status', 'done'])

    def test_unregistered_wave_does_not_publish_to_another_frontend(self):
        self.env.pop('BOOTSTRAP_WAVE_TARGET')
        result, calls = self.run_notify()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('registered', result.stderr)
        self.assertEqual(calls, [])

    def test_nested_tmux_owns_notifications_instead_of_outer_wave_block(self):
        # red-first: exempt preservation of existing tmux precedence while adding Wave.
        self.env.update(TMUX='private-socket,123,0', TMUX_PANE='%17')
        result, calls = self.run_notify('clear')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[0][1:], ['set-option', '-pu', '-t', '%17', '@bootstrap_agent'])
        self.assertFalse(any('cli.py' in part for call in calls for part in call))

    def test_trial_adapter_uses_frozen_source_and_delegates_nested_tmux(self):
        adapter = ROOT / 'wave/notify.sh'
        result = subprocess.run(['bash', str(adapter), 'waiting'], env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        calls = [json.loads(line) for line in self.calls.read_text().splitlines()]
        self.assertEqual(calls[-1][1:], [str(ROOT / 'wave/cli.py'), 'status', 'waiting'])
        fallback = self.directory / '.local/state/dotfiles/wave/notify-fallback'
        fallback.parent.mkdir(parents=True)
        fallback.write_text('#!/bin/sh\nprintf "fallback:%s" "$1"\n')
        fallback.chmod(0o700)
        self.env.update(HOME=str(self.directory), TMUX='private-socket,123,0', TMUX_PANE='%17')
        result = subprocess.run(['bash', str(adapter), 'clear'], env=self.env,
                                capture_output=True, text=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout), (0, 'fallback:clear'))


if __name__ == '__main__':
    unittest.main()
