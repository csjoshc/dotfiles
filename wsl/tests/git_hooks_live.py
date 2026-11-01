"""Explicit installed pre-commit/gitleaks acceptance in two disposable Git repos."""
import hashlib
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class GitHooksLive(unittest.TestCase):
    def test_real_stage_installs_both_hooks_and_rejects_only_the_synthetic_secret(self):
        for command in ('pre-commit', 'gitleaks'):
            self.assertIsNotNone(shutil.which(command), 'use the configured WSL environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap hooks acceptance ') as temporary:
            root = Path(temporary)
            home = root / 'home'
            home.mkdir()
            repos = [root / 'checkout', home / '.skills']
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
                shutil.copyfile(ROOT / '.pre-commit-config.yaml', repo / '.pre-commit-config.yaml')
                git(repo, 'add', '.pre-commit-config.yaml')
                git(repo, 'commit', '-qm', 'initial')
            script = ('set -euo pipefail; REPO=$1; DRY=$2; GITHOOKS=1; '
                      'source "$3/lib/common.sh"; source "$3/wsl/lib/agents.sh"; wsl_git_hooks')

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


if __name__ == '__main__':
    unittest.main()
