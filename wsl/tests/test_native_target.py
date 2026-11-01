"""A detached notifier can write only to an explicitly verified live terminal."""
import fcntl
import os
import pty
import select
import subprocess
import termios
import unittest

import test_terminal_target as support


class NativeTargetTests(unittest.TestCase):
    setUp = support.TerminalTargetTests.setUp
    shell = support.TerminalTargetTests.shell

    def read(self, master):
        result = b''
        while select.select([master], [], [], .05)[0]:
            try:
                result += os.read(master, 65536)
            except OSError:
                break
        return result

    def notify(self, token, session='native-test', caller_tty=False):
        env = dict(os.environ, WT_SESSION=session, TMUX='', BOOTSTRAP_TERMINAL_TARGET=token,
                   BOOTSTRAP_AGENT_NAME='OpenCode')
        master, slave = pty.openpty() if caller_tty else (None, None)
        try:
            process = subprocess.Popen(['python3', str(support.ROOT / 'wsl/native-notify.py'), 'waiting'],
                                       cwd=self.root, env=env, stdin=slave if caller_tty else subprocess.DEVNULL,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                                       preexec_fn=(lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0)) if caller_tty else None)
            stdout, stderr = process.communicate(timeout=5)
            self.assertEqual(process.returncode, 0, stderr)
            self.assertEqual(stdout, b'')
            self.assertEqual(stderr, b'')
            return self.read(master) if caller_tty else b''
        finally:
            if slave is not None:
                os.close(slave)
                os.close(master)

    def test_detached_notifier_reaches_only_the_verified_terminal_not_its_own(self):
        owner, _, token = self.shell()
        neighbor, _, _ = self.shell()
        for process in (owner, neighbor):
            self.read(self.masters[process.pid])
        for caller_tty in (False, True):
            with self.subTest(caller_tty=caller_tty):
                self.assertEqual(self.notify(token, caller_tty=caller_tty), b'')
                output = self.read(self.masters[owner.pid])
                self.assertIn('[waiting] OpenCode · '.encode(), output)
                self.assertIn(b'\x1b]9;4;4;100\x07', output)
                self.assertEqual(self.read(self.masters[neighbor.pid]), b'')

    def test_invalid_targets_never_fall_back_to_the_callers_controlling_terminal(self):
        owner, _, token = self.shell()
        neighbor, tty, _ = self.shell()
        fields = token.split(':')
        stale_start = ':'.join([*fields[:2], str(int(fields[2]) + 1), *fields[3:]])
        wrong_tty = ':'.join([*fields[:3], tty.rsplit('/', 1)[1], fields[4]])
        for process in (owner, neighbor):
            self.read(self.masters[process.pid])
        for target, session in ((stale_start, 'native-test'), (wrong_tty, 'native-test'),
                                (token, 'different-session'), ('v1:not-a-pid', 'native-test')):
            with self.subTest(target=target, session=session):
                self.assertEqual(self.notify(target, session, caller_tty=True), b'')
                self.assertEqual(self.read(self.masters[owner.pid]), b'')
                self.assertEqual(self.read(self.masters[neighbor.pid]), b'')

    def test_closed_owner_is_silent_even_when_the_service_has_a_terminal(self):
        owner, _, token = self.shell()
        owner.terminate()
        owner.wait(timeout=5)
        self.assertEqual(self.notify(token, caller_tty=True), b'')


if __name__ == '__main__':
    unittest.main()
