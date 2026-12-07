"""Real Git changes in the same directory refresh shell labels without redraw jobs."""
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from typing import cast

import test_shell as tmux_support

ROOT = Path(__file__).resolve().parents[2]


class TmuxBranchContextTests(unittest.TestCase):
    root: Path
    pane: str
    setUp = tmux_support.TmuxTests.setUp
    tmux = tmux_support.TmuxTests.tmux

    def test_same_directory_switch_updates_only_the_owning_tmux_pane(self):
        repo = self.root / 'repo space'
        subprocess.run(['git', 'init', '-qb', 'main', str(repo)], check=True)
        subprocess.run(['git', '-C', str(repo), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        revision = subprocess.check_output(['git', '-C', str(repo), 'rev-parse', '--short', 'HEAD'], text=True).strip()
        tools = self.root / 'bin'
        tools.mkdir()
        # Pane hooks must use the same tmux provider as the private server.
        (tools / 'tmux').symlink_to(cast(str, shutil.which('tmux')))
        for name in ('starship', 'fzf', 'zoxide'):
            tool = tools / name
            tool.write_text('#!/bin/sh\nexit 0\n')
            tool.chmod(0o755)
        neighbor = self.tmux('split-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        report = self.root / 'labels'
        done = self.root / 'done'
        script = '''
source "$1"
run_hooks() { local hook; for hook in $precmd_functions; do "$hook"; done }
label() { tmux show-options -pqv -t "$TMUX_PANE" @bootstrap_repo_label >> "$2" }
run_hooks; label "$@"
/usr/bin/git switch -qc feature/changed
run_hooks; run_hooks; label "$@"
/usr/bin/git checkout -q --detach
run_hooks; run_hooks; label "$@"
print done > "$3"
sleep 120
'''
        self.tmux('respawn-pane', '-k', '-t', self.pane, '-c', str(repo),
                  'env', 'HOME=' + str(self.root), 'PATH=' + str(tools) + ':/usr/bin:/bin',
                  'zsh', '-dfc', script, 'test', str(ROOT / 'linux/zshrc'), str(report), str(done))
        deadline = time.monotonic() + 8
        while not done.exists() and time.monotonic() < deadline:
            time.sleep(.02)
        self.assertTrue(done.exists(), self.tmux('capture-pane', '-p', '-t', self.pane).stdout)
        self.assertEqual(report.read_text().splitlines(), [
            'repo space@main', 'repo space@feature/changed', 'repo space@' + revision])
        self.assertEqual(self.tmux('show-options', '-pqv', '-t', neighbor,
                                  '@bootstrap_repo_label').stdout.strip(), '')


if __name__ == '__main__':
    unittest.main()
