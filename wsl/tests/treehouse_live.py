# live: linux-only (drives the WSL tmux runtime; the Mac runtime is covered by iterm2/tests)
"""Explicit installed Treehouse lease acceptance on a disposable repository."""
import json
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from typing import cast

import test_shell as support


class TreehouseLeases(unittest.TestCase):
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux
    helper = support.TmuxTests.helper
    # Set by the borrowed TmuxTests.setUp.
    root: Path
    env: dict[str, str]
    pane: str

    def test_real_treehouse_clones_use_distinct_leases_at_the_source_revision(self):
        treehouse = cast(str, shutil.which('treehouse'))
        self.assertIsNotNone(treehouse, 'requires installed Treehouse')
        repo = self.root / 'source repo'
        home = self.root / 'private home'
        home.mkdir()
        pool = self.root / 'private pool'
        env = {key: os.environ[key] for key in ('PATH', 'LANG') if key in os.environ}
        env.update(HOME=str(home), TREEHOUSE_ROOT=str(pool),
                   GIT_CONFIG_NOSYSTEM='1', GIT_CONFIG_GLOBAL=str(home / '.gitconfig'),
                   TMUX=self.env['TMUX'], TMUX_PANE=self.pane)
        def git(*args):
            return subprocess.check_output(['git', *args], env=env, text=True).strip()
        git('init', '-qb', 'parity-base', str(repo))
        git('-C', str(repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
            'commit', '-qm', 'initial', '--allow-empty')
        revision = git('-C', str(repo), 'rev-parse', 'HEAD')
        agent = self.root / 'record.py'
        agent.write_text('import json,os,pathlib,sys,time\n'
                         'pathlib.Path(sys.argv[1]).write_text(json.dumps([os.getcwd(),sys.argv[2:]]))\n'
                         'time.sleep(120)\n')
        leases, panes = [], []
        try:
            for index in range(2):
                record = self.root / f'record-{index}.json'
                args = ['literal space', '$(touch injected)']
                result = self.helper('clone.sh', '/usr/bin/python3', str(agent), str(record), *args,
                                     env=env, cwd=repo)
                self.assertEqual(result.returncode, 0, result.stderr)
                panes.append(result.stdout.strip())
                deadline = time.monotonic() + 5
                while not record.exists() and time.monotonic() < deadline:
                    time.sleep(.02)
                self.assertTrue(record.exists(), 'cloned agent did not start')
                cwd, actual_args = json.loads(record.read_text())
                lease = Path(cwd)
                leases.append(lease)
                self.assertTrue(lease.is_relative_to(pool))
                self.assertNotEqual(lease, repo)
                self.assertEqual(actual_args, args)
                self.assertEqual(git('-C', cwd, 'rev-parse', 'HEAD'), revision)
                self.assertEqual(Path(git('-C', cwd, 'rev-parse', '--path-format=absolute', '--git-common-dir')),
                                 repo / '.git')
                self.assertFalse((lease / 'injected').exists())
            self.assertEqual(len(set(leases)), 2, 'durable leases must not be reused by a second clone')
            self.assertEqual(git('-C', str(repo), 'branch', '--show-current'), 'parity-base')
        finally:
            for pane in panes:
                self.tmux('kill-pane', '-t', pane, check=False)
            for lease in leases:
                subprocess.run([treehouse, 'return', str(lease)], cwd=repo, env=env,
                               capture_output=True, text=True, check=True, timeout=20)


if __name__ == '__main__':
    unittest.main()
