"""Actual Chafa SIXEL output on a private Linux terminal, without GUI claims."""
import fcntl
import json
import os
import pty
import re
import select
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time
import unittest
import zlib
from pathlib import Path
from typing import cast

ROOT = Path(__file__).resolve().parents[2]


def write_png(path):
    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data))
    path.write_bytes(b'\x89PNG\r\n\x1a\n' +
                     chunk(b'IHDR', struct.pack('>IIBBBBB', 8, 6, 8, 2, 0, 0, 0)) +
                     chunk(b'IDAT', zlib.compress((b'\0' + b'\xff\0\0' * 8) * 6)) +
                     chunk(b'IEND', b''))


class InlineImageTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which('tmux') and shutil.which('chafa'), 'requires real tmux and Chafa')
    def test_watch_passes_sixel_through_zero_pixel_tmux_and_restores_pane(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap-passthrough-') as temp:
            root = Path(temp)
            image = root / 'red.png'
            write_png(image)
            socket = root / 'tmux.sock'
            env = dict(os.environ, TERM='xterm-256color', TMUX='', TMUX_PANE='')

            def tmux(*arguments):
                return subprocess.check_output(['tmux', '-S', str(socket), *arguments],
                                               env=env, text=True, timeout=5).strip()

            driver = root / 'driver.py'
            driver.write_text(
                'import json, os, subprocess, sys, termios, time\n'
                'from pathlib import Path\n'
                'root = Path(sys.argv[1])\n'
                'for phase in (1, 2, 3):\n'
                '    while not (root / f"go{phase}").exists(): time.sleep(.01)\n'
                '    before = termios.tcgetattr(0)\n'
                '    result = subprocess.run([sys.executable, sys.argv[2], "--watch", str(root / "red.png")])\n'
                '    (root / "result.tmp").write_text(json.dumps({"code": result.returncode, '
                '"tty_restored": termios.tcgetattr(0) == before}))\n'
                '    (root / "result.tmp").replace(root / f"result{phase}")\n'
                'time.sleep(60)\n')
            master, slave = pty.openpty()
            original_outer = termios.tcgetattr(slave)
            client = None
            try:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 0, 0))
                tmux('-f', '/dev/null', 'new-session', '-d', '-x', '80', '-y', '24', '-s', 'image',
                     sys.executable, str(driver), temp, str(ROOT / 'wsl/inline-image.py'))
                pane = tmux('display-message', '-p', '-t', 'image', '#{pane_id}')
                tmux('set-option', '-w', '-t', pane, 'allow-passthrough', 'off')
                self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), '')
                client = subprocess.Popen(['tmux', '-S', str(socket), 'attach-session', '-t', 'image'],
                                          stdin=slave, stdout=slave, stderr=subprocess.PIPE, env=env)
                deadline = time.monotonic() + 5
                while tmux('display-message', '-p', '-t', pane, '#{session_attached}') != '1':
                    self.assertLess(time.monotonic(), deadline, 'private client did not attach')
                    time.sleep(.01)
                self.assertEqual(tmux('display-message', '-p', '-t', pane,
                                      '#{client_cell_width},#{client_cell_height}'), '0,0')
                (root / 'go1').touch()
                output = b''
                deadline = time.monotonic() + 8
                while time.monotonic() < deadline:
                    if select.select([master], [], [], .1)[0]:
                        output += os.read(master, 65536)
                        if re.search(rb'\x1bP[0-9;]*q.*?\x1b\\', output, re.DOTALL):
                            break
                self.assertRegex(output, rb'\x1bP[0-9;]*q', 'SIXEL must reach the outer terminal')
                self.assertIn(b';2;100;0;0', output)
                self.assertNotIn(b'SIXEL IMAGE', output)
                self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), 'on')
                os.write(master, b'q')
                deadline = time.monotonic() + 5
                while not (root / 'result1').exists():
                    self.assertLess(time.monotonic(), deadline, 'viewer did not exit after q')
                    time.sleep(.01)
                self.assertEqual(json.loads((root / 'result1').read_text()), {'code': 0, 'tty_restored': True})
                self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), '')
                self.assertEqual(tmux('show-options', '-wqv', '-t', pane, 'allow-passthrough'), 'off')
                # Encoder failure must restore an explicit local value exactly, too.
                tmux('set-option', '-p', '-t', pane, 'allow-passthrough', 'all')
                image.write_bytes(b'not a PNG')
                (root / 'go2').touch()
                deadline = time.monotonic() + 5
                while not (root / 'result2').exists():
                    self.assertLess(time.monotonic(), deadline, 'encoder failure did not exit')
                    time.sleep(.01)
                failed = json.loads((root / 'result2').read_text())
                self.assertNotEqual(failed['code'], 0)
                self.assertTrue(failed['tty_restored'])
                self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), 'all')
                # Ordinary process termination must unwind pane and TTY ownership.
                write_png(image)
                (root / 'go3').touch()
                deadline = time.monotonic() + 5
                while tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough') != 'on':
                    self.assertLess(time.monotonic(), deadline, 'viewer did not enter passthrough')
                    time.sleep(.01)
                pane_pid = tmux('display-message', '-p', '-t', pane, '#{pane_pid}')
                child = subprocess.check_output(['pgrep', '-P', pane_pid], text=True).strip()
                os.kill(int(child), signal.SIGTERM)
                deadline = time.monotonic() + 5
                while not (root / 'result3').exists():
                    self.assertLess(time.monotonic(), deadline, 'terminated viewer did not exit')
                    time.sleep(.01)
                self.assertTrue(json.loads((root / 'result3').read_text())['tty_restored'])
                self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), 'all')
                # A copied tmux environment cannot authorize mutation from another TTY.
                foreign_master, foreign_slave = pty.openpty()
                try:
                    foreign_env = dict(env, TMUX=tmux('display-message', '-p', '-t', pane,
                                                   '#{socket_path},#{pid},0'), TMUX_PANE=pane)
                    result = subprocess.run([sys.executable, str(ROOT / 'wsl/inline-image.py'),
                                             '--watch', str(image)], env=foreign_env,
                                            stdin=foreign_slave, stdout=foreign_slave,
                                            stderr=subprocess.PIPE, timeout=5)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b'does not match', result.stderr)
                    self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), 'all')
                finally:
                    os.close(foreign_slave)
                    os.close(foreign_master)
                # Input ownership alone cannot authorize writes to another TTY.
                pane_fd = os.open(tmux('display-message', '-p', '-t', pane, '#{pane_tty}'), os.O_RDWR)
                other_master, other_slave = pty.openpty()
                try:
                    result = subprocess.run([sys.executable, str(ROOT / 'wsl/inline-image.py'),
                                             '--watch', str(image)], env=foreign_env,
                                            stdin=pane_fd, stdout=other_slave,
                                            stderr=subprocess.PIPE, timeout=5)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b'does not match', result.stderr)
                    self.assertEqual(tmux('show-options', '-pqv', '-t', pane, 'allow-passthrough'), 'all')
                finally:
                    os.close(pane_fd)
                    os.close(other_slave)
                    os.close(other_master)
                tmux('detach-client', '-s', 'image')
                _, error = client.communicate(timeout=5)
                self.assertEqual(client.returncode, 0, error)
                self.assertEqual(termios.tcgetattr(slave), original_outer)
            finally:
                subprocess.run(['tmux', '-S', str(socket), 'kill-server'], env=env,
                               capture_output=True, timeout=5)
                if client is not None:
                    if client.poll() is None:
                        client.kill()
                    client.communicate(timeout=5)
                os.close(slave)
                os.close(master)

    @unittest.skipUnless(shutil.which('chafa'), 'requires the real Linux Chafa encoder')
    def test_watch_redraws_after_resize_and_restores_terminal_on_exit(self):
        def read_frame(master):
            output = b''
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline:
                if select.select([master], [], [], .1)[0]:
                    output += os.read(master, 65536)
                    if re.search(rb'\x1bP[0-9;]*q.*?\x1b\\', output, re.DOTALL):
                        return output
            self.fail(f'no complete SIXEL frame within 8 seconds: {output[-400:]!r}')

        with tempfile.TemporaryDirectory(prefix='bootstrap viewer ') as temp:
            image = Path(temp) / '- café $(touch BAD).png'
            write_png(image)
            for exit_input in (b'q', b'\x1b', signal.SIGINT):
                with self.subTest(exit_input=exit_input):
                    master, slave = pty.openpty()
                    original = termios.tcgetattr(slave)
                    proc = None
                    try:
                        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 640, 384))
                        proc = subprocess.Popen(
                            [sys.executable, str(ROOT / 'wsl/inline-image.py'), '--watch', image.name, temp],
                            cwd=temp, env=dict(os.environ, TERM='xterm-256color'),
                            stdin=slave, stdout=slave, stderr=subprocess.PIPE)
                        first = read_frame(master)
                        self.assertIn(b';2;100;0;0', first)
                        self.assertIsNone(proc.poll(), 'viewer must remain alive for pane resize')
                        during = termios.tcgetattr(slave)
                        self.assertFalse(during[3] & (termios.ICANON | termios.ECHO))
                        self.assertTrue(during[3] & termios.ISIG, 'Ctrl+C must retain ordinary signal handling')
                        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 40, 120, 960, 640))
                        os.kill(proc.pid, signal.SIGWINCH)
                        second = read_frame(master)
                        raster = rb'\"[0-9]+;[0-9]+;([0-9]+);([0-9]+)'
                        initial_size = cast(re.Match[bytes], re.search(raster, first))
                        resized = cast(re.Match[bytes], re.search(raster, second))
                        self.assertIsNotNone(initial_size)
                        self.assertIsNotNone(resized)
                        self.assertGreater(int(resized[1]), int(initial_size[1]))
                        self.assertGreater(int(resized[2]), int(initial_size[2]))
                        if isinstance(exit_input, bytes):
                            os.write(master, exit_input)
                        else:
                            os.kill(proc.pid, exit_input)
                        _, error = proc.communicate(timeout=5)
                        if isinstance(exit_input, bytes):
                            self.assertEqual(proc.returncode, 0, error)
                        else:
                            self.assertEqual(proc.returncode, 130, error)
                            self.assertNotIn(b'Traceback', error)
                        self.assertEqual(termios.tcgetattr(slave), original)
                        self.assertFalse((Path(temp) / 'BAD').exists())
                    finally:
                        if proc is not None:
                            if proc.poll() is None:
                                proc.kill()
                            proc.communicate(timeout=5)
                        os.close(slave)
                        os.close(master)

    @unittest.skipUnless(shutil.which('chafa'), 'requires the real Linux Chafa encoder')
    def test_real_encoder_renders_a_literal_unicode_path_to_a_terminal(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap inline ') as temp:
            image = Path(temp) / '- café $(touch BAD).png'
            write_png(image)
            slave: int | None
            master, slave = pty.openpty()
            try:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 640, 384))
                proc = subprocess.Popen([sys.executable, str(ROOT / 'wsl/inline-image.py'), image.name, temp],
                                        cwd=temp, env=dict(os.environ, TERM='xterm-256color'),
                                        stdin=subprocess.DEVNULL, stdout=slave, stderr=subprocess.PIPE)
                _, error = proc.communicate(timeout=8)
                self.assertEqual(proc.returncode, 0, error)
                os.close(slave)
                slave = None
                output = b''
                while select.select([master], [], [], .1)[0]:
                    try:
                        output += os.read(master, 65536)
                    except OSError:
                        break
                self.assertRegex(output, rb'\x1bP[0-9;]*q')
                self.assertIn(b';2;100;0;0', output)
                self.assertIn(b'\x1b\\', output)
                raster = cast(re.Match[bytes], re.search(rb'\"[0-9]+;[0-9]+;([0-9]+);([0-9]+)', output))
                self.assertIsNotNone(raster, 'SIXEL must declare its actual raster dimensions')
                self.assertGreater(int(raster[1]), 100, 'small diagrams should expand to the pane')
                self.assertGreater(int(raster[2]), 100)
                self.assertFalse((Path(temp) / 'BAD').exists())
            finally:
                if slave is not None:
                    os.close(slave)
                os.close(master)

    def test_redirected_output_does_not_emit_image_controls(self):
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / 'red.png'
            write_png(image)
            for options in ([], ['--watch']):
                with self.subTest(options=options):
                    result = subprocess.run([sys.executable, str(ROOT / 'wsl/inline-image.py'),
                                             *options, str(image)], capture_output=True, timeout=5)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, b'')
                    self.assertIn(b'run in a terminal', result.stderr)

    @unittest.skipUnless(shutil.which('chafa'), 'requires the real Linux Chafa encoder')
    def test_watch_restores_terminal_after_encoder_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            image = Path(temp) / 'broken.png'
            image.write_bytes(b'not a PNG')
            master, slave = pty.openpty()
            original = termios.tcgetattr(slave)
            try:
                fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 80, 640, 384))
                result = subprocess.run([sys.executable, str(ROOT / 'wsl/inline-image.py'),
                                         '--watch', str(image)], stdin=slave, stdout=slave,
                                        stderr=subprocess.PIPE, timeout=5)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(b'inline-image:', result.stderr)
                self.assertEqual(termios.tcgetattr(slave), original)
                output = b''
                while select.select([master], [], [], .1)[0]:
                    output += os.read(master, 65536)
                self.assertIn(b'\x1b[?1049h', output)
                self.assertTrue(output.endswith(b'\x1b[?1049l'), output)
            finally:
                os.close(slave)
                os.close(master)


if __name__ == '__main__':
    unittest.main()
