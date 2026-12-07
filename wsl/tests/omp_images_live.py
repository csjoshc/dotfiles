"""Installed OMP TUI image acceptance on a private PTY; no provider request."""
import base64
import fcntl
import json
import os
import pty
import re
import select
import shlex
import shutil
import struct
import subprocess
import tempfile
import termios
import time
import unittest
import zlib
from pathlib import Path
from typing import cast


def red_png():
    def chunk(kind, data):
        return struct.pack('!I', len(data)) + kind + data + struct.pack('!I', zlib.crc32(kind + data))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!IIBBBBB', 8, 6, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress((b'\0' + b'\xff\0\0' * 8) * 6)) + chunk(b'IEND', b''))


def painted_colors(payload):
    """Read painted RGB colors, not unused palette declarations, in a SIXEL body.

    Solid-color fixture only; DEC VT330/VT340 manual chapter 14 defines the
    color selector, repeat and six-bit vertical raster commands used here.
    Unknown syntax and non-RGB palettes fail rather than weakening the oracle.
    """
    palette, painted = {}, set()
    selected = None
    while payload:
        token = re.match(rb'#[0-9]+(?:;[0-9]+)*|"[0-9;]+|![0-9]+[?-~]|[?-~$-]|\s+', payload)
        if token is None:
            raise ValueError(f'unsupported SIXEL data: {payload[:30]!r}')
        value = token[0]
        payload = payload[len(value):]
        if value.startswith(b'#'):
            values = [int(part) for part in value[1:].split(b';')]
            selected = values[0]
            if len(values) > 1:
                if len(values) != 5 or values[1] != 2 or any(v > 100 for v in values[2:]):
                    raise ValueError('expected RGB SIXEL palette')
                palette[selected] = tuple(values[2:])
        elif value.startswith(b'!') or 63 <= value[0] <= 126:
            if value[-1] != 63 and (not value.startswith(b'!') or int(value[1:-1]) > 0):
                if selected not in palette:
                    raise ValueError('painted with an undefined SIXEL color')
                painted.add(palette[selected])
    return painted


class SixelOracle(unittest.TestCase):
    def test_unused_red_definition_does_not_make_blue_pixels_red(self):
        self.assertEqual(painted_colors(b'#0;2;100;0;0#1;2;0;0;100#1~'), {(0, 0, 100)})

    def test_palette_alone_and_blank_sixels_do_not_paint(self):
        self.assertEqual(painted_colors(b'#0;2;100;0;0#0!8?'), set())

    def test_rgb_selection_repeat_and_row_changes(self):
        self.assertEqual(painted_colors(b'"1;1;8;6#0;2;100;0;0#0!8~$-#0~'), {(100, 0, 0)})


