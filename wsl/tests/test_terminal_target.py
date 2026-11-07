"""Guard the PTY ownership helpers kept for native WezTerm/WSL bridging."""
import fcntl
import os
import pty
import select
import subprocess
import sys
import termios
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from terminal_target import open_shell, shell_identity  # noqa: E402


class TerminalTargetTests(unittest.TestCase):
    def test_live_controlling_tty_is_verified_before_bridge_writes(self):
        master, slave = pty.openpty()
        child = None
        try:
            tty = os.ttyname(slave)
            child = subprocess.Popen(['sleep', '120'], stdin=slave, stdout=slave, stderr=slave,
                                     start_new_session=True,
                                     preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
            start, found_tty = shell_identity(child.pid)
            self.assertEqual(found_tty, tty)
            fd = open_shell(child.pid, start, tty)
            try:
                os.write(fd, b'bridge-pty-test\n')
                self.assertTrue(select.select([master], [], [], 2)[0])
                self.assertIn(b'bridge-pty-test', os.read(master, 1024))
            finally:
                os.close(fd)
            with self.assertRaisesRegex(ValueError, 'stale or mismatched'):
                open_shell(child.pid, '0', tty)
        finally:
            if child is not None:
                child.terminate()
                child.wait(timeout=5)
            os.close(master)
            os.close(slave)

    def test_unowned_background_process_cannot_be_a_terminal_target(self):
        child = subprocess.Popen(['sleep', '120'], stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL, start_new_session=True)
        try:
            with self.assertRaises((OSError, ValueError)):
                shell_identity(child.pid)
            with self.assertRaises(ValueError):
                shell_identity(-1)
        finally:
            child.terminate()
            child.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
