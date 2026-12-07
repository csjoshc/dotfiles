"""The WezTerm bridge only writes to a shell's real, still-live controlling PTY."""
import fcntl
import os
import pty
import signal
import subprocess
import sys
import termios
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "lib"))
from terminal_target import open_shell, shell_identity  # noqa: E402


class TerminalTargetTests(unittest.TestCase):
    def owner(self):
        """A process whose stdin is its own controlling PTY, like a shell in a WezTerm pane."""
        master, slave = pty.openpty()
        self.addCleanup(os.close, master)
        tty = os.ttyname(slave)
        process = subprocess.Popen(['sleep', '120'], stdin=slave, start_new_session=True,
                                   preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        self.addCleanup(process.wait, 5)
        self.addCleanup(process.send_signal, signal.SIGKILL)
        return process, tty

    def test_identity_names_the_controlling_pty_and_start_time(self):
        process, tty = self.owner()
        start, found = shell_identity(process.pid)
        self.assertEqual(found, tty)
        self.assertGreater(int(start), 0, 'start time rejects a reused PID')

    def test_open_shell_holds_the_verified_pty_and_rejects_a_stale_identity(self):
        process, tty = self.owner()
        start, _ = shell_identity(process.pid)
        fd = open_shell(process.pid, start, tty)
        try:
            self.assertEqual(os.fstat(fd).st_rdev, os.stat(tty).st_rdev)
        finally:
            os.close(fd)
        with self.assertRaisesRegex(ValueError, 'stale or mismatched'):
            open_shell(process.pid, str(int(start) + 1), tty)

    def test_background_process_without_a_controlling_terminal_is_rejected(self):
        owner = subprocess.Popen(['sleep', '120'], stdin=subprocess.DEVNULL, start_new_session=True)
        try:
            with self.assertRaisesRegex(ValueError, 'not its controlling terminal'):
                shell_identity(owner.pid)
        finally:
            owner.terminate()
            owner.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
