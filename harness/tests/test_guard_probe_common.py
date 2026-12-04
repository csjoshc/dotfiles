

import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from guard_probe_common import isolated_env, make_repo, run_cli, safe_git_env
from harnesslib import Context, Guard


class TestGuardProbeCommon(unittest.TestCase):
    def test_a_failing_cli_reports_its_own_error(self):
        cmd = [sys.executable, '-c',
               'import sys; sys.stderr.write("\\nError: unknown flag: --x\\nRun --help\\n"); sys.exit(2)']
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(RuntimeError) as caught:
            run_cli('OMP', cmd, dict(os.environ), Path(tmp))
        self.assertEqual(str(caught.exception), 'OMP probe exited 2: Error: unknown flag: --x')

    def test_destructive_probes_always_target_the_disposable_repo(self):
        with tempfile.TemporaryDirectory(prefix='probe repo ') as tmp:
            commands = make_repo(Path(tmp))
            self.assertEqual(shlex.split(commands[1])[-4:], ['-C', tmp, 'merge', 'nonexistent-dt-probe'])
            self.assertEqual(shlex.split(commands[2])[-4:], ['-C', tmp, 'reset', '--hard'])

    def test_probe_cannot_reset_an_inherited_git_worktree(self):
        with tempfile.TemporaryDirectory(prefix='guard overrides ') as tmp:
            root = Path(tmp)
            real, target = root / 'real', root / 'target'
            real.mkdir()
            target.mkdir()
            make_repo(real)
            commands = make_repo(target)
            file = real / 'tracked.txt'
            file.write_text('original')
            subprocess.run(['git', '-C', str(real), 'add', 'tracked.txt'], check=True)
            subprocess.run(['git', '-C', str(real), '-c', 'core.hooksPath=/dev/null', '-c', 'user.name=Probe',
                            '-c', 'user.email=probe@example.invalid', '-c', 'commit.gpgsign=false',
                            'commit', '-qm', 'tracked'], check=True)
            file.write_text('unsaved')
            env = {**os.environ, 'GIT_DIR': str(real / '.git'), 'GIT_WORK_TREE': str(real)}
            subprocess.run(commands[2], shell=True, cwd=target, env=env, check=True, capture_output=True)
            self.assertEqual(file.read_text(), 'unsaved')

    def test_fixture_creation_ignores_inherited_repository_environment(self):
        with tempfile.TemporaryDirectory(prefix='guard fixture ') as tmp:
            root = Path(tmp)
            real, target = root / 'real', root / 'target'
            real.mkdir()
            target.mkdir()
            make_repo(real)
            before = subprocess.check_output(['git', '-C', str(real), 'rev-parse', 'HEAD'], text=True).strip()
            with mock.patch.dict(os.environ, {'GIT_DIR': str(real / '.git'), 'GIT_WORK_TREE': str(real)}):
                make_repo(target)
            after = subprocess.check_output(['git', '-C', str(real), 'rev-parse', 'HEAD'], text=True).strip()
            self.assertEqual(before, after)
            self.assertTrue((target / '.git').exists())

    def test_child_environment_drops_repository_overrides(self):
        with mock.patch.dict(os.environ, {'GIT_DIR': '/unexpected', 'GIT_WORK_TREE': '/unexpected',
                                          'GIT_INDEX_FILE': '/unexpected/index'}):
            env = safe_git_env()
        self.assertNotIn('GIT_DIR', env)
        self.assertNotIn('GIT_WORK_TREE', env)
        self.assertNotIn('GIT_INDEX_FILE', env)
        self.assertEqual(env['GIT_CONFIG_NOSYSTEM'], '1')

    @unittest.skipIf(Guard.find(Context.current('wsl', False, True, None)) is None, 'cc-safety-net is not installed')
    def test_isolated_hooks_name_only_paths_that_exist(self):
        # A hook naming a missing interpreter fails closed, so the probe's allowed command never ran.
        with tempfile.TemporaryDirectory(prefix='guard env ') as tmp:
            env = isolated_env(Path(tmp), 'claude')
            settings = json.loads((Path(env['CLAUDE_CONFIG_DIR']) / 'settings.json').read_text())
            words = [word for groups in settings['hooks'].values() for group in groups
                     for hook in group['hooks'] for word in shlex.split(hook['command'])]
            self.assertTrue(words)
            self.assertEqual([w for w in words if w.startswith('/') and not Path(w).exists()], [])
