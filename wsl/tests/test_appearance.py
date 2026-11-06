"""Appearance edits preserve Windows Terminal's JSONC settings."""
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
    def test_command_switches_the_managed_terminal_and_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            binary = root / 'bin'
            binary.mkdir()
            appdata = root / 'local'
            settings = appdata / 'Microsoft/Windows Terminal/settings.json'
            settings.parent.mkdir(parents=True)
            settings.write_text('{"theme":"Bootstrap Catppuccin Mocha","keep":1}')
            for name, body in {
                'cmd.exe': '#!/bin/sh\nprintf "C:\\\\Users\\\\Test\\\\AppData\\\\Local\\n"\n',
                'wslpath': '#!/bin/sh\nprintf "%s\\n" "$FAKE_APPDATA"\n',
                'tmux': '#!/bin/sh\nexit 0\n',
            }.items():
                script = binary / name
                script.write_text(body)
                script.chmod(0o755)
            env = dict(os.environ, PATH=str(binary) + os.pathsep + os.environ['PATH'],
                       XDG_STATE_HOME=str(root / 'state'), FAKE_APPDATA=str(appdata))
            env.pop('TMUX', None)
            for mode, theme in [('light', 'Latte Ink'), ('dark', 'Mocha')]:
                result = subprocess.run([sys.executable, str(MODULE), 'toggle'], env=env,
                                        capture_output=True, text=True, timeout=10, check=True)
                self.assertEqual(result.stdout.strip(), mode)
                self.assertIn(theme, settings.read_text())
                self.assertEqual((root / 'state/dotfiles/appearance').read_text(), mode + '\n')


    def test_toggle_round_trip_updates_settings_and_preserves_other_values(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'state/appearance'
            settings = root / 'settings.json'
            original = '{"theme":"Bootstrap Catppuccin Mocha","other":42}'
            settings.write_text(original)
            self.assertEqual(appearance.toggle(state, [settings]), 'light')
            self.assertEqual(state.read_text(), 'light\n')
            self.assertIn('Bootstrap Catppuccin Latte Ink', settings.read_text())
            self.assertEqual(appearance.toggle(state, [settings]), 'dark')
            self.assertEqual(settings.read_text(), original)
            self.assertEqual(state.read_text(), 'dark\n')

    def test_unmanaged_settings_leave_state_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = root / 'appearance'
            state.write_text('dark\n')
            settings = root / 'settings.json'
            settings.write_text('{"theme":"personal"}')
            with self.assertRaises(ValueError):
                appearance.toggle(state, [settings])
            self.assertEqual(state.read_text(), 'dark\n')


class TerminalSettingsTests(unittest.TestCase):
    def test_switch_preserves_comments_nested_values_and_other_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            original = ('// retain header\n{\n  "profiles": {"theme": "personal"},\n'
                        '  "theme": /* retain comment */ "Bootstrap Catppuccin Mocha",\n'
                        '  "other": "// retain literal",\n}\n')
            path.write_text(original, encoding="utf-8")
            appearance.set_terminal_theme(path, "light")
            expected = original.replace("Bootstrap Catppuccin Mocha", "Bootstrap Catppuccin Latte Ink")
            self.assertEqual(path.read_text(encoding="utf-8"), expected)
            appearance.set_terminal_theme(path, "dark")
            self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_unmanaged_or_ambiguous_theme_is_not_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "settings.json"
            for data in ('{"theme":"personal"}', '{"theme":"Bootstrap Catppuccin Mocha", "theme":"other"}',
                         '{"profiles": {"theme":"Bootstrap Catppuccin Mocha"}}', '{"theme":'):
                path.write_text(data, encoding="utf-8")
                with self.assertRaises(ValueError):
                    appearance.set_terminal_theme(path, "light")
                self.assertEqual(path.read_text(encoding="utf-8"), data)
