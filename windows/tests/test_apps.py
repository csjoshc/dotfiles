"""Native app settings contracts; no real application or package installation."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class AppsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bootstrap apps & ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.env = dict(os.environ, APP_TEST_ROOT=str(self.root), APP_REPO=str(ROOT),
                        APPDATA=str(self.root / "roaming"), LOCALAPPDATA=str(self.root / "local"),
                        USERPROFILE=str(self.root / "home"), GIT_CONFIG_NOSYSTEM="1",
                        GIT_CONFIG_GLOBAL=str(self.root / "home/.gitconfig"))
        (self.root / "home").mkdir()

    def run_ps(self, body):
        code = ("$ErrorActionPreference='Stop'; . (Join-Path $env:APP_REPO 'windows/lib/host.ps1'); "
                ". (Join-Path $env:APP_REPO 'windows/lib/apps.ps1'); " + body)
        return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", code],
                              env=self.env, capture_output=True, text=True)

    def test_vscode_dry_run_and_missing_status_do_not_create_files(self):
        cmd = "Set-BootstrapVSCodeDefaults -RepoRoot $env:APP_REPO"
        result = self.run_ps(cmd + " -DryRun")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(list(self.root.iterdir()), [self.root / "home"])

        self.assertNotEqual(self.run_ps(cmd + " -Status").returncode, 0)
        self.assertEqual(list(self.root.iterdir()), [self.root / "home"])

    def test_vscode_seeds_windows_defaults_once_and_preserves_keybindings(self):
        cmd = "Set-BootstrapVSCodeDefaults -RepoRoot $env:APP_REPO"
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        path = self.root / "roaming/Code/User/settings.json"
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        self.assertNotIn("python.defaultInterpreterPath", data)
        self.assertNotIn("terminal.integrated.defaultProfile.osx", data)
        self.assertEqual(data["terminal.integrated.defaultProfile.linux"], "zsh")
        path.write_text('{"mine":true}')
        keys = path.parent / "keybindings.json"
        keys.write_text('[{"key":"mine"}]')
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.read_text(), '{"mine":true}')
        self.assertEqual(keys.read_text(), '[{"key":"mine"}]')

    def test_vscode_back_binding_merges_backs_up_and_preserves_collisions(self):
        cmd = 'Set-BootstrapVSCodeKeybindings -RepoRoot $env:APP_REPO'
        path = self.root / 'roaming/Code/User/keybindings.json'
        self.assertEqual(self.run_ps(cmd + ' -DryRun').returncode, 0)
        self.assertFalse(path.exists())
        self.assertNotEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        expected = {'key': 'alt+[', 'command': 'workbench.action.navigateBack', 'when': 'canNavigateBack'}
        managed = json.loads((ROOT / 'windows/vscode-keybindings.json').read_text())
        self.assertIn(expected, managed)
        self.assertEqual(json.loads(path.read_text()), managed)
        before = path.read_bytes()
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse(list(path.parent.glob('keybindings.json.pre-bootstrap.*')))
        self.assertEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        personal = '[\n // local shortcut\n {"key":"ctrl+alt+p","command":"personal.action"},\n]\n'
        path.write_text(personal)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(path.read_text()), [
            {'key': 'ctrl+alt+p', 'command': 'personal.action'}, *managed])
        backups = list(path.parent.glob('keybindings.json.pre-bootstrap.*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), personal)
        for contents in ('[{"key":"ALT+[","command":"personal.back"}]', '{"not":"an array"}', 'bad json'):
            path.write_text(contents)
            result = self.run_ps(cmd)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_text(), contents)

    def test_vscode_forward_binding_upgrades_back_mapping_with_exact_backup(self):
        cmd = 'Set-BootstrapVSCodeKeybindings -RepoRoot $env:APP_REPO'
        path = self.root / 'roaming/Code/User/keybindings.json'
        path.parent.mkdir(parents=True)
        back = {'key': 'alt+[', 'command': 'workbench.action.navigateBack', 'when': 'canNavigateBack'}
        forward = {'key': 'alt+]', 'command': 'workbench.action.navigateForward', 'when': 'canNavigateForward'}
        original = json.dumps([back, {'key': 'ctrl+alt+p', 'command': 'personal.action'}])
        path.write_text(original)
        self.assertNotEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        self.assertEqual(self.run_ps(cmd + ' -DryRun').returncode, 0)
        self.assertEqual(path.read_text(), original)
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(path.read_text())
        self.assertIn(back, actual)
        self.assertIn(forward, actual)
        self.assertIn({'key': 'ctrl+alt+p', 'command': 'personal.action'}, actual)
        backups = list(path.parent.glob('keybindings.json.pre-bootstrap.*'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), original)
        self.assertEqual(self.run_ps(cmd + ' -Status').returncode, 0)
        collision = json.dumps([back, {'key': 'alt+]', 'command': 'personal.forward'}])
        path.write_text(collision)
        self.assertNotEqual(self.run_ps(cmd).returncode, 0)
        self.assertEqual(path.read_text(), collision)

    def test_native_git_include_keeps_identity_credentials_and_shared_file(self):
        path = self.root / "home/.gitconfig"
        path.write_text('[user]\n name = Native Person\n email = native@example.invalid\n[credential]\n helper = keep\n')
        shared = (ROOT / "git/gitconfig").read_bytes()
        cmd = "Set-BootstrapNativeGit -RepoRoot $env:APP_REPO"
        result = self.run_ps(cmd)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.run_ps(cmd).returncode, 0)
        for key, expected in [("user.name", "Native Person"), ("credential.helper", "keep")]:
            value = subprocess.check_output(["git", "config", "--file", str(path), "--get", key],
                                            cwd=self.root, env=self.env, text=True).strip()
            self.assertEqual(value, expected)
        includes = subprocess.check_output(["git", "config", "--file", str(path), "--get-all", "include.path"],
                                           cwd=self.root, env=self.env, text=True).splitlines()
        self.assertEqual(len(includes), 1)
        self.assertEqual(Path(includes[0]).read_bytes(), shared)
        self.assertEqual((ROOT / "git/gitconfig").read_bytes(), shared)

    @unittest.skipUnless(
        os.name == "nt" and ROOT.drive.lower().strip(chr(92)).partition(chr(92))[0] in ("wsl.localhost", "wsl$"),
        "requires a source checkout on the Windows WSL share",
    )
    def test_native_git_migrates_only_the_old_dotfiles_include(self):
        path = self.root / "home/.gitconfig"
        old = self.root / "home/dotfiles/git/gitconfig"
        other = self.root / "keep.gitconfig"
        path.write_text(f'[include]\n path = "{old.as_posix()}"\n path = "{other.as_posix()}"\n')
        cmd = "Set-BootstrapNativeGit -RepoRoot $env:APP_REPO"
        for suffix in ("", "", " -Status"):
            result = self.run_ps(cmd + suffix)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        installed = self.root / "home/.config/git/dotfiles.gitconfig"
        self.assertEqual(installed.read_bytes(), (ROOT / "git/gitconfig").read_bytes())
        includes = subprocess.check_output(["git", "config", "--file", str(path), "--get-all", "include.path"],
                                           cwd=self.root, env=self.env, text=True).splitlines()
        self.assertEqual(includes, [installed.as_posix(), other.as_posix()])

    def test_extension_failure_is_not_reported_as_success(self):
        stub = "function global:code { if ($args[0] -eq '--list-extensions') { 'ms-vscode-remote.remote-wsl'; $global:LASTEXITCODE=0 } else { $global:LASTEXITCODE=9 } }; "
        result = self.run_ps(stub + "Install-BootstrapVSCodeExtensions -RepoRoot $env:APP_REPO")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("extension", result.stderr.lower())
        result = self.run_ps(stub + "Install-BootstrapVSCodeExtensions -RepoRoot $env:APP_REPO -DryRun")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_obsidian_plugin_version_requirement_is_enforced(self):
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:APP_REPO -InstalledVersion '1.0.0'")
        self.assertNotEqual(result.returncode, 0)
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:APP_REPO -InstalledVersion '99.0.0'")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_obsidian_cli_requires_current_installer_even_with_older_plugins(self):
        manifest = self.root / 'minimum/obsidian/plugins/example/manifest.json'
        manifest.parent.mkdir(parents=True)
        manifest.write_text('{"minAppVersion":"1.0.0"}')
        self.env['MINIMUM_REPO'] = str(self.root / 'minimum')
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.6'")
        self.assertNotEqual(result.returncode, 0)
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.7'")
        self.assertEqual(result.returncode, 0, result.stderr)
        # Importer is excluded on Windows, so its 1.13 minimum cannot raise the
        # installer floor while any other plugin's can.
        importer = self.root / 'minimum/obsidian/plugins/obsidian-importer/manifest.json'
        importer.parent.mkdir(parents=True)
        importer.write_text('{"id":"obsidian-importer","minAppVersion":"1.13.0"}')
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.7'")
        self.assertEqual(result.returncode, 0, result.stderr)
        other = self.root / 'minimum/obsidian/plugins/other/manifest.json'
        other.parent.mkdir(parents=True)
        other.write_text('{"id":"other","minAppVersion":"1.13.0"}')
        result = self.run_ps("Assert-BootstrapObsidianVersion -RepoRoot $env:MINIMUM_REPO -InstalledVersion '1.12.7'")
        self.assertNotEqual(result.returncode, 0)

    def test_apps_owner_runs_each_native_owner_once_in_dry_run_and_status(self):
        # Stubs keep the run off real apps; each owner has its own tests above.
        owners = ["Set-BootstrapNativeGit", "Set-BootstrapVSCodeDefaults", "Set-BootstrapVSCodeKeybindings",
                  "Set-BootstrapRexKeymap", "Install-BootstrapVSCodeExtensions", "Invoke-BootstrapObsidianVaults"]
        stubs = "".join(f"function {name} {{ param($RepoRoot, $Distro, [switch]$DryRun, [switch]$Status) "
                        f"'{name} dry=' + $DryRun + ' status=' + $Status }}; " for name in owners)
        stubs += ("function Get-BootstrapObsidianExecutable { (Get-Process -Id $PID).Path }; "
                  "function Assert-BootstrapObsidianVersion { param($RepoRoot, $InstalledVersion) }; ")
        for mode, dry, status in (("-DryRun", "True", "False"), ("-Status", "False", "True")):
            with self.subTest(mode=mode):
                result = self.run_ps(stubs + f"Invoke-BootstrapApps -RepoRoot $env:APP_REPO -Distro Test {mode}")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(result.stdout.splitlines(),
                                 [f"{name} dry={dry} status={status}" for name in owners])
                self.assertEqual(list(self.root.iterdir()), [self.root / "home"])

    def test_extension_installer_false_success_is_detected(self):
        stub = "function global:code { if ($args[0] -eq '--list-extensions') { 'ms-vscode-remote.remote-wsl' }; $global:LASTEXITCODE=0 }; "
        result = self.run_ps(stub + "Install-BootstrapVSCodeExtensions -RepoRoot $env:APP_REPO")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("verification", result.stderr.lower())


if __name__ == "__main__":
    unittest.main()
