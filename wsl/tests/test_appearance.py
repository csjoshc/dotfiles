"""Shared WSL appearance state and tmux synchronization contracts."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "appearance.py"
spec = importlib.util.spec_from_file_location("appearance", MODULE)
assert spec is not None and spec.loader is not None
appearance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appearance)


class StateTests(unittest.TestCase):
    def test_gui_bridge_finds_installed_tmux_without_a_login_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            installed = root / '.local/bin/tmux'
            installed.parent.mkdir(parents=True)
            installed.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_TMUX_LOG"\n')
            installed.chmod(0o755)
            system = root / 'bin/tmux'
            system.parent.mkdir()
            system.write_text('#!/bin/sh\necho "incompatible tmux" >&2\nexit 1\n')
            system.chmod(0o755)
            state = root / 'state/dotfiles/appearance'
            state.parent.mkdir(parents=True)
            env = dict(os.environ, HOME=tmp, PATH=str(system.parent) + ':/usr/bin:/bin',
                       XDG_STATE_HOME=str(root / 'state'), WEZTERM_AGENT_STATUS_DIR=str(root / 'status'),
                       FAKE_TMUX_LOG=str(root / 'tmux.log'))
            bridge = MODULE.parents[1] / 'wezterm/wsl_bridge.py'
            for mode in ('dark', 'light'):
                state.write_text(mode + '\n')
                result = subprocess.run([sys.executable, str(bridge), 'appearance-apply', 'gui-server'],
                                        env=env, capture_output=True, text=True, timeout=10, check=False)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue((root / 'tmux.log').exists(), 'installed tmux was not called')
                self.assertIn(f'-L gui-server source-file {MODULE.parents[1]}/wezterm/tmux/theme-{mode}.conf',
                              (root / 'tmux.log').read_text())

    def test_command_updates_shared_state_without_editing_terminal_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / 'bin'
            binary.mkdir()
            appdata = root / 'local'
            settings = appdata / 'Microsoft/Windows Terminal/settings.json'
            settings.parent.mkdir(parents=True)
            settings.write_text('{"theme":"Bootstrap Catppuccin Mocha","keep":1}')
            original = settings.read_bytes()
            probe = root / 'windows_terminal_probe'
            for name, body in {
                'cmd.exe': '#!/bin/sh\ntouch "$FAKE_TERMINAL_PROBE"\nexit 1\n',
                'wslpath': '#!/bin/sh\ntouch "$FAKE_TERMINAL_PROBE"\nexit 1\n',
                'tmux': '#!/bin/sh\nprintf "%s\\n" "$*" >> "$FAKE_TMUX_LOG"\nexit 0\n',
            }.items():
                script = binary / name
                script.write_text(body)
                script.chmod(0o755)
            env = dict(os.environ, PATH=str(binary) + os.pathsep + os.environ['PATH'],
                       XDG_STATE_HOME=str(root / 'state'), FAKE_TERMINAL_PROBE=str(probe),
                       FAKE_TMUX_LOG=str(root / 'tmux.log'), WEZTERM_TMUX_SERVER='custom-server')
            env.pop('TMUX', None)
            for mode in ('light', 'dark'):
                result = subprocess.run([sys.executable, str(MODULE), 'toggle'], env=env,
                                        capture_output=True, text=True, timeout=10, check=True)
                self.assertEqual(result.stdout.strip(), mode)
                self.assertEqual(settings.read_bytes(), original)
                self.assertEqual((root / 'state/dotfiles/appearance').read_text(), mode + '\n')
            self.assertFalse(probe.exists(), 'Windows Terminal must not be queried on a theme toggle')
            self.assertIn('-L custom-server source-file', (root / 'tmux.log').read_text())
            env['WEZTERM_AGENT_STATUS_DIR'] = str(root / 'status')
            bridge = MODULE.parents[1] / 'wezterm/wsl_bridge.py'
            result = subprocess.run([sys.executable, str(bridge), 'appearance-toggle', 'custom-server'], env=env,
                                    capture_output=True, text=True, timeout=10, check=True)
            self.assertEqual(result.stdout.strip(), 'light')
            self.assertEqual(settings.read_bytes(), original)
            self.assertEqual((root / 'state/dotfiles/appearance').read_text(), 'light\n')

    def test_toggle_is_atomic_and_cycles_modes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'state/dotfiles/appearance'
            self.assertEqual(appearance.read_mode(path), 'dark')
            self.assertEqual(appearance.toggle(path), 'light')
            self.assertEqual(path.read_bytes(), b'light\n')
            self.assertEqual(appearance.toggle(path), 'dark')
            self.assertEqual(path.read_bytes(), b'dark\n')

    def test_existing_tmux_attention_repaints_without_new_notification(self):
        with tempfile.TemporaryDirectory() as tmp:
            socket = str(Path(tmp) / 'tmux.sock')
            tmux = ['tmux', '-S', socket]
            def run(*args):
                return subprocess.run(tmux + list(args), capture_output=True, text=True, check=True).stdout.strip()
            try:
                run('new-session', '-d', '-s', 'test')
                pane = run('display-message', '-p', '#{pane_id}')
                run('set-option', '-p', '-t', pane, '@bootstrap_agent', 'waiting')
                run('set-option', '-p', '-t', pane, 'window-active-style', 'bg=#4a3524')
                run('set-option', '-g', '@th_tint_waiting', '#f8e0c8')
                run('set-option', '-gw', 'window-style', 'fg=#6c6f85,bg=#dce0e8')
                appearance.repaint_tmux(tmux)
                self.assertEqual(run('show-options', '-pv', '-t', pane, 'window-active-style'), 'bg=#f8e0c8')
            finally:
                subprocess.run(tmux + ['kill-server'], capture_output=True, check=False)


if __name__ == '__main__':
    unittest.main()
