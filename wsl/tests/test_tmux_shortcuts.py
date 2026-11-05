"""Drive a real tmux client's key parser over a disposable Linux PTY."""
import base64
import fcntl
import hashlib
import json
import os
import pty
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import tempfile
import termios
import time
import unittest
from pathlib import Path
from urllib.parse import quote

from test_inline_image import write_png

ROOT = Path(__file__).resolve().parents[2]


class TmuxShortcutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        template = tempfile.TemporaryDirectory(prefix='bootstrap tmux repo ')
        cls.addClassCleanup(template.cleanup)
        cls.template = Path(template.name)
        repo = cls.template / 'source'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        for i in range(1, 4):
            subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb',
                            f'lease{i}', str(cls.template / f'lease{i}')], check=True)

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap tmux keys ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.socket = str(self.root / 'socket')
        self.home = self.root / 'home'
        bindir = self.home / '.local/bin'
        bindir.mkdir(parents=True)
        for name in ('clone', 'fanout'):
            (bindir / f'bootstrap-{name}').symlink_to(ROOT / f'wsl/{name}.sh')
        (bindir / 'bootstrap-save-scrollback').symlink_to(ROOT / 'wsl/scrollback.py')
        (bindir / 'bootstrap-jump-agent').symlink_to(ROOT / 'wsl/jump-agent.py')
        (bindir / 'bootstrap-select-pane').symlink_to(ROOT / 'wsl/select-pane.py')
        (bindir / 'bootstrap-quick-select').symlink_to(ROOT / 'wsl/quick-select.py')
        (bindir / 'bootstrap-open-file').symlink_to(ROOT / 'wsl/open-file.py')
        (bindir / 'bootstrap-workspace').symlink_to(ROOT / 'wsl/workspace.py')
        if shutil.which('fzf'):
            (bindir / 'fzf').symlink_to(shutil.which('fzf'))
        if shutil.which('zoxide'):
            (bindir / 'zoxide').symlink_to(shutil.which('zoxide'))
        self.repo = self.root / 'source'
        # Copy the repo built once per class; repair re-points the linked worktrees at the copy.
        for name in ('source', 'lease1', 'lease2', 'lease3'):
            shutil.copytree(self.template / name, self.root / name, symlinks=True)
            if name != 'source':
                (self.root / name / '.git').write_text(f'gitdir: {self.repo}/.git/worktrees/{name}\n')
        subprocess.run(['git', '-C', str(self.repo), 'worktree', 'repair',
                        *(str(self.root / f'lease{i}') for i in range(1, 4))], check=True, capture_output=True)
        treehouse = bindir / 'treehouse'
        treehouse.write_text('#!/usr/bin/python3\nimport json,os,sys\nfrom pathlib import Path\n'
                             'a=sys.argv[1:]\n'
                             'if a[0]=="return": sys.exit(0)\n'
                             'p=Path(os.environ["LEASE_ROOT"])/"count"\nn=int(p.read_text())+1 if p.exists() else 1\n'
                             'p.write_text(str(n))\nlease=str(p.parent/("lease"+str(n)))\n'
                             'print(json.dumps(dict(path=lease,lease_id="lease-"+str(n),'
                             'lease_holder=a[a.index("--lease-holder")+1])) if "--json" in a else lease)\n')
        treehouse.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home), PATH=str(bindir) + ':/usr/bin:/bin',
                        TERM='xterm-256color', TMUX='', WT_SESSION='test-windows-terminal',
                        LEASE_ROOT=str(self.root))
        # exec: dash as default-shell keeps `sh -c` in front, so clone sees a shell, not sleep.
        self.tmux('-f', str(ROOT / 'wsl/tmux.conf'), 'new-session', '-d', '-s', 'keys',
                  '-x', '160', '-y', '60', '-c', str(self.repo), 'exec sleep 120')
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.tmux('source-file', str(ROOT / 'wsl/tmux.conf'))
        # These PTY writes represent key events, however quickly CI schedules them.
        # Keep tmux's timing-based paste guess from swallowing prefix chords;
        # bracketed-paste bytes are exercised explicitly by the broadcast test.
        self.pane = self.tmux('set-option', '-g', 'assume-paste-time', '0', ';',
                              'display-message', '-p', '#{pane_id}').stdout.strip()
        self.master, slave = pty.openpty()
        self.output = b''
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 60, 160, 1280, 960))
        self.addCleanup(os.close, self.master)
        self.client = subprocess.Popen(['tmux', '-T', 'RGB', '-S', self.socket, 'attach-session', '-t', 'keys'],
                                        env=self.env, stdin=slave, stdout=slave, stderr=slave,
                                        start_new_session=True)
        os.close(slave)
        self.addCleanup(self.close_client)
        self.until(lambda: bool(self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()))
        self.until(lambda: not termios.tcgetattr(self.master)[3] & termios.ICANON)

    def close_client(self):
        if self.client.poll() is None:
            os.killpg(self.client.pid, signal.SIGHUP)
            try:
                self.client.wait(timeout=3)
            except subprocess.TimeoutExpired:
                # A redraw can fill the private PTY while cleanup stops reading it.
                os.killpg(self.client.pid, signal.SIGKILL)
                self.client.wait(timeout=3)

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', self.socket, *args], env=self.env,
                              capture_output=True, text=True, check=check)

    def until(self, condition):
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            while select.select([self.master], [], [], 0)[0]:
                self.output = (self.output + os.read(self.master, 65536))[-262144:]
            if condition():
                return
            time.sleep(.02)
        self.fail('tmux key action did not reach its expected state')

    def panes(self):
        return self.tmux('list-panes', '-F', '#{pane_id}').stdout.splitlines()

    def marker_foregrounds(self):
        """Read the actual client's SGR state at each test text marker."""
        foreground, result = None, {}
        for match in re.finditer(rb'\x1b\[([0-9;]*)m|(ACTIVE_TEXT|NEIGHBOR_TEXT|COLORED_TEXT)', self.output):
            if match.group(2):
                result[match.group(2)] = foreground
                continue
            values = [int(value or 0) for value in match.group(1).split(b';')]
            index = 0
            while index < len(values):
                value = values[index]
                if value in (0, 39):
                    foreground = None
                elif value in (38, 48, 58) and index + 1 < len(values):
                    count = 3 if values[index + 1] == 2 else 1
                    color = tuple(values[index + 2:index + 2 + count])
                    if value == 38:
                        foreground = color
                    index += count + 1
                elif 30 <= value <= 37 or 90 <= value <= 97:
                    foreground = (value,)
                index += 1
        return result

    def test_active_pane_renders_plain_text_in_mocha_foreground(self):
        self.tmux('set-option', '-g', 'status', 'off')
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'bash', '-c',
                  'printf ACTIVE_TEXT; sleep 120')
        self.until(lambda: b'ACTIVE_TEXT' in self.output)
        self.assertEqual(self.marker_foregrounds()[b'ACTIVE_TEXT'], (205, 214, 244))

    def test_pane_focus_swaps_normal_and_dimmed_default_foregrounds(self):
        self.tmux('set-option', '-g', 'status', 'off')
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'bash', '-c',
                  'printf ACTIVE_TEXT; sleep 120')
        neighbor = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'bash', '-c',
                             'printf "\\033[32mCOLORED_TEXT\\033[0mNEIGHBOR_TEXT"; sleep 120').stdout.strip()
        self.until(lambda: b'ACTIVE_TEXT' in self.output and b'NEIGHBOR_TEXT' in self.output)
        self.assertEqual(self.marker_foregrounds()[b'ACTIVE_TEXT'], (205, 214, 244))
        self.assertEqual(self.marker_foregrounds()[b'NEIGHBOR_TEXT'], (127, 132, 156))
        self.assertEqual(self.marker_foregrounds()[b'COLORED_TEXT'], (32,))
        self.output = b''
        os.write(self.master, b'\x02o')
        self.until(lambda: self.tmux('display-message', '-p', '#{pane_id}').stdout.strip() == neighbor)
        self.until(lambda: b'ACTIVE_TEXT' in self.output and b'NEIGHBOR_TEXT' in self.output)
        self.assertEqual(self.marker_foregrounds()[b'ACTIVE_TEXT'], (127, 132, 156))
        self.assertEqual(self.marker_foregrounds()[b'NEIGHBOR_TEXT'], (205, 214, 244))
        self.assertEqual(self.marker_foregrounds()[b'COLORED_TEXT'], (32,))

    def test_broadcast_toggle_duplicates_typing_and_paste_only_in_its_window(self):
        self.check_broadcast_payload(b'\x02B')

    def palette_payload(self, identifier):
        desired=json.loads((ROOT/'windows/terminal.json').read_text())
        action=next(item for item in desired.get('paletteActions',[]) if item['id']==identifier)
        self.assertEqual(action['command']['action'],'sendInput')
        return action['command']['input'].encode()

    def test_native_palette_broadcast_duplicates_input_only_in_its_tmux_window(self):
        self.check_broadcast_payload(self.palette_payload('Bootstrap.TmuxBroadcast'))

    def check_broadcast_payload(self, payload):
        recorder = self.root / 'input.py'
        recorder.write_text('import os,pathlib,sys,tty\n'
                            'tty.setraw(0)\n'
                            'os.write(1,b"\\x1b[?2004h__INPUT_READY__")\n'
                            'with pathlib.Path(sys.argv[1]).open("ab", buffering=0) as out:\n'
                            ' while True:\n'
                            '  data=os.read(0,4096)\n'
                            '  if not data: break\n'
                            '  out.write(data)\n')
        first, second, outside = [self.root / name for name in ('first.input', 'second.input', 'outside.input')]
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'python3', str(recorder), str(first))
        neighbor = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}',
                             'python3', str(recorder), str(second)).stdout.strip()
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}',
                          'python3', str(recorder), str(outside)).stdout.strip()
        for pane, record in ((self.pane, first), (neighbor, second), (other, outside)):
            self.until(lambda pane=pane, record=record: record.exists() and '__INPUT_READY__' in
                       self.tmux('capture-pane', '-p', '-t', pane).stdout)
        os.write(self.master, b'focused-only')
        self.until(lambda: first.exists() and first.read_bytes() == b'focused-only')
        self.assertEqual(second.read_bytes(), b'')
        os.write(self.master, payload)
        self.until(lambda: self.tmux('show-options', '-wv', '-t', self.pane,
                                     'synchronize-panes').stdout.strip() == 'on')
        typed = ' café\t\r'.encode()
        pasted = b'\x1b[200~' + 'paste λ\nsecond line'.encode() + b'\x1b[201~'
        os.write(self.master, typed + pasted)
        self.until(lambda: second.read_bytes() == typed + pasted)
        self.assertEqual(first.read_bytes(), b'focused-only' + typed + pasted)
        self.assertEqual(outside.read_bytes(), b'')
        os.write(self.master, payload)
        self.until(lambda: self.tmux('show-options', '-wv', '-t', self.pane,
                                     'synchronize-panes').stdout.strip() == 'off')
        os.write(self.master, b'after-off')
        self.until(lambda: first.read_bytes().endswith(b'after-off'))
        self.assertEqual(second.read_bytes(), typed + pasted)
        self.assertEqual(outside.read_bytes(), b'')

    def test_broadcast_status_badge_tracks_the_active_window_and_toggle(self):
        self.tmux('split-window', '-d', 'sleep 120')
        other = self.tmux('new-window', '-d', '-P', '-F', '#{window_id}', 'sleep 120').stdout.strip()
        self.output = b''
        os.write(self.master, b'\x02B')
        self.until(lambda: b'tmux broadcast on' in self.output)
        os.write(self.master, b'\x1b')
        self.until(lambda: b'BROADCAST' in self.output)
        self.assertIn('#[bg=#f38ba8]#[fg=#11111b] BROADCAST #[default]',
                      self.tmux('display-message', '-p', '#{E:status-left}').stdout)
        self.tmux('select-window', '-t', other)
        self.assertNotIn('BROADCAST', self.tmux('display-message', '-p', '#{E:status-left}').stdout)
        self.tmux('select-window', '-t', self.pane)
        self.assertNotIn('BROADCAST', self.tmux('display-message', '-p', '#{E:status-left}').stdout)
        os.write(self.master, b'\x02B')
        self.until(lambda: 'BROADCAST' in self.tmux('display-message', '-p', '#{E:status-left}').stdout)
        os.write(self.master, b'\x02B')
        self.until(lambda: 'BROADCAST' not in self.tmux('display-message', '-p', '#{E:status-left}').stdout)

    def test_leaving_a_window_disables_bootstrap_broadcast_but_preserves_manual_sync(self):
        self.tmux('split-window', '-d', 'sleep 120')
        manual = self.tmux('new-window', '-d', '-P', '-F', '#{window_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-w', '-t', manual, 'synchronize-panes', 'on')
        os.write(self.master, b'\x02B')
        self.until(lambda: self.tmux('show-options', '-wv', '-t', self.pane,
                                     'synchronize-panes').stdout.strip() == 'on')
        self.tmux('select-window', '-t', manual)
        self.until(lambda: self.tmux('show-options', '-wv', '-t', self.pane,
                                     'synchronize-panes').stdout.strip() == 'off')
        self.tmux('select-window', '-t', self.pane)
        self.assertEqual(self.tmux('show-options', '-wv', '-t', manual,
                                   'synchronize-panes').stdout.strip(), 'on')
        self.assertNotIn('BROADCAST', self.tmux('display-message', '-p', '#{E:status-left}').stdout)

    def test_session_change_stops_only_the_departed_sessions_managed_broadcast(self):
        self.tmux('split-window', '-d', 'sleep 120')
        # Session names must never become commands when the hook resolves them.
        other = self.tmux('new-session', '-d', '-s', "other ' café ; display-message BAD",
                          '-P', '-F', '#{session_id}', 'sleep 120').stdout.strip()
        remote = self.tmux('new-session', '-d', '-s', 'unrelated', '-P', '-F',
                           '#{window_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-w', '-t', other, 'synchronize-panes', 'on')
        self.tmux('set-option', '-w', '-t', remote, 'synchronize-panes', 'on')
        self.tmux('set-option', '-w', '-t', remote, '@bootstrap_broadcast', '1')
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        os.write(self.master, b'\x02B')
        self.until(lambda: self.tmux('show-options', '-wv', '-t', self.pane,
                                     'synchronize-panes').stdout.strip() == 'on')
        self.tmux('switch-client', '-c', client, '-t', other)
        self.until(lambda: self.tmux('show-options', '-wv', '-t', self.pane,
                                     'synchronize-panes').stdout.strip() == 'off')
        self.assertEqual(self.tmux('show-options', '-wv', '-t', other,
                                   'synchronize-panes').stdout.strip(), 'on')
        self.assertEqual(self.tmux('show-options', '-wv', '-t', remote,
                                   'synchronize-panes').stdout.strip(), 'on')
        self.assertEqual(self.tmux('show-options', '-wv', '-t', remote,
                                   '@bootstrap_broadcast').stdout.strip(), '1')
        self.tmux('switch-client', '-c', client, '-t', 'keys')
        self.assertNotIn('BROADCAST', self.tmux('display-message', '-p', '-c', client,
                                               '#{E:status-left}').stdout)
        self.assertEqual(self.tmux('show-options', '-wv', '-t', other,
                                   'synchronize-panes').stdout.strip(), 'on')

    def test_copy_mode_renders_mocha_selection_and_preserves_selected_text(self):
        text = 'selected café literal ; $(keep)'
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'bash', '-c',
                  'printf "%s\\n" "$1"; sleep 120', 'test', text)
        self.until(lambda: text in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x02[')
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane,
                                     '#{pane_in_mode}').stdout.strip() == '1')
        self.tmux('send-keys', '-t', self.pane, '-X', 'history-top')
        self.tmux('send-keys', '-t', self.pane, '-X', 'start-of-line')
        self.output = b''
        self.tmux('send-keys', '-t', self.pane, '-X', 'begin-selection')
        self.tmux('send-keys', '-t', self.pane, '-X', 'end-of-line')
        self.until(lambda: b'48;2;88;91;112' in self.output)
        self.assertIn(b'38;2;205;214;244', self.output)
        self.tmux('send-keys', '-t', self.pane, '-X', 'copy-selection-and-cancel')
        self.assertEqual(self.tmux('save-buffer', '-').stdout, text)
        self.assertEqual(self.tmux('display-message', '-p', '-t', self.pane,
                                   '#{pane_in_mode}').stdout.strip(), '0')

    def test_macro_menu_cancels_then_dispatches_the_existing_fanout_binding(self):
        original_pid = self.tmux('display-message', '-p', '-t', self.pane, '#{pane_pid}').stdout.strip()
        labels = (b'Bootstrap macros', b'Fan out', b'Save scrollback', b'Next agent', b'Workspace')

        def menu_rendered():
            # A PTY read can contain the title before tmux finishes writing its rows.
            return all(label in self.output for label in labels)

        os.write(self.master, b'\x02P')
        self.until(menu_rendered)
        for label in labels:
            self.assertIn(label, self.output)
        os.write(self.master, b'\x1b')
        time.sleep(.1)
        self.assertEqual(self.panes(), [self.pane])
        self.assertFalse((self.root / 'count').exists())
        self.assertEqual(self.tmux('display-message', '-p', '-t', self.pane, '#{pane_pid}').stdout.strip(), original_pid)
        self.output = b''
        os.write(self.master, b'\x02P')
        self.until(menu_rendered)
        os.write(self.master, b'g')
        self.until(lambda: len(self.panes()) == 4)
        self.assertEqual(set(self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines()),
                         {str(self.repo), *(str(self.root / f'lease{i}') for i in range(1, 4))})
        self.assertEqual(self.tmux('display-message', '-p', '-t', self.pane, '#{pane_pid}').stdout.strip(), original_pid)

    def test_native_palette_payload_opens_tmux_menu_and_dispatches_current_binding(self):
        desired = json.loads((ROOT/'windows/terminal.json').read_text())
        action = next(item for item in desired.get('paletteActions',[])
                      if item['id']=='Bootstrap.TmuxMacros')
        self.assertEqual(action['command']['action'],'sendInput')
        payload = action['command']['input'].encode()
        self.tmux('bind-key','G','set-option','-p','-t',self.pane,
                  '@palette-dispatch','current focused client')
        os.write(self.master,payload)
        self.until(lambda: b'Bootstrap macros' in self.output)
        os.write(self.master,b'\x1b')
        time.sleep(.1)
        self.assertEqual(self.panes(),[self.pane])
        self.output=b''
        os.write(self.master,payload)
        self.until(lambda: b'Bootstrap macros' in self.output)
        os.write(self.master,b'g')
        self.until(lambda: self.tmux('show-options','-pqv','-t',self.pane,
                                    '@palette-dispatch').stdout.strip()=='current focused client')
        self.assertEqual(self.panes(),[self.pane])

    def test_native_palette_fanout_payload_creates_distinct_leases_and_keeps_source(self):
        desired=json.loads((ROOT/'windows/terminal.json').read_text())
        action=next(item for item in desired.get('paletteActions',[]) if item['id']=='Bootstrap.TmuxFanOut')
        self.assertEqual(action['command']['action'],'sendInput')
        original_pid=self.tmux('display-message','-p','-t',self.pane,'#{pane_pid}').stdout.strip()
        os.write(self.master,action['command']['input'].encode())
        self.until(lambda: len(self.panes())==4)
        self.assertEqual(set(self.tmux('list-panes','-F','#{pane_current_path}').stdout.splitlines()),
                         {str(self.repo),*(str(self.root/f'lease{i}') for i in range(1,4))})
        self.assertEqual(self.tmux('display-message','-p','-t',self.pane,'#{pane_pid}').stdout.strip(),original_pid)
        positions=self.tmux('list-panes','-F','#{pane_left}:#{pane_top}').stdout.splitlines()
        self.assertEqual(len({position.split(':')[0] for position in positions}),2)
        self.assertEqual(len({position.split(':')[1] for position in positions}),2)

    @unittest.skipUnless(shutil.which('fzf'), 'requires the real Linux fzf')
    def test_macro_menu_dispatches_the_existing_prefix_token_picker(self):
        text = 'src/menu.py:42:7'
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'bash', '-c',
                  'printf "%s\\n" "$1"; sleep 120', 'test', text)
        self.until(lambda: text in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x02P')
        self.until(lambda: b'Bootstrap macros' in self.output)
        self.output = b''
        os.write(self.master, b'q')
        self.until(lambda: b'Copy token>' in self.output)
        os.write(self.master, b'\r')
        self.until(lambda: self.tmux('show-buffer', check=False).stdout == text)

    def test_macro_menu_uses_the_current_binding_instead_of_copying_its_command(self):
        self.tmux('bind-key', 'G', 'set-option', '-p', '-t', self.pane,
                  '@menu-dispatch', 'current binding')
        os.write(self.master, b'\x02P')
        self.until(lambda: b'Bootstrap macros' in self.output)
        os.write(self.master, b'g')
        self.until(lambda: self.tmux('show-options', '-pv', '-t', self.pane,
                                     '@menu-dispatch', check=False).stdout.strip() == 'current binding')
        self.assertEqual(self.panes(), [self.pane])
        self.assertFalse((self.root / 'count').exists())

    def test_macro_menu_toggles_broadcast_through_the_existing_binding(self):
        self.tmux('split-window', '-d', 'sleep 120')
        for expected in ('on', 'off'):
            self.output = b''
            os.write(self.master, b'\x02P')
            self.until(lambda: b'Bootstrap macros' in self.output)
            self.assertIn(b'Broadcast', self.output)
            os.write(self.master, b'b')
            self.until(lambda expected=expected: self.tmux('show-options', '-wv', 'synchronize-panes').stdout.strip() == expected)

    def test_shell_directory_changes_refresh_only_its_cached_pane_label(self):
        other_repo = self.root / 'second #[fg=red]'
        subprocess.run(['git', 'init', '-qb', 'feature/context', str(other_repo)], check=True)
        nested = other_repo / 'nested'
        nested.mkdir()
        plain = self.root / 'plain folder'
        plain.mkdir()
        neighbor = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-p', '-t', neighbor, '@bootstrap_repo_label', 'keep neighbor')
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', 'processing')
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.repo), 'zsh', '-df')
        os.write(self.master, ('source ' + shlex.quote(str(ROOT / 'wsl/zshrc')) + '\r').encode())
        branch = subprocess.check_output(['git', '-C', str(self.repo), 'branch', '--show-current'], text=True).strip()
        def label():
            return self.tmux('show-options', '-pqv', '-t', self.pane, '@bootstrap_repo_label').stdout.strip()
        self.until(lambda: label() == 'source@' + branch)
        os.write(self.master, ('cd ' + shlex.quote(str(nested)) + '\r').encode())
        self.until(lambda: label() == 'second ##[fg=red]@feature/context')
        os.write(self.master, ('cd ' + shlex.quote(str(plain)) + '\r').encode())
        self.until(lambda: label() == 'plain folder')
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', neighbor,
                                  '@bootstrap_repo_label').stdout.strip(), 'keep neighbor')
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', self.pane,
                                  '@bootstrap_agent').stdout.strip(), 'processing')

    def test_alt_w_confirms_before_closing_only_the_selected_pane(self):
        neighbor = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        pid = self.tmux('display-message', '-p', '-t', neighbor, '#{pane_pid}').stdout.strip()
        before = set(self.panes())
        os.write(self.master, b'\x1bw')
        self.until(lambda: b'Close pane' in self.output)
        self.assertEqual(set(self.panes()), before, 'nothing closes before confirmation')
        os.write(self.master, b'n')
        time.sleep(.05)
        self.assertEqual(set(self.panes()), before, 'cancellation must preserve both panes')
        self.output = b''
        os.write(self.master, b'\x1bw')
        self.until(lambda: b'Close pane' in self.output)
        os.write(self.master, b'y')
        self.until(lambda: set(self.panes()) == {neighbor})
        self.assertEqual(self.tmux('display-message', '-p', '-t', neighbor, '#{pane_pid}').stdout.strip(), pid)

    def test_alt_shift_w_confirms_before_closing_the_selected_tmux_tab(self):
        self.tmux('split-window', '-d', 'sleep 120')
        source_panes = set(self.panes())
        keep_window, keep_pane = self.tmux('new-window', '-d', '-P', '-F', '#{window_id} #{pane_id}',
                                          '-n', 'keep', 'sleep 120').stdout.split()
        keep_pid = self.tmux('display-message', '-p', '-t', keep_pane, '#{pane_pid}').stdout.strip()
        def windows():
            return set(self.tmux('list-windows', '-F', '#{window_id}').stdout.splitlines())
        before = windows()
        os.write(self.master, b'\x1bW')
        self.until(lambda: b'Close tmux tab' in self.output)
        self.assertEqual(windows(), before)
        self.assertEqual(set(self.panes()), source_panes)
        os.write(self.master, b'n')
        time.sleep(.05)
        self.assertEqual(windows(), before, 'cancellation must preserve the entire window')
        self.output = b''
        os.write(self.master, b'\x1bW')
        self.until(lambda: b'Close tmux tab' in self.output)
        os.write(self.master, b'y')
        self.until(lambda: windows() == {keep_window})
        self.assertEqual(set(self.panes()), {keep_pane})
        self.assertEqual(self.tmux('display-message', '-p', '-t', keep_pane, '#{pane_pid}').stdout.strip(), keep_pid)

    def test_clone_right_prefix_key_reaches_worktree_split(self):
        os.write(self.master, b'\x02e')
        self.until(lambda: len(self.panes()) == 2)
        sizes = self.tmux('list-panes', '-F', '#{pane_height}').stdout.splitlines()
        self.assertEqual(sizes[0], sizes[1])
        paths = self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines()
        self.assertIn(str(self.root / 'lease1'), paths)
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane, '#{pane_in_mode}').stdout.strip() == '0')

    def test_alt_e_clones_right_without_a_prefix(self):
        os.write(self.master, b'\x1be')
        self.until(lambda: len(self.panes()) == 2)
        self.assertIn(str(self.root / 'lease1'),
                      self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines())
        heights = self.tmux('list-panes', '-F', '#{pane_height}').stdout.splitlines()
        self.assertEqual(heights[0], heights[1])
        self.assertEqual(self.tmux('display-message', '-p', '-t', self.pane,
                                  '#{pane_in_mode}').stdout.strip(), '0')
        alias = self.tmux('list-keys', '-T', 'root', 'M-e').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'e').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix, 'direct and prefix shortcuts must invoke the same clone command')

    def test_alt_shift_e_clones_down_without_a_prefix(self):
        os.write(self.master, b'\x1bE')
        self.until(lambda: len(self.panes()) == 2)
        self.assertIn(str(self.root / 'lease1'),
                      self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines())
        widths = self.tmux('list-panes', '-F', '#{pane_width}').stdout.splitlines()
        self.assertEqual(widths[0], widths[1])
        self.assertEqual(self.tmux('display-message', '-p', '-t', self.pane,
                                  '#{pane_in_mode}').stdout.strip(), '0')
        alias = self.tmux('list-keys', '-T', 'root', 'M-E').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'E').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix)

    def test_clone_down_prefix_key_reaches_stacked_worktree_split(self):
        os.write(self.master, b'\x02E')
        self.until(lambda: len(self.panes()) == 2)
        sizes = self.tmux('list-panes', '-F', '#{pane_width}').stdout.splitlines()
        self.assertEqual(sizes[0], sizes[1])
        paths = self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines()
        self.assertIn(str(self.root / 'lease1'), paths)
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane, '#{pane_in_mode}').stdout.strip() == '0')

    def test_alt_shift_g_fans_out_without_a_prefix(self):
        os.write(self.master, b'\x1bG')
        self.until(lambda: len(self.panes()) == 4)
        paths = self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines()
        self.assertEqual(set(paths), {str(self.repo), *(str(self.root / f'lease{i}') for i in range(1, 4))})
        positions = [row.split(',') for row in self.tmux('list-panes', '-F',
                     '#{pane_left},#{pane_top}').stdout.splitlines()]
        self.assertEqual(len({row[0] for row in positions}), 2)
        self.assertEqual(len({row[1] for row in positions}), 2)
        alias = self.tmux('list-keys', '-T', 'root', 'M-G').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'G').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix)

    def test_fanout_prefix_key_reaches_even_worktree_grid(self):
        os.write(self.master, b'\x02G')
        self.until(lambda: len(self.panes()) == 4)
        paths = self.tmux('list-panes', '-F', '#{pane_current_path}').stdout.splitlines()
        self.assertEqual(set(paths), {str(self.repo), *(str(self.root / f'lease{i}') for i in range(1, 4))})
        positions = [p.split(',') for p in self.tmux('list-panes', '-F', '#{pane_left},#{pane_top}').stdout.splitlines()]
        self.assertEqual(len({p[0] for p in positions}), 2)
        self.assertEqual(len({p[1] for p in positions}), 2)
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane, '#{pane_in_mode}').stdout.strip() == '0')

    def test_scrollback_prefix_key_creates_the_handoff_file(self):
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.repo),
                  'sh', '-c', 'echo __SCROLL_MARK__; sleep 120')
        os.write(self.master, b'\x02S')
        self.until(lambda: bool(list((self.repo / '.handoff').glob('*.txt'))))
        paths = list((self.repo / '.handoff').glob('*.txt'))
        self.assertEqual(len(paths), 1)
        self.assertIn('__SCROLL_MARK__', paths[0].read_text())
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane, '#{pane_in_mode}').stdout.strip() == '0')

    def test_native_palette_scrollback_exports_history_and_copies_the_exact_path(self):
        payload=self.palette_payload('Bootstrap.TmuxScrollback')
        self.tmux('respawn-pane','-k','-t',self.pane,'-c',str(self.repo),
                  'sh','-c','echo __PALETTE_SCROLL_MARK__; sleep 120')
        self.until(lambda: '__PALETTE_SCROLL_MARK__' in self.tmux('capture-pane','-p','-t',self.pane).stdout)
        os.write(self.master,payload)
        self.until(lambda: bool(list((self.repo/'.handoff').glob('*.txt'))))
        paths=list((self.repo/'.handoff').glob('*.txt'))
        self.assertEqual(len(paths),1)
        self.assertIn('__PALETTE_SCROLL_MARK__',paths[0].read_text())
        self.assertEqual(paths[0].stat().st_mode & 0o777,0o600)
        self.until(lambda: self.tmux('save-buffer','-').stdout==str(paths[0]))
        ignored=subprocess.run(['git','-C',str(self.repo),'check-ignore','-q',str(paths[0])])
        self.assertEqual(ignored.returncode,0,'handoff must remain locally ignored')

    def test_alt_shift_s_exports_scrollback_without_a_prefix(self):
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.repo),
                  'sh', '-c', 'echo __ALT_SCROLL_MARK__; sleep 120')
        self.until(lambda: '__ALT_SCROLL_MARK__' in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x1bS')
        self.until(lambda: bool(list((self.repo / '.handoff').glob('*.txt'))))
        paths = list((self.repo / '.handoff').glob('*.txt'))
        self.assertEqual(len(paths), 1)
        self.assertIn('__ALT_SCROLL_MARK__', paths[0].read_text())
        self.assertEqual(paths[0].stat().st_mode & 0o777, 0o600)
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane,
                                    '#{pane_in_mode}').stdout.strip() == '0')
        alias = self.tmux('list-keys', '-T', 'root', 'M-S').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'S').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix)

    def test_jump_agent_prioritizes_waiting_then_done_and_marks_seen(self):
        self.check_jump_agent_payload(b'\x02N')

    def test_native_palette_agent_jump_prioritizes_waiting_and_acknowledges_each_target(self):
        self.check_jump_agent_payload(self.palette_payload('Bootstrap.TmuxNextAgent'))

    def check_jump_agent_payload(self, payload):
        done = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        older = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        newer = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        for pane, state, age in ((done, 'done', '1'), (older, 'waiting', '10'), (newer, 'waiting', '20')):
            self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent', state)
            self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent_since', age)
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        for target in (older, newer, done):
            os.write(self.master, payload)
            self.until(lambda target=target: self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip() == target)
            self.until(lambda target=target: not self.tmux('show-options', '-pv', '-t', target,
                                            '@bootstrap_agent', check=False).stdout.strip())
            self.assertEqual(self.tmux('show-options', '-pv', '-t', target,
                                      '@bootstrap_agent_since', check=False).stdout.strip(), '')

    def test_alt_shift_a_jumps_to_waiting_agent_without_a_prefix(self):
        done = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        target = self.tmux('new-session', '-d', '-s', 'waiting', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        for pane, state in ((done, 'done'), (target, 'waiting')):
            self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent', state)
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        os.write(self.master, b'\x1bA')
        self.until(lambda: self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip() == target)
        self.until(lambda: not self.tmux('show-options', '-pv', '-t', target,
                                        '@bootstrap_agent', check=False).stdout.strip())
        self.assertEqual(self.tmux('show-options', '-pv', '-t', done,
                                  '@bootstrap_agent').stdout.strip(), 'done')
        alias = self.tmux('list-keys', '-T', 'root', 'M-A').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'N').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix)

    def test_jump_agent_can_switch_the_originating_client_to_another_session(self):
        target = self.tmux('new-session', '-d', '-s', 'other', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-p', '-t', target, '@bootstrap_agent', 'waiting')
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        os.write(self.master, b'\x02N')
        self.until(lambda: self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip() == target)
        self.assertEqual(self.tmux('display-message', '-p', '-c', client, '#{session_name}').stdout.strip(), 'other')

    def test_focusing_a_pane_acknowledges_only_that_pane(self):
        target = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', 'processing')
        self.tmux('set-option', '-p', '-t', target, '@bootstrap_agent', 'waiting')
        self.tmux('set-option', '-p', '-t', target, '@bootstrap_agent_since', '123')
        os.write(self.master, b'\x02o')
        self.until(lambda: not self.tmux('show-options', '-pv', '-t', target,
                                        '@bootstrap_agent', check=False).stdout.strip())
        self.assertEqual(self.tmux('show-options', '-pv', '-t', target,
                                  '@bootstrap_agent_since', check=False).stdout.strip(), '')
        self.assertEqual(self.tmux('show-options', '-pv', '-t', self.pane,
                                  '@bootstrap_agent').stdout.strip(), 'processing')

    def test_focusing_a_processing_agent_preserves_its_running_state(self):
        target = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        self.tmux('set-option', '-p', '-t', target, '@bootstrap_agent', 'processing')
        os.write(self.master, b'\x02o')
        self.until(lambda: self.tmux('display-message', '-p', '-t', target, '#{pane_active}').stdout.strip() == '1')
        self.assertEqual(self.tmux('show-options', '-pv', '-t', target,
                                  '@bootstrap_agent').stdout.strip(), 'processing')

    def test_status_bar_shows_live_agent_counts(self):
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', 'waiting')
        self.until(lambda: b'1 waiting' in self.output)
        self.output = b''
        self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', 'processing')
        self.until(lambda: b'1 processing' in self.output)

    def test_broadcast_duration_and_short_message_expiry_restore_status(self):
        # The duration is asserted from the binding; waiting it out cost 4 s per run.
        self.assertIn('display-message -d 4000', self.tmux('list-keys', '-T', 'prefix', 'B').stdout)
        os.write(self.master, b'\x02B')
        self.until(lambda: b'tmux broadcast on' in self.output)
        # One real expiry check: the message outlives tmux's 750 ms default display-time.
        time.sleep(1.0)
        self.output = b''
        self.tmux('refresh-client')
        self.until(lambda: b'tmux broadcast on' in self.output)
        self.output = b''
        self.tmux('display-message', '-d', '250', 'SHORT_FEEDBACK')
        self.until(lambda: b'SHORT_FEEDBACK' in self.output)
        self.output = b''
        self.until(lambda: b'BROADCAST' in self.output)
        self.output = b''
        self.tmux('refresh-client')
        self.until(lambda: b'BROADCAST' in self.output)
        self.assertNotIn(b'SHORT_FEEDBACK', self.output)
        self.assertNotIn(b'tmux broadcast on', self.output)

    def test_scrollback_feedback_preserves_literal_tmux_format_syntax_in_paths(self):
        repo = self.root / 'literal #{session_name}'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'python3', '-c',
                  'import os,sys; os.chdir(sys.argv[1]); os.execlp("sleep","sleep","120")', str(repo))
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane,
                                    '#{pane_current_path}').stdout.strip() == str(repo))
        self.output = b''
        os.write(self.master, b'\x1bS')
        self.until(lambda: bool(list((repo / '.handoff').glob('scrollback-*.txt'))))
        self.until(lambda: b'Saved scrollback:' in self.output)
        self.assertIn(b'literal #{session_name}', self.output)
        path = next((repo / '.handoff').glob('scrollback-*.txt'))
        self.assertEqual(self.tmux('show-buffer').stdout, str(path))

    def test_scrollback_feedback_asks_tmux_to_stay_visible_for_eight_seconds(self):
        # Record the display-message call instead of waiting out its 8 s; the call is what sets the duration.
        calls = self.root / 'tmux-calls'
        shim = self.home / '.local/bin/tmux'
        shim.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> {shlex.quote(str(calls))}\n'
                        f'exec {shlex.quote(shutil.which("tmux"))} "$@"\n')
        shim.chmod(0o755)
        os.write(self.master, b'\x1bS')
        self.until(lambda: b'Saved scrollback:' in self.output)
        self.assertRegex(calls.read_text(), r'display-message -l -d 8000 -t \S+ Saved scrollback: ')

    def test_jump_by_letter_menu_selects_a_pane_and_cancel_preserves_focus(self):
        target = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        os.write(self.master, b'\x02j')
        self.until(lambda: b'Jump to pane' in self.output)
        os.write(self.master, b'b')
        self.until(lambda: self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip() == target)
        self.assertEqual(self.tmux('display-message', '-p', '-t', target, '#{pane_in_mode}').stdout.strip(), '0')
        self.output = b''
        os.write(self.master, b'\x02j')
        self.until(lambda: b'Jump to pane' in self.output)
        os.write(self.master, b'q')
        time.sleep(.05)
        self.assertEqual(self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip(), target)

    def test_alt_j_selects_a_pane_by_letter_without_a_prefix(self):
        target = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        os.write(self.master, b'\x1bj')
        self.until(lambda: b'Jump to pane' in self.output)
        os.write(self.master, b'b')
        self.until(lambda: self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip() == target)
        self.output = b''
        os.write(self.master, b'\x1bj')
        self.until(lambda: b'Jump to pane' in self.output)
        os.write(self.master, b'q')
        time.sleep(.05)
        self.assertEqual(self.tmux('display-message', '-p', '-c', client, '#{pane_id}').stdout.strip(), target)
        alias = self.tmux('list-keys', '-T', 'root', 'M-j').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'j').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix)

    def test_swap_by_letter_exchanges_positions_and_keeps_the_active_process(self):
        target = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        def positions():
            return dict(line.split(':', 1) for line in self.tmux(
                'list-panes', '-F', '#{pane_id}:#{pane_left},#{pane_top}').stdout.splitlines())
        before = positions()
        os.write(self.master, b'\x02J')
        self.until(lambda: b'Swap panes' in self.output)
        os.write(self.master, b'b')
        self.until(lambda: positions().get(self.pane) == before[target])
        self.assertEqual(positions()[target], before[self.pane])
        self.assertEqual(set(positions()), set(before))
        self.assertEqual(self.tmux('display-message', '-p', '#{pane_id}').stdout.strip(), self.pane)
        self.assertEqual(self.tmux('display-message', '-p', '#{pane_in_mode}').stdout.strip(), '0')

    def test_alt_shift_j_swaps_panes_without_a_prefix(self):
        target = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        def positions():
            return dict(line.split(':', 1) for line in self.tmux(
                'list-panes', '-F', '#{pane_id}:#{pane_left},#{pane_top}').stdout.splitlines())
        before = positions()
        os.write(self.master, b'\x1bJ')
        self.until(lambda: b'Swap panes' in self.output)
        os.write(self.master, b'b')
        self.until(lambda: positions().get(self.pane) == before[target])
        self.assertEqual(positions()[target], before[self.pane])
        self.assertEqual(set(positions()), set(before))
        self.assertEqual(self.tmux('display-message', '-p', '#{pane_id}').stdout.strip(), self.pane)
        self.assertEqual(self.tmux('display-message', '-p', '#{pane_in_mode}').stdout.strip(), '0')
        alias = self.tmux('list-keys', '-T', 'root', 'M-J').stdout.split('run-shell', 1)[1]
        prefix = self.tmux('list-keys', '-T', 'prefix', 'J').stdout.split('run-shell', 1)[1]
        self.assertEqual(alias, prefix)

    @unittest.skipUnless(shutil.which('fzf'), 'requires the real Linux fzf')
    def test_quick_select_popup_copies_the_selected_path_literally(self):
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'sh', '-c',
                  'printf "src/a.py:12:3\\n"; sleep 120')
        self.until(lambda: 'src/a.py:12:3' in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x02Q')
        try:
            self.until(lambda: b'Copy token' in self.output)
        except AssertionError:
            details = [self.output[max(0, self.output.find(token) - 50):self.output.find(token) + 500]
                       for token in (b'quick-select', b'python', b'fzf', b'Traceback') if token in self.output]
            self.fail('quick select did not show its prompt: ' + repr(details))
        os.write(self.master, b'a.py\r')
        self.until(lambda: self.tmux('show-buffer', check=False).stdout.strip() == 'src/a.py:12:3')
        self.assertEqual(self.tmux('display-message', '-p', '-t', self.pane, '#{pane_in_mode}').stdout.strip(), '0')
        self.output = b''
        os.write(self.master, b'\x02Q')
        self.until(lambda: b'Copy token' in self.output)
        self.output = b''
        os.write(self.master, b'\x1b')
        self.until(lambda: b'src/a.py:12:3' in self.output)
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'src/a.py:12:3',
                         'cancelling must preserve the existing paste buffer')

    # open-url.py converts its helper path with wslpath, so this needs WSL, not just fzf.
    @unittest.skipUnless(shutil.which('fzf') and shutil.which('wslpath'), 'requires Linux fzf and wslpath')
    def test_url_picker_opens_the_literal_url_and_cancel_preserves_clipboard(self):
        log = self.root / 'browser.json'
        browser = self.home / '.local/bin/powershell.exe'
        browser.write_text('#!/usr/bin/python3\nimport base64,json,pathlib,sys\n'
                           f'pathlib.Path({str(log)!r}).write_text(json.dumps(base64.b64decode(sys.argv[-1]).decode("utf-16le")))\n')
        browser.chmod(0o755)
        url = 'https://example.com/a?q=$(touch%20BAD)&n=1#section'
        self.tmux('set-buffer', 'clipboard stays')
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'sh', '-c',
                  'printf "%s\\n" src/a.py:12 ' + shlex.quote(url) + '; sleep 120')
        self.until(lambda: url in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x02U')
        self.until(lambda: b'Open URL' in self.output)
        self.output = b''
        os.write(self.master, b'\r')
        self.until(log.exists)
        self.until(lambda: url.encode() in self.output)
        script = json.loads(log.read_text())
        self.assertIn('; Open-BootstrapUrl -Url ', script)
        self.assertIn(base64.b64encode(url.encode('utf-8')).decode('ascii'), script)
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'clipboard stays')
        self.assertFalse((self.repo / 'BAD').exists())
        self.output = b''
        log.unlink()
        os.write(self.master, b'\x02U')
        self.until(lambda: b'Open URL' in self.output)
        os.write(self.master, b'\x1b')
        self.until(lambda: self.tmux('display-message', '-p', '#{pane_in_mode}').stdout.strip() == '0'
                   and url.encode() in self.output)
        self.assertFalse(log.exists())
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'clipboard stays')

    # The editor URI names the distro, so this needs WSL_DISTRO_NAME, not just fzf.
    @unittest.skipUnless(shutil.which('fzf') and os.environ.get('WSL_DISTRO_NAME'), 'requires Linux fzf in WSL')
    def test_file_picker_opens_source_cwd_location_and_cancel_leaves_clipboard(self):
        log = self.root / 'editor.json'
        editor = self.home / '.local/bin/code'
        editor.write_text('#!/usr/bin/python3\nimport json, sys\nfrom pathlib import Path\n'
                          f'Path({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\n')
        editor.chmod(0o755)
        target = self.repo / 'src/a $(touch BAD).py'
        target.parent.mkdir()
        target.write_text('pass\n')
        self.tmux('set-buffer', 'clipboard stays')
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.repo), 'sh', '-c',
                  '''printf '%s\\n' '"./src/a $(touch BAD).py:12:3"' 'missing.py:7'; sleep 120''')
        self.until(lambda: 'missing.py:7' in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x02O')
        self.until(lambda: b'Open file' in self.output)
        self.output = b''
        os.write(self.master, b'\r')
        self.until(log.exists)
        self.until(lambda: b'missing.py:7' in self.output)
        self.assertEqual(json.loads(log.read_text()),
                         ['--remote', 'wsl+' + self.env['WSL_DISTRO_NAME'], '--goto', str(target) + ':12:3'])
        self.assertFalse((self.repo / 'BAD').exists())
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'clipboard stays')
        self.assertEqual(self.tmux('display-message', '-p', '#{pane_in_mode}').stdout.strip(), '0')
        log.unlink()
        self.output = b''
        os.write(self.master, b'\x02O')
        self.until(lambda: b'Open file' in self.output)
        self.output = b''
        os.write(self.master, b'\x1b')
        self.until(lambda: b'missing.py:7' in self.output)
        self.assertFalse(log.exists())
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'clipboard stays')

    # The editor URI names the distro, so this needs WSL_DISTRO_NAME, not just fzf.
    @unittest.skipUnless(shutil.which('fzf') and os.environ.get('WSL_DISTRO_NAME'), 'requires Linux fzf in WSL')
    def test_file_picker_opens_bare_and_quoted_files_from_the_pane_directory(self):
        log = self.root / 'relative-editor.json'
        editor = self.home / '.local/bin/code'
        editor.write_text('#!/usr/bin/python3\nimport json,pathlib,sys\n'
                          f'pathlib.Path({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\n')
        editor.chmod(0o755)
        self.tmux('set-buffer', 'keep clipboard')
        for name in ('README.md', 'my module.py', 'LICENSE', '.gitignore', 'my notes'):
            target = self.repo / name
            target.write_text('fixture\n')
            token = f'"{name}:4:2"' if ' ' in name else name
            self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.repo), 'bash', '-c',
                      'printf "%s\\n" "$1"; sleep 120', 'test', token)
            self.until(lambda token=token: token in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
            self.output = b''
            os.write(self.master, b'\x02O')
            self.until(lambda: b'Open file' in self.output)
            os.write(self.master, b'\r')
            self.until(log.exists)
            if ' ' in name:
                expected = ['--goto', str(target) + ':4:2']
            else:
                expected = ['--file-uri', 'vscode-remote://wsl+' + self.env['WSL_DISTRO_NAME'] + quote(str(target))]
            self.assertEqual(json.loads(log.read_text()),
                             ['--remote', 'wsl+' + self.env['WSL_DISTRO_NAME'], *expected])
            self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'keep clipboard')
            # tmux 3.6 defers a restore redraw for an idle client; ask for the refresh
            # the server has already computed instead of waiting out its timer.
            self.tmux('refresh-client')
            self.output = b''
            self.until(lambda token=token: token.encode() in self.output)
            log.unlink()

    @unittest.skipUnless(shutil.which('fzf') and shutil.which('wslpath'), 'requires Linux fzf and wslpath')
    def test_image_picker_dispatches_a_visible_image_without_touching_clipboard(self):
        log = self.root / 'viewer.json'
        viewer = self.home / '.local/bin/powershell.exe'
        viewer.write_text('#!/usr/bin/python3\nimport json, sys\nfrom pathlib import Path\n'
                          f'Path({str(log)!r}).write_text(json.dumps(sys.argv[1:]))\n')
        viewer.chmod(0o755)
        target = self.repo / 'src/picture $;.png'
        target.parent.mkdir()
        target.write_bytes(b'\x89PNG\r\n\x1a\n')
        (self.repo / 'main.py').write_text('pass\n')
        self.tmux('set-buffer', 'clipboard stays')
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(self.repo), 'sh', '-c',
                  '''printf '%s\\n' '"./src/picture $;.png"' 'main.py:3'; sleep 120''')
        self.until(lambda: 'main.py:3' in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        os.write(self.master, b'\x02I')
        self.until(lambda: b'Open image' in self.output)
        self.output = b''
        os.write(self.master, b'\r')
        self.until(log.exists)
        self.until(lambda: b'main.py:3' in self.output)
        args = json.loads(log.read_text())
        script = base64.b64decode(args[-1]).decode('utf-16le')
        windows = subprocess.check_output(['wslpath', '-w', str(target)], text=True).strip()
        self.assertIn('; Open-BootstrapImage -LiteralPath ', script)
        self.assertIn(base64.b64encode(windows.encode('utf-8')).decode('ascii'), script)
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'clipboard stays')
        log.unlink()
        self.output = b''
        os.write(self.master, b'\x02I')
        self.until(lambda: b'Open image' in self.output)
        self.output = b''
        os.write(self.master, b'\x1b')
        self.until(lambda: b'main.py:3' in self.output)
        self.assertFalse(log.exists())
        self.assertEqual(self.tmux('show-buffer').stdout.strip(), 'clipboard stays')

    @unittest.skipUnless(shutil.which('fzf') and shutil.which('zoxide'), 'requires Linux fzf and zoxide')
    def test_workspace_picker_switches_existing_creates_reuses_and_cancels(self):
        self.check_workspace_payload(b'\x02W')

    @unittest.skipUnless(shutil.which('fzf') and shutil.which('zoxide'), 'requires Linux fzf and zoxide')
    def test_native_palette_workspace_switches_creates_reuses_and_cancels(self):
        self.check_workspace_payload(self.palette_payload('Bootstrap.TmuxWorkspace'))

    def check_workspace_payload(self, payload):
        existing = self.tmux('new-session', '-d', '-s', 'targetworkspace', '-P', '-F',
                             '#{session_id}', 'sleep 120').stdout.strip()
        project = self.root / 'project with spaces $(touch BAD)'
        project.mkdir()
        subprocess.run(['zoxide', 'add', str(project)], env=self.env, check=True)
        def session():
            return self.tmux('list-clients', '-F', '#{session_id}').stdout.strip()
        def pick(query):
            self.output = b''
            os.write(self.master, payload)
            self.until(lambda: b'Workspace>' in self.output)
            os.write(self.master, query.encode())
            # fzf filters asynchronously; allow the query to select its match.
            time.sleep(.15)
            os.write(self.master, b'\r')
        pick('targetworkspace')
        try:
            self.until(lambda: session() == existing)
        except AssertionError:
            self.fail('workspace switch failed: ' + repr(self.output[-4000:]))
        pick('project with spaces')
        self.until(lambda: session() != existing)
        created = session()
        self.assertEqual(self.tmux('list-clients', '-F',
                                  '#{pane_current_path}').stdout.strip(), str(project))
        self.assertEqual(self.tmux('show-options', '-qv', '-t', created,
                                  '@bootstrap_project').stdout.strip(), str(project))
        before = self.tmux('list-sessions', '-F', '#{session_id}').stdout
        pick('project with spaces')
        time.sleep(.15)
        self.assertEqual(session(), created)
        self.assertEqual(self.tmux('list-sessions', '-F', '#{session_id}').stdout, before)
        self.assertFalse((self.root / 'BAD').exists())
        self.output = b''
        os.write(self.master, payload)
        self.until(lambda: b'Workspace>' in self.output)
        os.write(self.master, b'\x1b')
        time.sleep(.1)
        self.assertEqual(session(), created)
        self.assertEqual(self.tmux('list-sessions', '-F', '#{session_id}').stdout, before)

    @unittest.skipUnless(shutil.which('fzf') and shutil.which('zoxide'), 'requires Linux fzf and zoxide')
    def test_workspace_picker_rejects_foreign_project_session_name(self):
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        project = self.root / 'collision project'
        project.mkdir()
        subprocess.run(['zoxide', 'add', str(project)], env=self.env, check=True)
        name = 'project-' + hashlib.sha256(str(project).encode()).hexdigest()[:16]
        self.tmux('new-session', '-d', '-s', name, 'sleep 120')
        before = self.tmux('list-sessions', '-F', '#{session_id}').stdout
        result = subprocess.run(['python3', str(ROOT / 'wsl/workspace.py'), client, self.pane],
                                env=dict(self.env, TMUX=self.socket + ',0,0',
                                         FZF_DEFAULT_OPTS='--filter=Project:'), text=True, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('already in use', result.stderr)
        self.assertEqual(self.tmux('list-sessions', '-F', '#{session_id}').stdout, before)
        self.assertEqual(self.tmux('list-clients', '-F',
                                  '#{session_name}').stdout.strip(), 'keys')

    @unittest.skipUnless(shutil.which('fzf'), 'requires Linux fzf')
    def test_workspace_picker_can_switch_existing_sessions_without_zoxide(self):
        client = self.tmux('list-clients', '-F', '#{client_name}').stdout.strip()
        self.tmux('new-session', '-d', '-s', 'targetworkspace', 'sleep 120')
        zoxide = self.home / '.local/bin/zoxide'
        if zoxide.is_symlink():
            zoxide.unlink()
        result = subprocess.run(['python3', str(ROOT / 'wsl/workspace.py'), client, self.pane],
                                env=dict(self.env, TMUX=self.socket + ',0,0',
                                         FZF_DEFAULT_OPTS='--filter=targetworkspace'), text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.tmux('list-clients', '-F',
                                  '#{session_name}').stdout.strip(), 'targetworkspace')

    def test_sixel_negotiation_redraw_and_clear_through_tmux(self):
        # Simulate a SIXEL-capable terminal's primary device-attributes reply.
        # This tests tmux's wire protocol, not Windows Terminal's renderer.
        self.assertNotIn('sixel', self.tmux('list-clients', '-F', '#{client_termfeatures}').stdout)
        os.write(self.master, b'\x1b[?64;4c')
        self.until(lambda: 'sixel' in self.tmux('list-clients', '-F', '#{client_termfeatures}').stdout)
        image = b'\x1bPq"1;1;8;6#0;2;100;0;0!8~\x1b\\'
        self.output = b''
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'python3', '-c',
                  'import os,time; os.write(1,' + repr(image) + '); time.sleep(120)')
        self.until(lambda: re.search(rb'\x1bP[0-9;]*q', self.output) is not None)
        self.assertIn(b';2;100;0;0', self.output)
        self.output = b''
        self.tmux('refresh-client')
        self.until(lambda: re.search(rb'\x1bP[0-9;]*q', self.output) is not None)
        self.assertIn(b';2;100;0;0', self.output)
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'python3', '-c',
                  "import os,time; os.write(1,b'\\x1b[2J\\x1b[H__CLEARED__'); time.sleep(120)")
        self.until(lambda: '__CLEARED__' in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        self.output = b''
        self.tmux('refresh-client')
        self.until(lambda: b'__CLEARED__' in self.output)
        self.assertIsNone(re.search(rb'\x1bP[0-9;]*q', self.output))

    @unittest.skipUnless(shutil.which('chafa'), 'requires the real Linux Chafa encoder')
    def test_shell_image_encoder_reaches_tmux_and_survives_redraw(self):
        image = self.root / 'café image.png'
        write_png(image)
        os.write(self.master, b'\x1b[?64;4c')
        self.until(lambda: 'sixel' in self.tmux('list-clients', '-F', '#{client_termfeatures}').stdout)
        self.output = b''
        self.tmux('respawn-pane', '-k', '-t', self.pane, 'bash', '-c',
                  'python3 "$1" "$2"; printf "\\n__INLINE_DONE__\\n"; sleep 120',
                  'test', str(ROOT / 'wsl/inline-image.py'), str(image))
        self.until(lambda: re.search(rb'\x1bP[0-9;]*q', self.output) is not None)
        self.assertIn(b';2;100;0;0', self.output)
        self.until(lambda: '__INLINE_DONE__' in self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        self.output = b''
        self.tmux('refresh-client')
        self.until(lambda: re.search(rb'\x1bP[0-9;]*q', self.output) is not None)
        self.assertIn(b';2;100;0;0', self.output)

    def test_prefix_help_includes_migrated_macro_bindings_and_can_close(self):
        os.write(self.master, b'\x02?')
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane,
                                    '#{pane_in_mode}').stdout.strip() == '1')
        self.until(lambda: b'bootstrap-fanout' in self.output)
        self.assertIn('bootstrap-fanout', self.tmux('list-keys', '-aN').stdout)
        os.write(self.master, b'q')
        self.until(lambda: self.tmux('display-message', '-p', '-t', self.pane,
                                    '#{pane_in_mode}').stdout.strip() == '0')

    def test_pane_border_shows_its_repository_without_interpreting_style_text(self):
        repo = self.root / 'source #[fg=red]'
        subprocess.run(['git', 'init', '-qb', 'feature/labels', str(repo)], check=True)
        nested = repo / 'nested'
        nested.mkdir()
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(nested), 'sleep 120')
        result = subprocess.run(['bash', str(ROOT / 'wsl/notify.sh'), 'processing'],
                                env=dict(self.env, TMUX=self.socket + ',0,0', TMUX_PANE=self.pane,
                                         BOOTSTRAP_AGENT_NAME='OMP #[fg=green]',
                                         BOOTSTRAP_AGENT_TASK='Repair #[fg=yellow]'),
                                cwd=self.root, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, '')
        self.until(lambda: b'source #[fg=red]@feature/labels' in self.output)
        self.until(lambda: b'OMP #[fg=green]' in self.output)
        self.until(lambda: b'Repair #[fg=yellow]' in self.output)
        self.until(lambda: b'processing' in self.output)

    def test_status_bar_has_room_for_all_agent_states(self):
        for state in ('waiting', 'done', 'processing', 'error'):
            for _ in range(10):
                pane = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
                self.tmux('set-option', '-p', '-t', pane, '@bootstrap_agent', state)
        self.until(lambda: all(text in self.output for text in
                              (b'10 waiting', b'10 done', b'10 processing', b'10 error')))


if __name__ == '__main__':
    unittest.main()
