"""Explicit installed pre-commit/gitleaks acceptance in the single repo."""
import hashlib
import importlib.util
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
_spec = importlib.util.spec_from_file_location('impact', ROOT / 'lib/tools/impact.py')  # link-ok: base package owns the repository tooling
assert _spec and _spec.loader
impact = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(impact)


class GitHooksLive(unittest.TestCase):
    def test_real_stage_installs_repo_hook_and_rejects_only_the_synthetic_secret(self):
        for command in ('pre-commit', 'gitleaks'):
            self.assertIsNotNone(shutil.which(command), 'use the configured WSL environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap hooks acceptance ') as temporary:
            root = Path(temporary)
            home = root / 'home'
            home.mkdir()
            repos = [root / 'checkout']
            env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
            env.update(HOME=str(home), PRE_COMMIT_HOME=str(root / 'pre-commit-cache'),
                       GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')

            def git(repo, *args, check=True):
                return subprocess.run(['git', '-C', str(repo), *args], env=env,
                                      text=True, capture_output=True, check=check, timeout=30)

            for repo in repos:
                git(root, 'init', '-q', str(repo))
                git(repo, 'config', 'user.name', 'Test')
                git(repo, 'config', 'user.email', 'test@example.invalid')
                (repo / 'lib/platform').mkdir(parents=True)
                shutil.copyfile(ROOT / 'lib/platform/agents.sh', repo / 'lib/platform/agents.sh')  # link-ok: base package owns the platform library
                shutil.copyfile(ROOT / '.pre-commit-config.yaml', repo / '.pre-commit-config.yaml')
                git(repo, 'add', '.pre-commit-config.yaml')
                git(repo, 'commit', '-qm', 'initial')
            script = ('set -euo pipefail; REPO=$1; DRY=$2; '
                      'source "$3/lib/shell/common.sh"; source "$3/linux/wsl/agents.sh"; linux_git_hooks wsl')  # link-ok: base package owns the shared shell library

            def install(dry):
                result = subprocess.run(['bash', '-c', script, 'test', str(repos[0]), str(dry), str(ROOT)],
                                        env=env, capture_output=True, text=True, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)

            install(1)
            self.assertTrue(all(not (repo / '.git/hooks/pre-commit').exists() for repo in repos))
            install(0)
            installed = [(repo / '.git/hooks/pre-commit').read_bytes() for repo in repos]
            install(0)
            self.assertEqual([(repo / '.git/hooks/pre-commit').read_bytes() for repo in repos], installed)
            for repo in repos:
                with self.subTest(repo=repo.name):
                    (repo / 'clean.txt').write_text('ordinary staged content\n')
                    git(repo, 'add', 'clean.txt')
                    git(repo, 'commit', '-qm', 'clean content')
                    head = git(repo, 'rev-parse', 'HEAD').stdout
                    # Generated fixture is only a detector-shaped string, never
                    # a provisioned credential. Do not print it in failure output.
                    synthetic = 'ghp_' + hashlib.sha256(b'bootstrap detector proof').hexdigest()[:36]
                    (repo / 'synthetic.txt').write_text('token = "' + synthetic + '"\n')
                    git(repo, 'add', 'synthetic.txt')
                    blocked = git(repo, 'commit', '-qm', 'must be rejected', check=False)
                    self.assertNotEqual(blocked.returncode, 0)
                    self.assertIn('gitleaks', blocked.stdout + blocked.stderr)
                    self.assertNotIn(synthetic, blocked.stdout + blocked.stderr)
                    self.assertEqual(git(repo, 'rev-parse', 'HEAD').stdout, head)
                    self.assertIn('A  synthetic.txt', git(repo, 'status', '--short').stdout)
                    # Restage sanitized fixture to prove ordinary commits recover.
                    (repo / 'synthetic.txt').write_text('ordinary replacement\n')
                    git(repo, 'add', 'synthetic.txt')
                    git(repo, 'commit', '-qm', 'sanitized content')
                    self.assertEqual(git(repo, 'status', '--porcelain').stdout, '')

    def test_dt_hooks_gates_a_push_and_preserves_the_hook_that_was_there(self):
        release = os.uname().release.lower()
        is_wsl = bool(os.environ.get('WSL_INTEROP')) or 'microsoft' in release or 'wsl' in release
        for command in ('pre-commit', 'gitleaks'):
            self.assertIsNotNone(shutil.which(command), 'use the configured Linux or macOS environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap push acceptance ') as temporary:
            root = Path(temporary)
            home, origin, repo = root / 'home', root / 'origin.git', root / 'checkout'
            home.mkdir()
            env = {name: os.environ[name] for name in ('PATH', 'LANG') if name in os.environ}
            env.update(HOME=str(home), PRE_COMMIT_HOME=str(root / 'pre-commit-cache'), LEGACY_LOG=str(root / 'legacy'),
                       GIT_CONFIG_GLOBAL='/dev/null', GIT_CONFIG_NOSYSTEM='1')

            def git(cwd, *args, check=True):
                return subprocess.run(['git', '-C', str(cwd), *args], env=env,
                                      text=True, capture_output=True, check=check, timeout=300)

            # The hooks run this repo's own scripts, so the checkout is a copy of it with a remote of its own.
            impact.copy_checkout(ROOT, repo)
            git(root, 'init', '-q', '--bare', '-b', 'main', str(origin))
            git(root, 'init', '-q', '-b', 'main', str(repo))
            git(repo, 'config', 'user.name', 'Test')
            git(repo, 'config', 'user.email', 'test@example.invalid')
            git(repo, 'add', '-Af')
            git(repo, 'commit', '-qm', 'main')
            git(repo, 'remote', 'add', 'origin', str(origin))
            git(repo, 'push', '-q', 'origin', 'main')
            git(repo, 'switch', '-qc', 'change')
            (repo / 'note.txt').write_text('a change with no test log\n')
            git(repo, 'add', 'note.txt')
            git(repo, 'commit', '-qm', 'change')
            # A hook pre-commit did not write, as the branch guard of git/template/hooks/pre-push is.
            guard = '#!/bin/sh\necho ran >> "$LEGACY_LOG"\n'
            (repo / '.git/hooks/pre-push').write_text(guard)
            (repo / '.git/hooks/pre-push').chmod(0o755)
            installed = subprocess.run(['bash', str(repo / 'utils/lib/admin.sh'), 'hooks'], env=env, cwd=repo,
                                       capture_output=True, text=True, timeout=60)
            self.assertEqual(installed.returncode, 0, installed.stderr)

            blocked = git(repo, 'push', 'origin', 'change', check=False)
            self.assertNotEqual(blocked.returncode, 0, blocked.stdout + blocked.stderr)
            self.assertIn('no finished `tests/run.sh --fast` log', blocked.stdout + blocked.stderr)
            self.assertEqual(git(origin, 'branch', '--list', 'change').stdout, '')

            # The valid fixture: a finished, passing longrun log of the fast run for the pushed tree.
            logs = repo / '.agent-local/logs'
            logs.mkdir(parents=True, exist_ok=True)
            tree = git(repo, 'rev-parse', 'HEAD^{tree}').stdout.strip()
            (logs / 'fast.log').write_text(f'state={tree}\nlongrun: fast in {repo}: tests/run.sh --fast \npass bootstrap 1s\n')
            (logs / 'fast.log.exit').write_text('0\n')
            passed = git(repo, 'push', 'origin', 'change', check=False)
            self.assertEqual(passed.returncode, 0, passed.stdout + passed.stderr)
            self.assertEqual(git(origin, 'rev-parse', 'change').stdout, git(repo, 'rev-parse', 'HEAD').stdout)

            if is_wsl:
                # WSL must preserve the Windows hook without executing it under Linux.
                self.assertEqual((repo / '.git/hooks/pre-push.legacy.windows').read_text(), guard)
                self.assertFalse((root / 'legacy').exists())
            else:
                # Native Linux still runs the prior hook before the push gate.
                self.assertEqual((repo / '.git/hooks/pre-push.legacy').read_text(), guard)
                self.assertEqual((root / 'legacy').read_text(), 'ran\nran\n')


if __name__ == '__main__':
    unittest.main()
