"""Explicit acceptance: real PowerShell path conversion, WSL engine, native Git.

Run separately on a Windows machine with an initialized WSL2 Ubuntu distro.
No provider fixtures and no writes to the real Linux HOME or real vaults.
"""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DISTRO = os.environ.get("BOOTSTRAP_TEST_DISTRO", "Ubuntu-24.04")


class WslBridge(unittest.TestCase):
    def test_dt_uses_linux_home_and_runtime_checks(self):
        root = self.linux_path(ROOT)
        result = subprocess.run(["wsl.exe", "--distribution", DISTRO, "--exec", "python3", "-B",
                                 f"{root}/tests/dt/dt_platform_test.py", "WslReport", "-v"],
                                capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("test_linked_command_checks_linux_base", result.stderr)
        self.assertNotIn("skipped", result.stderr)

    def test_terminal_profile_launch_honors_home_and_inherited_windows_cwd(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap terminal cwd & ') as directory:
            base = Path(directory)
            env = dict(os.environ, LOCALAPPDATA=str(base / 'local'), BRIDGE_REPO=str(ROOT), BRIDGE_DISTRO=DISTRO)
            code = ("$ErrorActionPreference='Stop'; "
                    ". (Join-Path $env:BRIDGE_REPO 'windows/lib/host.ps1'); "
                    ". (Join-Path $env:BRIDGE_REPO 'windows/lib/apps.ps1'); "
                    "Set-BootstrapTerminalProfile -Distro $env:BRIDGE_DISTRO; "
                    "$s=Get-Content -Raw (Join-Path $env:LOCALAPPDATA 'Microsoft/Windows Terminal/settings.json') | ConvertFrom-Json; "
                    "$s.profiles.list | Where-Object guid -eq $s.defaultProfile | ConvertTo-Json -Compress")
            result = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', code],
                                    env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            profile = json.loads(result.stdout)
            home = subprocess.check_output(['wsl.exe', '--distribution', DISTRO, '--cd', '~',
                                            '--exec', '/bin/pwd'], text=True).strip()
            self.assertEqual(profile['startingDirectory'], '\\\\wsl.localhost\\' + DISTRO + home.replace('/', '\\'))
            self.assertTrue(profile['commandline'].endswith(' --exec zsh -l'))
            self.assertNotIn(' --cd ', profile['commandline'])
            # Exercise the real WSL cwd boundary without sourcing user startup files.
            launch = profile['commandline'].rsplit('--exec', 1)[0] + '--exec /bin/pwd'
            result = subprocess.run(launch, cwd=profile['startingDirectory'], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), home)
            inherited = base / 'inherited space & literal$'
            inherited.mkdir()
            result = subprocess.run(launch, cwd=inherited, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), self.linux_path(inherited))

    def linux_path(self, path):
        script = ". (Join-Path $env:BRIDGE_REPO 'windows/lib/host.ps1'); ConvertTo-BootstrapWslPath -Distro $env:BRIDGE_DISTRO -Path $env:BRIDGE_PATH"
        result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                env=dict(os.environ, BRIDGE_REPO=str(ROOT), BRIDGE_DISTRO=DISTRO,
                                         BRIDGE_PATH=str(path)), capture_output=True, text=True, check=True)
        return result.stdout.strip()

    def test_native_startup_status_resolves_real_wsl_layers_and_detects_drift(self):
        with tempfile.TemporaryDirectory(prefix="bootstrap native startup & ") as directory:
            base = Path(directory)
            vault = base / 'startup notes'
            shutil.copytree(ROOT / 'obsidian', vault / '.obsidian')
            ignore = (ROOT / 'obsidian/vault.gitignore').read_text()
            (vault / '.gitignore').write_bytes((ignore + 'private-cache/\n').encode())
            (vault / '.obsidian/vault.gitignore').unlink()
            plugins_path = vault / '.obsidian/community-plugins.json'
            plugins = json.loads(plugins_path.read_text())
            plugins_path.write_text(json.dumps([plugin for plugin in plugins if plugin != 'obsidian-importer']))
            # Appearance status checks installed upstream packages, not vendored code.
            theme = vault / '.obsidian/themes/AnuPpuccin'
            theme.mkdir(parents=True, exist_ok=True)
            (theme / 'manifest.json').write_text('{}')
            (theme / 'theme.css').write_text('/* fixture */')
            for plugin in json.loads((vault / '.obsidian/community-plugins.json').read_text()):
                package = vault / '.obsidian/plugins' / plugin
                package.mkdir(parents=True, exist_ok=True)
                (package / 'manifest.json').write_text('{}')
                (package / 'main.js').write_text('// fixture')
            registry = base / 'roaming/obsidian/obsidian.json'
            registry.parent.mkdir(parents=True)
            registry.write_text(json.dumps({'cli': True, 'vaults': {
                'primary': {'path': str(vault), 'open': True, 'ts': 1}}}))
            empty_packs = base / 'empty packs'
            empty_packs.mkdir()
            env = dict(os.environ, APPDATA=str(base / 'roaming'), BRIDGE_REPO=str(ROOT),
                       BRIDGE_DISTRO=DISTRO, BOOTSTRAP_PACKS_DIR=self.linux_path(empty_packs))
            env['WSLENV'] = ':'.join(filter(None, [env.get('WSLENV', ''), 'BOOTSTRAP_PACKS_DIR']))
            code = ("$ErrorActionPreference='Stop'; "
                    ". (Join-Path $env:BRIDGE_REPO 'windows/lib/host.ps1'); "
                    ". (Join-Path $env:BRIDGE_REPO 'windows/lib/apps.ps1'); "
                    "Invoke-BootstrapObsidianVaults -RepoRoot $env:BRIDGE_REPO -Distro $env:BRIDGE_DISTRO -Status")
            def status():
                return subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-Command', code],
                                      env=env, capture_output=True, text=True)
            before = registry.read_bytes()
            result = status()
            self.assertEqual(result.returncode, 0, result.stderr)
            ignore_path = vault / '.gitignore'
            ignore_bytes = ignore_path.read_bytes()
            ignore_path.write_bytes(ignore_bytes.replace(b'.trash/\n', b''))
            result = status()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('vault.gitignore', result.stderr)
            ignore_path.write_bytes(ignore_bytes)
            plugins_path.write_text('[]')
            result = status()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn('differs from bootstrap', result.stderr)
            self.assertEqual(registry.read_bytes(), before)

    def test_native_vault_path_round_trip_and_git_interoperability(self):
        with tempfile.TemporaryDirectory(prefix="bootstrap bridge & dollar$ ") as directory:
            base = Path(directory)
            payload = base / "payload"
            (payload / "plugins/obsidian-git").mkdir(parents=True)
            (payload / "appearance.json").write_text('{"theme":"shared"}')
            (payload / "community-plugins.json").write_text('["obsidian-git"]')
            (payload / "plugins/obsidian-git/data.json").write_text('{"autoSaveInterval":1,"autoPushInterval":0,"autoPullInterval":10,"autoPullOnBoot":true,"disablePush":false,"pullBeforePush":true}')
            vault = base / "notes ' & $literal"
            vault.mkdir()
            (vault / "note.md").write_text("preserved")
            script = b'''set -euo pipefail
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
export HOME="$scratch/home"
mkdir -p "$HOME" "$scratch/bin"
export PATH="$scratch/bin:/usr/bin:/bin"
if [[ -n $4 ]]; then cp "$4" "$scratch/bin/jq"; chmod +x "$scratch/bin/jq"; fi
if [[ -n $5 ]]; then export LD_LIBRARY_PATH="$5"; fi
export BOOTSTRAP_OBSIDIAN_BASE="$2"
bash "$1/bootstrap-wsl.sh" --add-vault "$3"
'''
            result = subprocess.run(["wsl.exe", "--distribution", DISTRO, "--exec", "bash", "-s", "--",
                                     self.linux_path(ROOT), self.linux_path(payload), self.linux_path(vault),
                                     os.environ.get("BOOTSTRAP_TEST_JQ", ""),
                                     os.environ.get("BOOTSTRAP_TEST_LIBDIR", "")],
                                    input=script, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr.decode())
            git = subprocess.check_output(["git", "-C", str(vault), "rev-parse", "--is-inside-work-tree"], text=True)
            self.assertEqual(git.strip(), "true")
            self.assertEqual((vault / "note.md").read_text(), "preserved")
            settings = json.loads((vault / ".obsidian/plugins/obsidian-git/data.json").read_text())
            self.assertTrue(settings["disablePush"])
            self.assertFalse(settings["pullBeforePush"])
            self.assertEqual(settings["autoSaveInterval"], 0)
            self.assertFalse((vault / ".obsidian/appearance.json").is_symlink())


if __name__ == "__main__":
    unittest.main()
