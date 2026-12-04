"""Exercise the Windows installer without altering the user's configuration."""
import json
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
            result = subprocess.run(['pwsh.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script],
                                    env=env, capture_output=True, text=True, timeout=30, check=False)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertNotIn('winget missing', result.stdout)
            self.assertIn('WezTerm installed', result.stdout)
            # The config junction's `..` is lexical on Windows; each folder the config climbs to needs its own.
            self.assertIn(r'.config\herdr', result.stdout)
            self.assertIn(r'.config\wsl', result.stdout)

    @unittest.skipUnless(
        os.name == 'nt' and ROOT.drive.lower().strip(chr(92)).partition(chr(92))[0] in ('wsl.localhost', 'wsl$'),
        'requires a source checkout on the Windows WSL share',
    )
    def test_wsl_assets_install_and_refresh_on_the_windows_drive(self):
        with tempfile.TemporaryDirectory() as directory:
            local = Path(directory)
            # An exported source is enough for the installer; a linked worktree cannot own live paths.
            with tempfile.TemporaryDirectory(prefix='wezterm-install-', dir=ROOT) as source_dir:
                source = Path(source_dir)
                (source / 'windows/lib').mkdir(parents=True)
                for relative in (
                    'windows/install-wezterm.ps1', 'windows/lib/host.ps1', 'harness/managed.json', 'herdr/bindings.json',
                    'herdr/herdr_backend.py', 'wezterm/notify.ps1', 'wezterm/wezterm.lua',
                    'wsl/opencode_session_owner.py', 'wsl/procinfo.py', 'wsl/program_clone_lease.py',
                ):
                    destination = source / relative
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(ROOT / relative, destination)
                shutil.copytree(ROOT / 'wezterm/lib', source / 'wezterm/lib')
                env = dict(os.environ, LOCALAPPDATA=directory, INSTALLER=str(source / 'windows/install-wezterm.ps1'))
                script = r"""
Set-Variable -Name HOME -Value $env:LOCALAPPDATA -Force
function global:wezterm-gui { }
function global:git { }
function global:winget { throw 'unexpected install' }
if ($env:INSTALL_HOOKS) { & $env:INSTALLER -AgentHooks } else { & $env:INSTALLER }
exit $LASTEXITCODE
"""
                cmd = ['pwsh.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', script]

                for content in ('first', 'second'):
                    (source / 'wezterm/wezterm.lua').write_text(content, encoding='utf-8')
                    result = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=30, check=False)
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                    installed = local / '.config/wezterm'
                    self.assertEqual((installed / 'wezterm.lua').read_text(encoding='utf-8'), content)
                    self.assertTrue((local / '.config/herdr/bindings.json').is_file())
                    self.assertTrue((local / '.config/wsl/procinfo.py').is_file())
                    self.assertEqual((installed / 'wsl-source').read_text(encoding='utf-8').splitlines()[0],
                                     ROOT.drive.rsplit('\\', 1)[-1])
                    if content == 'first':
                        (installed / 'local.lua').write_text('-- local override', encoding='utf-8')
                    else:
                        self.assertEqual((installed / 'local.lua').read_text(encoding='utf-8'), '-- local override')

                settings_path = local / '.claude/settings.json'
                settings_path.parent.mkdir()
                managed = json.loads((source / 'harness/managed.json').read_text())['claude']
                template = managed['notify']['windows']['command']
                old_command = template.replace('{checkout}', str(local / 'dotfiles')) + ' done'
                foreign = {'type': 'command', 'command': 'foreign notification'}
                hook = {'type': 'command', 'command': old_command}
                settings_path.write_text(json.dumps({'hooks': {'Stop': [{'hooks': [hook, foreign]}]}}))
                result = subprocess.run(cmd, env=dict(env, INSTALL_HOOKS='1'), capture_output=True, text=True,
                                        timeout=30, check=False)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                configured = json.loads(settings_path.read_text(encoding='utf-8-sig'))['hooks']['Stop']
                new_command = template.replace('{checkout}', str(local / 'dotfiles/terminal')) + ' done'
                self.assertEqual(configured, [{'hooks': [dict(hook, command=new_command), foreign]}])


if __name__ == '__main__':
    unittest.main()
