"""Shared WSL appearance state and tmux synchronization contracts."""
import importlib.util
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[2] / "lib" / "appearance.py"
spec = importlib.util.spec_from_file_location("appearance", MODULE)
assert spec is not None and spec.loader is not None
appearance = importlib.util.module_from_spec(spec)
spec.loader.exec_module(appearance)


FAKE_TMUX = ('#!/bin/sh\n'
             'printf "%s\\n" "$*" >> "$FAKE_TMUX_LOG"\n'
             'case "$*" in *show-environment*) printf "WEZTERM_TMUX_DIR=%s\\n" "$FAKE_TMUX_DIR";; esac\n')


class StateTests(unittest.TestCase):
    def test_command_updates_shared_state_and_syncs_tmux(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / 'bin'
            binary.mkdir()
            tmux = binary / 'tmux'
            tmux.write_text(FAKE_TMUX)
            tmux.chmod(0o755)
            tmux_dir = root / 'tmux-themes'
            env = dict(os.environ, PATH=str(binary) + os.pathsep + os.environ['PATH'],
                       XDG_STATE_HOME=str(root / 'state'), FAKE_TMUX_LOG=str(root / 'tmux.log'),
                       FAKE_TMUX_DIR=str(tmux_dir), WEZTERM_TMUX_SERVER='custom-server')
            env.pop('TMUX', None)
            for mode in ('light', 'dark'):
                result = subprocess.run([sys.executable, str(MODULE), 'toggle'], env=env,
                                        capture_output=True, text=True, timeout=10, check=True)
                self.assertEqual(result.stdout.strip(), mode)
                self.assertEqual((root / 'state/dotfiles/appearance').read_text(), mode + '\n')
            log = (root / 'tmux.log').read_text()
            # sync_wezterm asks the server for its config dir instead of naming a checkout path.
            self.assertIn('-L custom-server show-environment -g WEZTERM_TMUX_DIR', log)
            for mode in ('light', 'dark'):
                self.assertIn(f'-L custom-server source-file {tmux_dir}/theme-{mode}.conf', log)

    def test_sync_wezterm_uses_the_theme_directory_the_server_publishes(self):
        server = f'appearance-{os.getpid()}'
        tmux = ['tmux', '-L', server]

        def option(name):
            return subprocess.run(tmux + ['show-options', '-gqv', name],
                                  capture_output=True, text=True, check=True).stdout.strip()

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / 'theme-light.conf').write_text("set -g @test_theme_marker 'yes'\n")
            try:
                subprocess.run(tmux + ['new-session', '-d'], check=True, capture_output=True)
                # No WEZTERM_TMUX_DIR (our tmux.conf sets it): a foreign server is left alone.
                appearance.sync_wezterm('light', server=server)
                self.assertEqual(option('@test_theme_marker'), '')
                subprocess.run(tmux + ['set-environment', '-g', 'WEZTERM_TMUX_DIR', tmp], check=True)
                appearance.sync_wezterm('light', server=server)
                self.assertEqual(option('@test_theme_marker'), 'yes')
            finally:
                subprocess.run(tmux + ['kill-server'], capture_output=True, check=False)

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
