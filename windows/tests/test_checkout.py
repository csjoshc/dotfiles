"""Live configuration writers must refuse linked worktrees before external commands run."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'requires native Windows PowerShell')
class CheckoutTests(unittest.TestCase):
    def test_writers_refuse_a_real_linked_worktree_before_touching_the_home(self):
        with tempfile.TemporaryDirectory(prefix='checkout guard ') as directory:
            base = Path(directory)
            repo = base / 'primary'
            repo.mkdir()
            for name in ('bootstrap.ps1', 'windows/lib/host.ps1', 'windows/install-wezterm.ps1'):
                target = repo / name
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, target)
            git = ['git', '-C', str(repo)]
            subprocess.run([*git, 'init', '-q', '--template=', '-b', 'main'], check=True)
            subprocess.run([*git, 'add', '.'], check=True)
            subprocess.run([*git, '-c', 'user.name=Test', '-c', 'user.email=test@example.com',
                            'commit', '-qm', 'fixture'], check=True)
            worktree = repo / '.worktrees/candidate'
            subprocess.run([*git, 'worktree', 'add', '-qb', 'candidate', str(worktree)], check=True)
            home = base / 'home'
            home.mkdir()
            script = base / 'probe.ps1'
            script.write_text(r'''param($Entry, $FixtureHome)
Set-Variable HOME -Value $FixtureHome -Force
function global:wsl.exe { throw 'unexpected external WSL command' }
function global:winget { throw 'unexpected package command' }
try {
    if ($Entry.EndsWith('bootstrap.ps1')) { & $Entry -NoPackages -NoSync -SkipApps }
    else { & $Entry -AgentHooks }
    exit $LASTEXITCODE
} catch { Write-Error $_; exit 1 }
''', encoding='utf-8')
            for name in ('bootstrap.ps1', 'windows/install-wezterm.ps1'):
                with self.subTest(entry=name):
                    result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-File', str(script),
                                             str(worktree / name), str(home)],
                                            capture_output=True, text=True, timeout=20)
                    self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
                    self.assertIn('primary checkout', result.stdout + result.stderr)
                    self.assertNotIn('unexpected external', result.stdout + result.stderr)
                    self.assertEqual(list(home.iterdir()), [])
