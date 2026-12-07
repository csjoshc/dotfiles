"""Check styles accepted by the real tmux parser; final appearance is a human gate."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

import test_shell as support

TAB = json.loads((Path(__file__).resolve().parents[2] / 'theme/palette.json').read_text())['agent_status']['tab']


class TmuxStyleTests(unittest.TestCase):
    pane: str
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux

    def check_style(self, scope, option, value):
        self.assertEqual(self.tmux('show-options', '-g' + scope + 'v', option).stdout.strip(), value)

    def test_symlinked_config_starts_in_light_mode(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            config = root / '.tmux.conf'
            config.symlink_to(Path(__file__).resolve().parents[2] / 'lib' / 'tmux' / 'base.conf')
            appearance = root / 'state/dotfiles/appearance'
            appearance.parent.mkdir(parents=True)
            appearance.write_text('light\n')
            env = dict(os.environ, XDG_STATE_HOME=str(root / 'state'))
            env.pop('TMUX', None)
            socket = str(root / 'socket')
            cmd = ['tmux', '-S', socket]
            try:
                subprocess.run(cmd + ['-f', str(config), 'new-session', '-d'], env=env, check=True)
                result = subprocess.run(cmd + ['show-options', '-gv', 'status-style'], env=env,
                                        capture_output=True, text=True, check=True)
                self.assertEqual(result.stdout.strip(), 'bg=#e6e9ef,fg=#4c4f69')
            finally:
                subprocess.run(cmd + ['kill-server'], env=env, capture_output=True, check=False)

    def test_appearance_toggle_remains_accessible_through_tmux_prefix(self):
        result = self.tmux('list-keys', '-T', 'prefix', 'T').stdout
        self.assertIn('appearance.py', result)
        self.assertIn('toggle', result)
        self.assertNotIn('User99', self.tmux('list-keys', '-T', 'root').stdout)

    def test_theme_files_switch_the_live_server_and_restore_dark(self):
        root = Path(__file__).resolve().parents[2] / 'lib' / 'tmux'
        self.tmux('source-file', str(root / 'theme-light.conf'))
        self.check_style('', 'status-style', 'bg=#e6e9ef,fg=#4c4f69')
        self.check_style('w', 'window-status-current-style', 'bg=#1e66f5,fg=#eff1f5,bold')
        self.tmux('source-file', str(root / 'theme-dark.conf'))
        self.check_style('', 'status-style', 'bg=#181825,fg=#cdd6f4')
        self.check_style('w', 'window-status-current-style', 'bg=#89b4fa,fg=#11111b,bold')

    def test_status_style(self):
        self.check_style('', 'status-style', 'bg=#181825,fg=#cdd6f4')

    def test_window_status_style(self):
        self.check_style('w', 'window-status-style', 'bg=#45475a,fg=#cdd6f4')

    def test_window_status_current_style(self):
        self.check_style('w', 'window-status-current-style', 'bg=#89b4fa,fg=#11111b,bold')

    def test_pane_border_style(self):
        self.check_style('w', 'pane-border-style', 'fg=#45475a')

    def test_pane_active_border_style(self):
        self.check_style('w', 'pane-active-border-style', 'fg=#89b4fa')

    def test_active_pane_default_foreground(self):
        self.check_style('w', 'window-active-style', 'fg=#cdd6f4')

    def test_inactive_pane_default_foreground(self):
        self.check_style('w', 'window-style', 'fg=#7f849c')

    def test_message_style(self):
        self.check_style('', 'message-style', 'bg=#89b4fa,fg=#11111b')

    def test_copy_mode_selection_style(self):
        self.check_style('w', 'mode-style', 'bg=#585b70,fg=#cdd6f4')

    def test_agent_state_colors_are_evaluated_for_each_pane(self):
        # idle is the palette's overlay1, not an agent_status colour.
        for state, color in [*((k, TAB[k]) for k in ('waiting', 'done', 'error', 'processing')),
                             ('idle', '#7f849c')]:
            with self.subTest(state=state):
                self.tmux('set-option', '-p', '-t', self.pane, '@bootstrap_agent', state)
                label = self.tmux('display-message', '-p', '-t', self.pane,
                                  '#{E:pane-border-format}').stdout.strip()
                self.assertIn(f'#[fg={color}]{state}#[default]', label)

    def test_menu_style(self):
        self.check_style('', 'menu-style', 'bg=#1e1e2e,fg=#cdd6f4')

    def test_menu_selected_style(self):
        self.check_style('', 'menu-selected-style', 'bg=#89b4fa,fg=#11111b')

    def test_menu_border_style(self):
        self.check_style('', 'menu-border-style', 'fg=#45475a')

    def test_popup_style(self):
        self.check_style('', 'popup-style', 'bg=#1e1e2e,fg=#cdd6f4')

    def test_popup_border_style(self):
        self.check_style('', 'popup-border-style', 'fg=#45475a')


if __name__ == '__main__':
    unittest.main()
