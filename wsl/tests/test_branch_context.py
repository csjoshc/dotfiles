"""Real Git changes in the same directory refresh shell labels without redraw jobs."""
import fcntl
import os
import pty
import select
import shutil
import subprocess
import termios
import time
import unittest
from pathlib import Path

import test_shell as tmux_support
import test_terminal_cwd as shell_support

ROOT = Path(__file__).resolve().parents[2]


class BranchContextTests(unittest.TestCase):
    setUp = shell_support.TerminalCwdTests.setUp

    def test_native_prompt_refreshes_branch_and_detached_head_for_repos_and_worktrees(self):
        # red-first: exempt corrects the bound for the existing direct-HEAD label reader
        original = self.home / 'original repo'
        subprocess.run(['git', 'init', '-qb', 'main', str(original)], check=True)
        subprocess.run(['git', '-C', str(original), '-c', 'user.name=Test', '-c',
                        'user.email=test@example.invalid', 'commit', '-qm', 'initial', '--allow-empty'], check=True)
        worktree = self.home / 'linked worktree'
        subprocess.run(['git', '-C', str(original), 'worktree', 'add', '-qb', 'feature/start', str(worktree)],
                       check=True, capture_output=True)
        gitdir = (worktree / '.git').read_text().strip().removeprefix('gitdir: ')
        (worktree / '.git').write_text('gitdir: ' + os.path.relpath(gitdir, worktree) + '\n')
        revision = subprocess.check_output(['git', '-C', str(original), 'rev-parse', '--short', 'HEAD']).strip()
        log = self.home / 'git-calls'
        wrapper = self.home / 'bin/git'
        wrapper.write_text('#!/bin/sh\nprintf "call\\n" >> "$TEST_GIT_CALLS"\nexec /usr/bin/git "$@"\n')
        wrapper.chmod(0o755)
        script = '''
source "$1"
precmd_functions=(${precmd_functions:#_bootstrap_terminal_cwd})
run_hooks() { local hook; for hook in $precmd_functions; do "$hook"; done }
run_hooks; run_hooks; run_hooks
/usr/bin/git switch -qc "$2"
run_hooks; run_hooks
/usr/bin/git checkout -q --detach
run_hooks; run_hooks
'''
        for index, (repo, branch) in enumerate(((original, 'main'), (worktree, 'feature/start'))):
            with self.subTest(repo=repo):
                nested = repo / 'nested'
                nested.mkdir()
                log.write_text('')
                master, slave = pty.openpty()
                try:
                    changed = 'feature/changed-' + str(index)
                    process = subprocess.Popen(['zsh', '-dfc', script, 'test', str(ROOT / 'wsl/zshrc'), changed],
                        cwd=nested, env=dict(self.env, TEST_GIT_CALLS=str(log)), stdin=slave,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                        preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
                    stdout, stderr = process.communicate(timeout=15)
                    self.assertEqual(process.returncode, 0, stderr)
                    self.assertEqual(stdout, b'')
                    output = b''
                    while select.select([master], [], [], .05)[0]:
                        output += os.read(master, 65536)
                    for suffix in (branch.encode(), changed.encode(), revision):
                        self.assertIn(b'\x1b]0;' + repo.name.encode() + b'@' + suffix + b'\x1b\\', output)
                    self.assertEqual(output.count(b'\x1b]0;'), 3, 'unchanged prompts must not republish')
                    self.assertEqual(len(log.read_text().splitlines()), 0,
                        'repo and worktree HEAD labels must refresh without invoking Git')
                finally:
                    os.close(master)
                    os.close(slave)


class TmuxBranchContextTests(unittest.TestCase):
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
        (tools / 'tmux').symlink_to(shutil.which('tmux'))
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
                  'zsh', '-dfc', script, 'test', str(ROOT / 'wsl/zshrc'), str(report), str(done))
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