class OmpImages(unittest.TestCase):
    def launch(self, forced=None, extra_registration='', extra_imports='', extra_env=None, multiplexed=False):
        binary = shutil.which('omp')
        self.assertIsNotNone(binary, 'run through the configured Linux zsh environment')
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap omp images ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        home = self.root / 'home'
        home.mkdir()
        self.report = self.root / 'report.json'
        extension = self.root / 'probe.mjs'
        extension.write_text(extra_imports + '''\nimport {TERMINAL, Image} from '@oh-my-pi/pi-tui';
import {writeFileSync, renameSync} from 'node:fs';
export default function(pi) {
 let image;
 const path = ''' + json.dumps(str(self.report)) + ''';
 const report = phase => {
  writeFileSync(path+'.tmp', JSON.stringify({phase,protocol:TERMINAL.imageProtocol}));
  renameSync(path+'.tmp',path);
 };
 pi.on('session_start', () => report('startup'));
 pi.registerMessageRenderer('bootstrap-image', () => image);
 pi.registerCommand('bootstrap-image-probe', {
  description:'Offline image acceptance',
  handler: async (_args, ctx) => {
   image = new Image(''' + json.dumps(base64.b64encode(red_png()).decode()) + ''', 'image/png',
     {fallbackColor:text=>text}, {filename:'offline-probe.png',maxWidthCells:8,maxHeightCells:6,
       requestRender:()=>ctx.ui.notify('Offline image encoded','info')});
   report('command');
   await pi.sendMessage({customType:'bootstrap-image',content:'Offline image acceptance',display:true});
  }
 });
''' + extra_registration + '\n}')
        config = self.root / 'config.yml'
        config.write_text('startup:\n  checkUpdate: false\n  quiet: true\nmarketplace:\n  autoUpdate: off\n')
        # Inherit no provider credentials, user config, extensions or auth stores.
        # No TERM_PROGRAM: a named host (WezTerm picks Kitty) skips the DA1 SIXEL probe under test.
        env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
        env.update(HOME=str(home),
                   XDG_CONFIG_HOME=str(home / '.config'), XDG_DATA_HOME=str(home / '.local/share'),
                   XDG_STATE_HOME=str(home / '.local/state'), XDG_CACHE_HOME=str(home / '.cache'),
                   TERM='xterm-256color', OMP_SKIP_SETUP='1')
        if forced is not None:
            (home / '.env').write_text('OMP_FORCE_IMAGE_PROTOCOL=' + forced + '\n')
        env.update(extra_env or {})
        self.master, slave = pty.openpty()
        self.addCleanup(os.close, self.master)
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1600, 960))
        args = [cast(str, binary), '--no-session', '--no-skills', '--no-rules', '--no-lsp',
                                      '--no-title', '--no-extensions', '--extension', str(extension),
                                      '--no-tools', '--config', str(config), '--model', 'openai/gpt-5.2',
                                      '--cwd', str(self.root)]
        if multiplexed:
            self.tmux_socket = str(self.root / 'tmux.sock')
            tmux = ['tmux', '-S', self.tmux_socket]

            def stop_server():
                # kill-server returns before OMP has exited, and OMP still writes under HOME on its
                # way out: the temporary tree is removed only once the pane's process group is gone.
                group = subprocess.run([*tmux, 'display-message', '-p', '-t', 'images', '#{pane_pid}'],
                                       capture_output=True, text=True, timeout=5).stdout.strip()
                subprocess.run([*tmux, 'kill-server'], capture_output=True, timeout=5)
                deadline = time.monotonic() + 5
                while group and time.monotonic() < deadline:
                    try:
                        os.killpg(int(group), 0)
                    except (ProcessLookupError, PermissionError):
                        return  # macOS reports EPERM for a group that holds only unreaped zombies.
                    time.sleep(.05)
            self.addCleanup(stop_server)
            args = [*tmux, '-f',
                    str(Path(__file__).resolve().parents[2] / 'lib/tmux/base.conf'),
                    'new-session', '-s', 'images', shlex.join(args)]
        self.proc = subprocess.Popen(args, env=env, cwd=self.root,
                                     stdin=slave, stdout=slave, stderr=slave, start_new_session=True,
                                     preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        self.addCleanup(self.close)
        self.output = b''
        self.tail = b''
        self.queries = []
        self.until(lambda: self.report.exists() and b'GPT-5.2' in self.output
                   and (multiplexed or forced is not None or b'\x1b[16t' in self.output))
        # Finish startup queries before typing the private extension command.
        self.pump(.3)

    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            if not self.drain_until_exit(2):
                self.proc.kill()
                self.drain_until_exit(2)
            self.proc.wait(timeout=2)

    def drain_until_exit(self, seconds):
        # macOS keeps a PTY session leader alive until its output is read, so keep draining.
        deadline = time.monotonic() + seconds
        while self.proc.poll() is None and time.monotonic() < deadline:
            try:
                self.pump(.05)
            except OSError:
                break  # Linux reports EIO when the PTY closes.
        return self.proc.poll() is not None

    def pump(self, duration=.05):
        if not select.select([self.master], [], [], duration)[0]:
            return
        chunk = os.read(self.master, 65536)
        self.output = (self.output + chunk)[-1048576:]
        data = self.tail + chunk
        for query, reply in ((b'\x1b[c', b'\x1b[?64;1;2;4;6;9;15;18;21;22c'),
                             (b'\x1b[0c', b'\x1b[?64;1;2;4;6;9;15;18;21;22c'),
                             (b'\x1b[6n', b'\x1b[1;1R'), (b'\x1b[16t', b'\x1b[6;16;10t'),
                             (b'\x1b[14t', b'\x1b[4;960;1600t')):
            for match in re.finditer(re.escape(query), data):
                if match.end() > len(self.tail):
                    self.queries.append(query)
                    os.write(self.master, reply)
        self.tail = data[-32:]

    def until(self, condition):
        deadline = time.monotonic() + 12
        while time.monotonic() < deadline:
            self.pump()
            if condition():
                return
            self.assertIsNone(self.proc.poll(), 'private OMP exited: ' + repr(self.output[-1000:]))
        self.fail('OMP image acceptance timed out: ' + repr(self.output[-1000:]))

    def show_image(self):
        os.write(self.master, b'/bootstrap-image-probe')
        time.sleep(.1)
        os.write(self.master, b'\r')
        self.until(lambda: self.report.exists() and json.loads(self.report.read_text())['phase'] == 'command')

    def assert_red_image(self):
        pattern = rb'\x1bP[0-9;]*q(.*?)\x1b\\'
        self.until(lambda: re.search(pattern, self.output, re.DOTALL) is not None)
        for body in re.findall(pattern, self.output, re.DOTALL):
            self.assertEqual(painted_colors(body), {(100, 0, 0)}, 'expected actual red raster pixels')

    def test_runtime_detects_sixel_and_renders_the_actual_image_component(self):
        self.launch()
        self.show_image()
        self.assertEqual(json.loads(self.report.read_text())['protocol'], '\x1bPq')
        self.assert_red_image()
        self.assertTrue(self.queries)

    def test_actual_image_component_negotiates_through_tmux_and_survives_redraw(self):
        self.launch(multiplexed=True)
        self.show_image()
        self.assertEqual(json.loads(self.report.read_text())['protocol'], '\x1bPq')
        self.assert_red_image()
        features = subprocess.check_output(['tmux', '-S', self.tmux_socket, 'list-clients',
                                            '-F', '#{client_termfeatures}'], text=True)
        self.assertIn('sixel', features)
        self.output = b''
        subprocess.run(['tmux', '-S', self.tmux_socket, 'refresh-client'], check=True, timeout=5)
        self.assert_red_image()

    def test_explicit_image_off_keeps_text_fallback_despite_sixel_capability(self):
        self.launch(forced='none')
        self.show_image()
        self.assertIsNone(json.loads(self.report.read_text())['protocol'])
        self.until(lambda: b'offline-probe.png' in self.output)
        self.assertIsNone(re.search(rb'\x1bP[0-9;]*q', self.output))


if __name__ == '__main__':
    unittest.main()
