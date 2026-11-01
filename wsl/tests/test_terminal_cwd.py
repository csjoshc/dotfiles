"""Exercise the zsh cwd-reporting hook; stub only the Windows path conversion boundary."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which('zsh'), 'requires zsh')
class TerminalCwdTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap cwd ')
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        tools = self.home / 'bin'
        tools.mkdir()
        for name in ('starship', 'fzf', 'zoxide'):
            path = tools / name
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o755)
        converter = tools / 'wslpath'
        converter.write_text('#!/bin/sh\nprintf "%s" "$2" > "$TEST_PATH_INPUT"\nprintf "%s" "$TEST_WINDOWS_CWD"\n')
        converter.chmod(0o755)
        self.env = dict(os.environ, HOME=str(self.home), ZDOTDIR=str(self.home),
                        PATH=str(tools) + ':/usr/bin:/bin', WT_SESSION='test-session', TMUX='',
                        TEST_PATH_INPUT=str(self.home / 'path-input'),
                        TEST_WINDOWS_CWD='C:\\Projects\\space dir\\café')

    def report(self, **updates):
        script = ('source "$1"; source "$1"; '
                  '(( $+functions[_bootstrap_terminal_cwd] )) || exit 77; '
                  'matches=(${(M)precmd_functions:#_bootstrap_terminal_cwd}); '
                  '(( ${#matches} == 1 )) || exit 78; '
                  '_bootstrap_terminal_cwd')
        return subprocess.run(['zsh', '-dfc', script, 'test', str(ROOT / 'wsl/zshrc')],
                              cwd=self.home, env=dict(self.env, **updates), capture_output=True, timeout=15)

    def test_report_is_exact_and_hook_registration_is_idempotent(self):
        result = self.report()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, b'\x1b]9;9;' + self.env['TEST_WINDOWS_CWD'].encode() + b'\x1b\\')
        self.assertEqual((self.home / 'path-input').read_text(), str(self.home))

    def test_plain_linux_and_tmux_do_not_report_to_outer_terminal(self):
        for env in ({'WT_SESSION': ''}, {'TMUX': '/tmp/socket,1,0'}):
            with self.subTest(env=env):
                result = self.report(**env)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b'')
        self.assertFalse((self.home / 'path-input').exists())

    def test_control_characters_cannot_escape_the_cwd_sequence(self):
        for control in ('\x1b', '\x07', '\r', '\n'):
            result = self.report(TEST_WINDOWS_CWD='C:\\bad' + control + 'path')
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout, b'')

    def test_context_hooks_are_idempotent_and_failures_do_not_break_the_shell(self):
        script = ('source "$1"; source "$1"; '
                  'matches=(${(M)chpwd_functions:#_bootstrap_pane_context}); '
                  '(( ${#matches} == 1 )) || exit 79; '
                  'matches=(${(M)precmd_functions:#_bootstrap_initial_pane_context}); '
                  '(( ${#matches} == 1 )) || exit 80; '
                  'matches=(${(M)precmd_functions:#_bootstrap_refresh_pane_context}); '
                  '(( ${#matches} == 1 )) || exit 82; '
                  '_bootstrap_initial_pane_context; '
                  'matches=(${(M)precmd_functions:#_bootstrap_initial_pane_context}); '
                  '(( ${#matches} == 0 )) || exit 81; '
                  '_bootstrap_pane_context')
        for updates in ({'TMUX': ''}, {'TMUX': '/tmp/absent-bootstrap-server,1,0', 'TMUX_PANE': '%999999'}):
            with self.subTest(updates=updates):
                result = subprocess.run(['zsh', '-dfc', script, 'test', str(ROOT / 'wsl/zshrc')],
                                        cwd=self.home, env=dict(self.env, **updates),
                                        capture_output=True, timeout=15)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout, b'')


if __name__ == '__main__':
    unittest.main()
