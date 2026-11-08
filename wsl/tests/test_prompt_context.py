"""Check that WSL prompt context hooks register once and tolerate missing targets."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which('zsh'), 'requires zsh')
class PromptContextTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap prompt ')
        self.addCleanup(self.tmp.cleanup)
        self.home = Path(self.tmp.name)
        tools = self.home / 'bin'
        tools.mkdir()
        for name in ('starship', 'fzf', 'zoxide'):
            path = tools / name
            path.write_text('#!/bin/sh\nexit 0\n')
            path.chmod(0o755)
        # WT_SESSION without TMUX selects the native-notify branch of the context hooks.
        self.env = dict(os.environ, HOME=str(self.home), ZDOTDIR=str(self.home),
                        PATH=str(tools) + ':/usr/bin:/bin', WT_SESSION='test-session', TMUX='')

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
