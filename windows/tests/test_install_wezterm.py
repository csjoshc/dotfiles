"""Exercise the Windows installer without altering the user's configuration."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class InstallerTests(unittest.TestCase):
    @unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh.exe'), 'requires native Windows PowerShell')
    def test_dry_run_finds_app_installer_alias_outside_path(self):
        with tempfile.TemporaryDirectory() as directory:
            alias = Path(directory) / 'Microsoft' / 'WindowsApps' / 'winget.exe'
            alias.parent.mkdir(parents=True)
            alias.touch()
            env = dict(os.environ, LOCALAPPDATA=directory, INSTALLER=str(ROOT / 'windows/install-wezterm.ps1'))
            script = r'''
$env:PATH = Split-Path -Parent (Get-Command pwsh.exe).Source
function global:wezterm-gui { }
function global:git { }
& $env:INSTALLER -DryRun
exit $LASTEXITCODE
'''
            result = subprocess.run(['pwsh.exe', '-NoProfile', '-NonInteractive', '-Command', script],
                                    env=env, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('winget missing', result.stdout)
            self.assertIn('WezTerm installed', result.stdout)
            # The config junction's `..` is lexical on Windows; each folder the config climbs to needs its own.
            self.assertIn(r'.config\herdr', result.stdout)
            self.assertIn(r'.config\wsl', result.stdout)


if __name__ == '__main__':
    unittest.main()
