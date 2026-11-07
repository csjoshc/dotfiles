"""Real notify/tmux/PTY flow, replacing only the final Windows delivery module."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import test_toast_policy as support

if TYPE_CHECKING:
    import tempfile

ROOT = support.ROOT


class AgentToastTests(unittest.TestCase):
    tmp: tempfile.TemporaryDirectory[str]
    pane: str
    env: dict[str, str]
    tmux = support.ToastPolicyTests.tmux
    close_clients = support.ToastPolicyTests.close_clients
    until = support.ToastPolicyTests.until
    attach = support.ToastPolicyTests.attach
    focus = support.ToastPolicyTests.focus
    state = support.ToastPolicyTests.state

    def setUp(self):
        support.ToastPolicyTests.setUp(self)
        self.fixture = Path(self.tmp.name) / 'helpers'
        self.fixture.mkdir()
        for name in ('notify.sh', 'pane-context.py', 'project_label.py', 'toast_policy.py', 'toast_agent.py'):
            source = ROOT / 'wsl' / name
            if source.exists():
                shutil.copy2(source, self.fixture / name)
        self.records = Path(self.tmp.name) / 'delivery.jsonl'
        (self.fixture / 'toast.py').write_text('''import json, os, time
from pathlib import Path
def send_toast(title, message, tag):
    with Path(os.environ['TEST_TOAST_RECORD']).open('a') as stream:
        stream.write(json.dumps([title,message,tag])+'\\n')
    if os.environ.get('TEST_TOAST_FAIL'):
        raise RuntimeError('controlled Windows delivery failure')
    time.sleep(1.6)
    Path(os.environ['TEST_TOAST_RECORD']+'.finished').write_text('done')
''')
        self.env.update(TMUX_PANE=self.pane, WT_SESSION='private-test-window', TEST_TOAST_RECORD=str(self.records),
                        BOOTSTRAP_AGENT_NAME='OMP', BOOTSTRAP_AGENT_TASK='Review <literal> 漢字')
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.fixture), 'sleep 120')
        self.addCleanup(self.wait_delivery)

    def wait_delivery(self):
        if self.records.exists() and not self.env.get('TEST_TOAST_FAIL'):
            deadline = time.monotonic() + 3
            while not Path(str(self.records) + '.finished').exists() and time.monotonic() < deadline:
                time.sleep(.02)

    def notify(self, state='waiting', env=None):
        started = time.monotonic()
        result = subprocess.run(['bash', str(self.fixture / 'notify.sh'), state],
            env=env or self.env, cwd=self.fixture, capture_output=True, text=True, timeout=3)
        self.assertEqual(result.returncode, 0, result.stderr)
        return time.monotonic() - started

    @pytest.mark.slow
    def test_hook_returns_before_slow_delivery_and_repeated_state_does_not_repeat(self):
        self.focus(self.attach(), False)
        elapsed = self.notify()
        self.assertLess(elapsed, 1.2, 'agent hook waited for the slow Windows boundary')
        self.until(self.records.exists)
        self.assertFalse(Path(str(self.records) + '.finished').exists())
        first = json.loads(self.records.read_text().splitlines()[0])
        self.assertEqual(first[:2], ['Agent is waiting', 'OMP · helpers · Review <literal> 漢字'])
        self.assertRegex(first[2], r'^[a-f0-9]{16}$')
        self.notify()
        self.wait_delivery()
        self.assertEqual(len(self.records.read_text().splitlines()), 1)
        self.until(lambda: self.tmux(
            'show-options', '-pv', '-t', self.pane, '@bootstrap_toast_delivery',
            check=False).stdout.startswith('sent:waiting:'))
        self.assertTrue(self.tmux('show-options', '-pv', '-t', self.pane,
                                 '@bootstrap_toast_delivery').stdout.startswith('sent:waiting:'))

    @pytest.mark.slow
    def test_focused_event_then_focus_loss_does_not_deliver_late(self):
        client = self.attach()
        self.notify()
        self.focus(client, False)
        self.notify()
        self.assertFalse(self.records.exists())
        self.notify('processing')
        self.notify('done')
        self.until(self.records.exists)
        self.assertEqual(json.loads(self.records.read_text().splitlines()[0])[0], 'Agent finished')

    def test_delivery_failure_is_recorded_without_breaking_hook_or_retrying(self):
        self.env['TEST_TOAST_FAIL'] = '1'
        self.focus(self.attach(), False)
        self.notify()
        self.until(lambda: 'RuntimeError' in self.tmux('show-options', '-pv', '-t', self.pane,
                                                     '@bootstrap_toast_error', check=False).stdout)
        self.notify()
        self.assertEqual(len(self.records.read_text().splitlines()), 1)
        self.assertEqual(self.tmux('show-options', '-pv', '-t', self.pane,
                                  '@bootstrap_agent').stdout.strip(), 'waiting')

    def test_non_windows_terminal_session_does_not_launch_windows_delivery(self):
        self.focus(self.attach(), False)
        self.notify(env=dict(self.env, WT_SESSION=''))
        self.assertFalse(self.records.exists())
        self.assertEqual(self.tmux('show-options', '-pv', '-t', self.pane,
                                  '@bootstrap_toast_observed', check=False).stdout, '')

    def test_background_worker_rechecks_focus_and_current_state(self):
        client = self.attach()
        self.focus(client, False)
        for cancel in ('focus', 'clear'):
            with self.subTest(cancel=cancel):
                self.focus(client, False)
                self.state()
                result = subprocess.run(['python3', str(self.fixture / 'toast_policy.py'), self.pane],
                    env=self.env, capture_output=True, text=True, timeout=3)
                self.assertEqual(result.stdout.strip(), 'waiting', result.stderr)
                token = self.tmux('show-options', '-pv', '-t', self.pane,
                                  '@bootstrap_toast_observed').stdout.strip()
                if cancel == 'focus':
                    self.focus(client, True)
                else:
                    self.tmux('set-option', '-pu', '-t', self.pane, '@bootstrap_agent')
                result = subprocess.run(['python3', str(self.fixture / 'toast_agent.py'),
                    '--deliver', self.pane, token], env=self.env, capture_output=True, text=True, timeout=3)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertFalse(self.records.exists())


if __name__ == '__main__':
    unittest.main()
