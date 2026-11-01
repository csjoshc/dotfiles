"""Exercise configured sendInput bytes in a real zsh editor over a disposable PTY."""
import json
import os
import select
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == 'posix' and shutil.which('zsh'), 'requires Linux zsh and PTYs')
class TerminalInputTests(unittest.TestCase):
    def setUp(self):
        import pty
        self.temp = tempfile.TemporaryDirectory(prefix='bootstrap input ')
        self.addCleanup(self.temp.cleanup)
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        self.proc = subprocess.Popen(['zsh', '-dfi'], stdin=slave, stdout=slave, stderr=slave,
                                     start_new_session=True,
                                     env=dict(os.environ, HOME=self.temp.name, ZDOTDIR=self.temp.name,
                                              TERM='xterm-256color'))
        os.close(slave)
        self.addCleanup(self.stop)
        self.send(b"PS1=''; bindkey -e; capture_buffer() { print -r -- __BUFFER__${BUFFER}__END__; zle .kill-whole-line; }; zle -N capture_buffer; bindkey '^]' capture_buffer; print -r -- '__'READY'__'\n")
        self.read_until(b'__READY__\r\n')

    def stop(self):
        os.killpg(self.proc.pid, signal.SIGHUP)
        try:
            self.proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait(timeout=3)

    def send(self, data):
        os.write(self.master, data)

    def read_until(self, expected):
        output = b''
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            ready, _, _ = select.select([self.master], [], [], .1)
            if ready:
                try:
                    output += os.read(self.master, 65536)
                except OSError:
                    break
                if expected in output:
                    return output
        self.fail(f'Expected {expected!r} from zsh; got {output!r}')

    def check_edit(self, action_id, before, after, prefix=b''):
        bindings = {b['id']: b for b in json.loads((ROOT / 'windows/terminal.json').read_text())['bindings']}
        self.assertIn(action_id, bindings, 'missing terminal editing action')
        action = bindings[action_id]['command']
        self.assertEqual(action['action'], 'sendInput')
        self.send(before.encode() + prefix + action['input'].encode() + b'X\x1d')
        self.read_until(b'__BUFFER__' + after.encode() + b'__END__')

    def test_wordback_moves_over_a_word_in_real_zsh(self):
        self.check_edit('Bootstrap.WordBack', 'one two', 'one Xtwo')

    def test_wordforward_moves_over_a_word_in_real_zsh(self):
        # zsh forward-word (the Mac ESC-f binding) moves to the next word start.
        self.check_edit('Bootstrap.WordForward', 'one two', 'one Xtwo', prefix=b'\x01')

    def test_worddelete_removes_previous_word_in_real_zsh(self):
        self.check_edit('Bootstrap.WordDelete', 'one two', 'one X')


if __name__ == '__main__':
    unittest.main()
