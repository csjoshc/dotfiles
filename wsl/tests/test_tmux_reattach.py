"""Reattaching real tmux clients must preserve manual shells and draft input."""
import fcntl
import os
import pty
import select
import signal
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


class TmuxReattachTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix='bootstrap-reattach-')
        self.addCleanup(temporary.cleanup)
        self.home = temporary.name
        self.socket = str(Path(self.home) / 'socket')
        self.env = dict(os.environ, HOME=self.home, TERM='xterm-256color',
                        TMUX='', TMUX_PANE='')
        self.clients = []
        self.addCleanup(self.close_clients)
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.tmux('-f', str(ROOT / 'lib/tmux/base.conf'), 'new-session', '-d',
                  '-s', 'manual', '-c', self.home, '/bin/bash --noprofile --norc -i')
        self.tmux('source-file', str(ROOT / 'lib/tmux/base.conf'))
        self.pane = self.tmux('new-window', '-t', 'manual:', '-P', '-F', '#{pane_id}',
                              '-c', self.home, '/bin/bash --noprofile --norc -i').stdout.strip()

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', self.socket, *args], env=self.env,
                              capture_output=True, text=True, check=check, timeout=5)

    def close_clients(self):
        for master, process in self.clients:
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGKILL)
                process.wait(timeout=3)
            os.close(master)

    def drain(self):
        for master, _ in self.clients:
            while select.select([master], [], [], 0)[0]:
                try:
                    os.read(master, 65536)
                except OSError:
                    break

    def until(self, condition):
        deadline = time.monotonic() + 4
        while time.monotonic() < deadline:
            self.drain()
            if condition():
                return
            time.sleep(.02)
        self.fail('private tmux reattach condition timed out')

    def snapshot(self):
        return self.tmux('list-panes', '-a', '-F',
                         '#{window_id}|#{pane_id}|#{pane_pid}|#{pane_current_path}').stdout

    def capture(self):
        return self.tmux('capture-pane', '-p', '-S', '-', '-t', self.pane).stdout

    @pytest.mark.slow
    def test_repeated_attach_preserves_two_home_shells_and_unsubmitted_draft(self):
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane,
                                    '#{pane_current_command}').stdout.strip() == 'bash')
        baseline = self.snapshot()
        self.assertEqual(len(baseline.splitlines()), 2)
        self.assertTrue(all(row.endswith('|' + self.home) for row in baseline.splitlines()))
        for cycle in range(3):
            master, slave = pty.openpty()
            fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 100, 800, 480))
            try:
                process = subprocess.Popen(
                    ['tmux', '-S', self.socket, 'attach-session', '-t', 'manual'],
                    env=self.env, stdin=slave, stdout=slave, stderr=slave,
                    start_new_session=True)
            finally:
                os.close(slave)
            self.clients.append((master, process))
            self.until(lambda process=process: str(process.pid) in self.tmux(
                'list-clients', '-F', '#{client_pid}').stdout.splitlines())
            self.until(lambda master=master: not termios.tcgetattr(master)[3] & termios.ICANON)
            if cycle == 0:
                os.write(master, b"printf '%s\\n' 'DRAFT-SURVIVED'")
                self.until(lambda: "'DRAFT-SURVIVED'" in self.capture())
            self.assertEqual(self.snapshot(), baseline)
            if cycle == 2:
                # Cover the source Mac pruner's delayed five-second sweep window.
                deadline = time.monotonic() + 5.2
                while time.monotonic() < deadline:
                    self.drain()
                    time.sleep(.02)
                self.assertEqual(self.snapshot(), baseline)
                self.assertNotIn('DRAFT-SURVIVED', self.capture().splitlines())
                os.write(master, b'\r')
                self.until(lambda: 'DRAFT-SURVIVED' in self.capture().splitlines())
            rows = self.tmux('list-clients', '-F', '#{client_pid}|#{client_name}').stdout.splitlines()
            client = next(row.split('|', 1)[1] for row in rows
                          if row.startswith(str(process.pid) + '|'))
            self.tmux('detach-client', '-t', client)
            self.until(lambda process=process: process.poll() is not None)
            self.assertEqual(process.returncode, 0)
            self.assertEqual(self.snapshot(), baseline)


if __name__ == '__main__':
    unittest.main()
