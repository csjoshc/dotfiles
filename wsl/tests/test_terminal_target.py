"""Native shell ownership metadata comes from its real private controlling PTY."""
import fcntl
import os
import pty
import select
import signal
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class TerminalTargetTests(unittest.TestCase):
    def read(self, master):
        result = b''
        while select.select([master], [], [], .05)[0]:
            try:
                result += os.read(master, 65536)
            except OSError:
                break
        return result

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap tty owner ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.count = 0
        self.masters = {}
        tools = self.root / 'bin'
        tools.mkdir()
        for name in ('starship', 'fzf', 'zoxide'):
            command = tools / name
            command.write_text('#!/bin/sh\nexit 0\n')
            command.chmod(0o755)

    def shell(self, session='native-test', tmux=''):
        self.count += 1
        report = self.root / f'report{self.count}'
        master, slave = pty.openpty()
        tty = os.ttyname(slave)
        self.addCleanup(os.close, master)
        env = dict(os.environ, HOME=str(self.root), PATH=str(self.root / 'bin') + ':/usr/bin:/bin',
                   WT_SESSION=session, TMUX=tmux, TMUX_PANE='%9' if tmux else '',
                   BOOTSTRAP_TERMINAL_TARGET='stale-parent-target')
        process = subprocess.Popen(['zsh', '-dfc',
            'source "$1"; _bootstrap_initial_pane_context; print -r -- "${BOOTSTRAP_TERMINAL_TARGET-}" > "$2"; read -r answer',
            'test', str(ROOT / 'wsl/zshrc'), str(report)], env=env, cwd=self.root,
            stdin=slave, stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
            preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        def close():
            if process.returncode is None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            process.communicate(timeout=5)
        self.addCleanup(close)
        self.masters[process.pid] = master
        deadline = time.monotonic() + 8
        while not report.exists() and time.monotonic() < deadline:
            self.assertIsNone(process.poll(), 'private shell exited before publishing')
            time.sleep(.02)
        self.assertTrue(report.exists(), 'private shell did not publish its target')
        self.assertFalse(select.select([process.stdout], [], [], 0)[0], 'metadata must not leak to shell stdout')
        return process, tty, report.read_text().strip()

    def test_new_native_shells_publish_distinct_process_and_terminal_owners(self):
        identities = []
        for _ in range(2):
            process, tty, token = self.shell()
            fields = token.split(':')
            self.assertEqual(fields[0], 'v1')
            self.assertEqual(int(fields[1]), process.pid)
            self.assertGreater(int(fields[2]), 0, 'include process start time to reject PID reuse')
            self.assertEqual('/dev/pts/' + fields[3], tty)
            self.assertEqual(fields[4], 'native-test')
            identities.append(token)
        self.assertNotEqual(*identities)

    def test_tmux_and_non_windows_shells_discard_inherited_native_targets(self):
        for session, tmux in (('', ''), ('native-test', '/tmp/missing-bootstrap-tmux,0,0')):
            with self.subTest(session=session, tmux=tmux):
                _, _, token = self.shell(session, tmux)
                self.assertEqual(token, '')

    def test_background_process_without_a_controlling_terminal_cannot_publish(self):
        owner = subprocess.Popen(['sleep', '120'], stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            result = subprocess.run(['python3', str(ROOT / 'wsl/terminal_target.py'), str(owner.pid)],
                                    env=dict(os.environ, WT_SESSION='native-test', TMUX=''),
                                    capture_output=True, text=True, timeout=5)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, '')
            self.assertIn('not its controlling terminal', result.stderr)
        finally:
            owner.terminate()
            owner.wait(timeout=5)

    def test_shell_cleanup_terminates_owned_startup_children(self):
        fzf = self.root / 'bin/fzf'
        fzf.write_text('#!/bin/sh\n(trap "" HUP TERM; exec sleep 60) </dev/null >/dev/null 2>&1 &\n'
                       'printf "%s\\n" "$!" > "$HOME/startup-child.pid"\n')
        process, _, _ = self.shell()
        child = int((self.root / 'startup-child.pid').read_text())
        child_fd = os.pidfd_open(child)  # type: ignore[attr-defined]  # Linux only
        try:
            self.assertEqual(os.getpgid(child), os.getpgid(process.pid))
            self.assertTrue(self.doCleanups())  # type: ignore[func-returns-value]  # returns a bool at runtime
            self.assertTrue(select.select([child_fd], [], [], 2)[0], 'startup child survived shell cleanup')
        finally:
            try:
                signal.pidfd_send_signal(child_fd, signal.SIGKILL)  # type: ignore[attr-defined]  # Linux only
            except ProcessLookupError:
                pass
            os.close(child_fd)


if __name__ == '__main__':
    unittest.main()
