"""Native app prerequisites: real file versions and isolated WinGet boundary."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class HostDefaults(unittest.TestCase):
    def test_app_execution_alias_is_found_without_windowsapps_on_path(self):
        with tempfile.TemporaryDirectory() as directory:
            alias = Path(directory) / 'Microsoft/WindowsApps/winget.exe'
            alias.parent.mkdir(parents=True)
            alias.touch()
            env = dict(os.environ, COMP_REPO=str(ROOT), LOCALAPPDATA=directory)
            script = r'''$ErrorActionPreference='Stop'
. (Join-Path $env:COMP_REPO 'windows/lib/host.ps1')
$env:PATH = Split-Path -Parent (Get-Command pwsh).Source
Resolve-BootstrapHostExecutable -Name winget.exe
'''
            result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', script],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(Path(result.stdout.strip()), alias)


if __name__ == '__main__':
    unittest.main()
