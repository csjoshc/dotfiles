# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Explicit installed Codex foreground/clone acceptance; no sign-in or prompt."""
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import test_shell as support


class CodexClone(unittest.TestCase):
    helper = support.TmuxTests.helper

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='bootstrap codex clone ')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.home = self.root / 'private home'
        (self.home / '.codex').mkdir(parents=True)
        # Test packages are managed by bootstrap; do not let the update dialog
        # intercept this private onboarding fixture. No personal config changes.
        # https://learn.chatgpt.com/docs/config-file/config-reference
        (self.home / '.codex/config.toml').write_text('check_for_update_on_startup = false\n')
        self.socket = str(self.root / 'socket')
        self.process_env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        self.process_env.update(HOME=str(self.home), CODEX_HOME=str(self.home / '.codex'),
                                TERM='xterm-256color')
        self.tmux('-f', str(support.ROOT / 'lib/tmux/base.conf'), 'new-session', '-d', '-s', 'test',
                  '-x', '160', '-y', '60', 'sleep', '120')
        self.addCleanup(lambda: self.tmux('kill-server', check=False))
        self.pane = self.tmux('display-message', '-p', '#{pane_id}').stdout.strip()
        self.env = dict(self.process_env, TMUX=self.tmux('display-message', '-p',
                        '#{socket_path},#{pid},0').stdout.strip(), TMUX_PANE=self.pane)

    def tmux(self, *args, check=True):
        return subprocess.run(['tmux', '-S', self.socket, *args], env=self.process_env,
                              text=True, capture_output=True, check=check)

    def foreground(self, pane):
        result = subprocess.run(['python3', str(support.ROOT / 'herdr/pane-command.py'), pane],
                                env=self.env, capture_output=True)
        if result.returncode:
            return []
        return [os.fsdecode(value) for value in result.stdout.split(b'\0') if value]

    def wait_foreground(self, pane):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            fields = self.foreground(pane)
            if fields and '-C' in fields:
                return fields
            time.sleep(.05)
        self.fail('installed Codex foreground argv was unavailable')

    def wait_onboarding(self, pane):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            screen = self.tmux('capture-pane', '-p', '-t', pane).stdout
            if 'Sign in with ChatGPT' in screen:
                return
            time.sleep(.05)
        self.fail('isolated Codex did not reach sign-in onboarding: ' +
                  self.tmux('capture-pane', '-p', '-t', pane, check=False).stdout[-2400:] +
                  '\nforeground: ' + repr(self.foreground(pane)))

    def test_installed_npm_codex_clone_rewrites_its_source_directory(self):
        binary = shutil.which('codex')
        self.assertIsNotNone(binary, 'run through the configured WSL zsh environment')
        repo = self.root / 'source repo'
        subprocess.run(['git', 'init', '-q', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        lease = self.root / 'leased worktree'
        subprocess.run(['git', '-C', str(repo), 'worktree', 'add', '-qb', 'lease', str(lease)], check=True)
        home = self.home
        # env -i removes provider credentials and personal config inherited by
        # the private tmux server. Stop at onboarding; never send input.
        source = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', '-c', str(repo),
                           '/usr/bin/env', '-i', 'HOME=' + str(home),
                           'CODEX_HOME=' + str(home / '.codex'), 'PATH=' + os.environ['PATH'],
                           'TERM=xterm-256color', binary, '--no-daemon', '--no-alt-screen', '-C', str(repo)).stdout.strip()
        self.wait_onboarding(source)
        original = self.wait_foreground(source)
        self.assertEqual(original[original.index('-C') + 1], str(repo))
        treehouse = self.root / 'treehouse'
        treehouse.write_text(support.TREEHOUSE_LEASE_STUB)
        treehouse.chmod(0o755)
        # The private server was also started with the whitelist environment,
        # so the replayed Node launcher cannot inherit personal credentials.
        result = self.helper('clone.sh', env=dict(self.env, TMUX_PANE=source,
                             PATH=str(self.root) + ':' + os.environ['PATH'], LEASE=str(lease)), cwd=self.root)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.wait_onboarding(result.stdout.strip())
        cloned = self.wait_foreground(result.stdout.strip())
        self.assertEqual(cloned[0], str(lease))
        self.assertEqual(cloned[cloned.index('-C') + 1], str(lease))
        expected = original[1:]
        expected[expected.index('-C') + 1] = str(lease)
        self.assertEqual(cloned[1:], expected)
        self.assertEqual(self.foreground(source), original)


if __name__ == '__main__':
    unittest.main()
