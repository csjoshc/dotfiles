"""Host contracts, using real PowerShell and fake external command boundaries."""
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from typing import IO, cast

ROOT = Path(__file__).resolve().parents[2]
# bootstrap.ps1 and windows/check.ps1 refuse a non-Windows host by reading $IsWindows; the external
# commands they then run are faked below, so off Windows the runner sets it (it is only read-only, not
# constant) and the orchestration contract runs under Linux pwsh. Only drive-letter paths stay native.
FAKE_WINDOWS = '' if os.name == 'nt' else 'Set-Variable -Name IsWindows -Value $true -Force -Scope Global\n'
drive_letters = unittest.skipUnless(os.name == 'nt', "feeds a C:\\ path into -AddVault; Linux pwsh has no C: drive")


class HostTests(unittest.TestCase):
    def test_wsl_unc_checkout_detection(self):
        if not shutil.which("pwsh"):
            self.skipTest("PowerShell is unavailable")
        script = (f". '{ROOT / 'windows/lib/host.ps1'}'; "
                  "'\\\\wsl.localhost\\Ubuntu-24.04\\home\\me\\dotfiles', "
                  "'\\\\wsl$\\Ubuntu-24.04\\home\\me\\dotfiles', "
                  "'C:\\Users\\Me\\dotfiles' | ForEach-Object { Test-BootstrapWslCheckout $_ }")
        result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.splitlines(), ["True", "True", "False"])

    def test_git_guard_links_use_relative_targets(self):
        if not shutil.which("pwsh"):
            self.skipTest("PowerShell is unavailable")
        with tempfile.TemporaryDirectory(prefix="bootstrap guard ") as tmp:
            root = Path(tmp) / "repo"
            (root / "bin/guard").mkdir(parents=True)
            (root / ".git").mkdir()
            for name in ("protect-branches.sh", "protect-refs.sh", "reject-agent-trailer.sh"):
                (root / "bin/guard" / name).write_text("#!/bin/sh\n")
            profile = Path(tmp) / "profile"
            env = dict(os.environ, USERPROFILE=str(profile))
            script = f". '{ROOT / 'windows/lib/host.ps1'}'; Ensure-BootstrapWindowsGitGuard -RepoRoot '{root}'"
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            for name in ("protect-branches", "protect-refs", "reject-agent-trailer"):
                link = profile / f".config/git/{name}"
                target = os.readlink(link)
                self.assertFalse(Path(target).is_absolute(), target)
                self.assertEqual((link.parent / target).resolve(), (root / f"bin/guard/{name}.sh").resolve())

    def test_git_guard_relinks_an_absolute_target(self):
        if not shutil.which("pwsh"):
            self.skipTest("PowerShell is unavailable")
        with tempfile.TemporaryDirectory(prefix="bootstrap guard absolute ") as tmp:
            root = Path(tmp) / "repo"
            (root / "bin/guard").mkdir(parents=True)
            (root / ".git").mkdir()
            for name in ("protect-branches.sh", "protect-refs.sh", "reject-agent-trailer.sh"):
                (root / "bin/guard" / name).write_text("#!/bin/sh\n")
            profile = Path(tmp) / "profile"
            link = profile / ".config/git/protect-branches"
            link.parent.mkdir(parents=True)
            os.symlink(root / "bin/guard/protect-branches.sh", link)
            env = dict(os.environ, USERPROFILE=str(profile))
            script = (f". '{ROOT / 'windows/lib/host.ps1'}'; "
                      f"$g = Get-BootstrapWindowsGitGuardPaths -RepoRoot '{root}' | Select-Object -First 1; "
                      f"Get-BootstrapWindowsGitGuardState -RepoRoot '{root}' -Guard $g; "
                      f"Ensure-BootstrapWindowsGitGuard -RepoRoot '{root}'")
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                    env=env, text=True, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("absolute", result.stdout)
            self.assertIn("RELINKED", result.stdout)
            target = os.readlink(link)
            self.assertFalse(Path(target).is_absolute(), target)
            self.assertEqual((link.parent / target).resolve(), (root / "bin/guard/protect-branches.sh").resolve())

    def test_git_guard_migrates_retired_paths_in_the_same_checkout(self):
        if not shutil.which("pwsh"):
            self.skipTest("PowerShell is unavailable")
        for retired in ("git/guard", "utils/bin/guard"):
            with self.subTest(retired=retired), tempfile.TemporaryDirectory(prefix="guard retired ") as tmp:
                root = Path(tmp) / "repo"
                (root / "bin/guard").mkdir(parents=True)
                (root / ".git").mkdir()
                profile = Path(tmp) / "profile"
                names = ("protect-branches", "protect-refs", "reject-agent-trailer")
                for name in names:
                    (root / f"bin/guard/{name}.sh").write_text("#!/bin/sh\n")
                    link = profile / f".config/git/{name}"
                    link.parent.mkdir(parents=True, exist_ok=True)
                    os.symlink(os.path.relpath(root / retired / f"{name}.sh", link.parent), link)
                env = dict(os.environ, USERPROFILE=str(profile))
                script = (f". '{ROOT / 'windows/lib/host.ps1'}'; "
                          f"Ensure-BootstrapWindowsGitGuard -RepoRoot '{root}'")
                result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                        env=env, text=True, capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr)
                for name in names:
                    link = profile / f".config/git/{name}"
                    self.assertEqual(link.resolve(), root / f"bin/guard/{name}.sh")
                    self.assertFalse(Path(os.readlink(link)).is_absolute())

    def test_git_guard_preserves_old_bootstrap_target(self):
        if not shutil.which("pwsh"):
            self.skipTest("PowerShell is unavailable")
        with tempfile.TemporaryDirectory(prefix="bootstrap guard migration ") as tmp:
            base = Path(tmp)
            root = base / "dotfiles"
            (root / "bin/guard").mkdir(parents=True)
            (root / ".git").mkdir()
            for name in ("protect-branches.sh", "protect-refs.sh", "reject-agent-trailer.sh"):
                (root / "bin/guard" / name).write_text("#!/bin/sh\n")
            profile = base / "profile"
            old_source = profile / "bootstrap/bin/guard/protect-branches.sh"
            old_source.parent.mkdir(parents=True)
            old_source.write_text("#!/bin/sh\n")
            link = profile / ".config/git/protect-branches"
            link.parent.mkdir(parents=True)
            os.symlink(old_source, link)
            env = dict(os.environ, USERPROFILE=str(profile))
            script = f". '{ROOT / 'windows/lib/host.ps1'}'; Ensure-BootstrapWindowsGitGuard -RepoRoot '{root}'"
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                    env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(link.resolve(), old_source.resolve())
            self.assertTrue(old_source.is_file())

    def test_git_guard_link_preserves_unrecognized_symlink(self):
        if not shutil.which("pwsh"):
            self.skipTest("PowerShell is unavailable")
        with tempfile.TemporaryDirectory(prefix="bootstrap guard foreign ") as tmp:
            base = Path(tmp)
            root = base / "dotfiles"
            (root / "bin/guard").mkdir(parents=True)
            (root / ".git").mkdir()
            for name in ("protect-branches.sh", "protect-refs.sh", "reject-agent-trailer.sh"):
                (root / "bin/guard" / name).write_text("#!/bin/sh\n")
            profile = base / "profile"
            foreign = profile / "private/guard.sh"
            foreign.parent.mkdir(parents=True)
            foreign.write_text("#!/bin/sh\n")
            link = profile / ".config/git/protect-branches"
            link.parent.mkdir(parents=True)
            os.symlink(foreign, link)
            env = dict(os.environ, USERPROFILE=str(profile))
            script = f". '{ROOT / 'windows/lib/host.ps1'}'; Ensure-BootstrapWindowsGitGuard -RepoRoot '{root}'"
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", script],
                                    env=env, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(link.resolve(), foreign.resolve())

    def run_host(self, args="", *, missing=False, version=2, fail="", installed=False, distro='Ubuntu-24.04', apps=False,
                 checker=False):
        with tempfile.TemporaryDirectory(prefix="bootstrap host & ") as tmp:
            log = Path(tmp) / "calls.jsonl"
            repo = Path(tmp) / 'repo space & $literal'
            (repo / 'windows/lib').mkdir(parents=True)
            for name in ['bootstrap.ps1', 'windows/check.ps1', 'windows/lib/host.ps1', 'windows/packages.json']:
                shutil.copy2(ROOT / name, repo / name)
            # Exercise the host's invocation contract without installing native WezTerm.
            (repo / 'windows/install-wezterm.ps1').write_text(
                '[CmdletBinding()]\nparam([switch]$DryRun)\n'
                'Add-Content -LiteralPath $env:HOST_LOG -Value '
                '(ConvertTo-Json -Compress -InputObject @(\'wezterm-installer\',[bool]$DryRun))\n'
                "if ($env:HOST_FAIL -eq 'wezterm') { exit 42 }\n"
                'exit 0\n')
            if apps:
                exe = repo / 'local/Programs/Obsidian/Obsidian.exe'
                exe.parent.mkdir(parents=True)
                shutil.copy2(sys.executable, exe)
                plugin = repo / 'obsidian/plugins/example/manifest.json'
                plugin.parent.mkdir(parents=True)
                plugin.write_text('{"minAppVersion":"1.0.0"}')
                (repo / 'windows/lib/apps.ps1').write_text(r'''
function Assert-BootstrapObsidianClosed { Add-Content -LiteralPath $env:HOST_LOG -Value '["closed"]' }
function Assert-BootstrapObsidianVaultReady { param($VaultPath) }
function Invoke-BootstrapObsidianVaults { param($RepoRoot,$Distro,$VaultPath,[switch]$RegisterOnly,[switch]$DryRun)
 Add-Content -LiteralPath $env:HOST_LOG -Value (ConvertTo-Json -Compress -InputObject @('vault-startup',$VaultPath,[bool]$RegisterOnly))
}
function Invoke-BootstrapApps { param($RepoRoot,$Distro,[switch]$DryRun,[switch]$Status)
 Add-Content -LiteralPath $env:HOST_LOG -Value (ConvertTo-Json -Compress -InputObject @('apps', [bool]$Status))
}
''')
            env = dict(os.environ, HOST_LOG=str(log), HOST_REPO=str(repo), HOST_DISTRO=distro,
                       HOST_MISSING=str(int(missing)), HOST_VERSION=str(version),
                       HOST_FAIL=fail, HOST_INSTALLED=str(int(installed)), LOCALAPPDATA=str(repo / 'local'),
                       USERPROFILE=str(Path(tmp) / 'profile'))  # the git guard links land here, not in ~
            Path(env['USERPROFILE']).mkdir()
            runner = FAKE_WINDOWS + r'''
function global:wsl.exe {
    $a = @($args)
    Add-Content -LiteralPath $env:HOST_LOG -Value (ConvertTo-Json -Compress -InputObject (@('wsl') + $a))
    $global:LASTEXITCODE = 0
    if ($a -contains '--list') {
        if ($env:HOST_MISSING -eq '0') { "  NAME STATE VERSION"; "* $env:HOST_DISTRO Running $env:HOST_VERSION" }
    } elseif ($a -contains 'wslpath') {
        '/mnt/c/repo space & dollar$/dotfiles'
    } elseif ($env:HOST_FAIL -eq 'wsl') { $global:LASTEXITCODE = 37 }
}
function global:winget.exe {
    $a = @($args)
    Add-Content -LiteralPath $env:HOST_LOG -Value (ConvertTo-Json -Compress -InputObject (@('winget') + $a))
    $global:LASTEXITCODE = 0
    $id = $a[$a.IndexOf('--id') + 1]
    if ($a[0] -eq 'list' -and $env:HOST_INSTALLED -eq '0' -and -not $global:hostInstalled.ContainsKey($id)) { $global:LASTEXITCODE = -1978335212 }
    elseif ($a[0] -eq 'install' -and $env:HOST_FAIL -eq 'winget') { $global:LASTEXITCODE = 38 }
    elseif ($a[0] -eq 'install' -and $env:HOST_FAIL -ne 'false-success') { $global:hostInstalled[$id] = $true }
    elseif ($a[0] -eq 'list') { $a[$a.IndexOf('--id') + 1] }
}
$global:hostInstalled = @{}
& (Join-Path $env:HOST_REPO ''' + repr('windows/check.ps1' if checker else 'bootstrap.ps1') + ''') ''' + args

            def fixture_state():
                return {p: (p.stat().st_size, p.stat().st_mtime_ns) for p in repo.rglob('*')}

            before = fixture_state() if '-DryRun' in args else None
            result = subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", runner],
                                    env=env, text=True, capture_output=True)
            if before is not None:
                self.assertEqual(before, fixture_state(), 'dry-run changed its source fixture')
            if '-LocalLlm' in args and result.returncode == 0:
                self.assertIn('networkingMode=mirrored', (Path(env['USERPROFILE']) / '.wslconfig').read_text())
            calls = [json.loads(s) for s in log.read_text(encoding="utf-8-sig").splitlines()] if log.exists() else []
            return result, calls

    def test_dry_run_does_not_install_or_execute_linux(self):
        # red-first: exempt preserves dry-run behavior while moving its scan into the fixture
        result, calls = self.run_host('-DryRun')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any('install' in c or 'bash' in c for c in calls), calls)
        self.assertIn('bootstrap-wsl.sh', result.stdout)
        self.assertIn('DRY RUN configure native WezTerm', result.stdout)
        self.assertFalse(any(c[0] == 'wezterm-installer' for c in calls))

    @drive_letters
    def test_add_vault_also_selects_native_startup_after_successful_seed(self):
        # red-first: exempt corrects argument matching; vault startup ordering is unchanged
        result, calls = self.run_host("-AddVault 'C:\\Notes\\My Vault'", apps=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(['vault-startup', 'C:\\Notes\\My Vault', True], calls)
        seed_index = next(i for i, c in enumerate(calls) if c[-3:-1] == ['vault', 'add'])
        self.assertLess(calls.index(['closed']), seed_index)
        self.assertLess(seed_index, next(i for i, c in enumerate(calls) if c[0] == 'vault-startup'))
        self.assertFalse(any(c[0] == 'winget' for c in calls))
        result, calls = self.run_host("-AddVault 'C:\\Notes\\My Vault'", apps=True, fail='wsl')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(c[0] == 'vault-startup' for c in calls))

    def test_invalid_combinations_rejected_before_external_commands(self):
        for args in ['-Order 12', '-Update', '-AddVault x -NoSync', '-Order xx -AddPack x', '-Distro " "']:
            with self.subTest(args=args):
                result, calls = self.run_host(args)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(calls, [])

    def test_missing_distro_is_actionable_and_never_installs(self):
        result, calls = self.run_host(missing=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('wsl --install -d Ubuntu-24.04', result.stderr)
        self.assertFalse(any('install' in c for c in calls))

    def test_wsl1_is_rejected(self):
        result, calls = self.run_host(version=1)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WSL2', result.stderr)
        self.assertFalse(any('install' in c for c in calls))

    def test_installs_only_declared_host_apps(self):
        result, calls = self.run_host()
        self.assertEqual(result.returncode, 0, result.stderr)
        installs = [c for c in calls if c[0:2] == ['winget', 'install']]
        self.assertEqual({c[c.index('--id') + 1] for c in installs},
                         {'Obsidian.Obsidian', 'Microsoft.VisualStudioCode', 'Git.Git'})
        for call in installs:
            self.assertIn('--exact', call)
            self.assertIn('--no-upgrade', call)
            self.assertEqual(call[call.index('--source') + 1], 'winget')

    def test_host_invokes_existing_wezterm_installer_after_packages_and_app_config(self):
        result, calls = self.run_host(apps=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        wezterm = calls.index(['wezterm-installer', False])
        winget = [i for i, call in enumerate(calls) if call[:2] == ['winget', 'install']]
        self.assertTrue(winget)
        self.assertLess(max(winget), wezterm)
        self.assertLess(calls.index(['apps', False]), wezterm)

    def test_wezterm_failure_fails_the_run_after_app_config(self):
        # The installer exits 1 on a shadow ~/.wezterm.lua; that must not skip Obsidian, VS Code or Git.
        result, calls = self.run_host(apps=True, fail='wezterm')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WezTerm installation failed (exit 42)', result.stderr)
        self.assertLess(calls.index(['apps', False]), calls.index(['wezterm-installer', False]))

    def test_skip_apps_preserves_wezterm_and_host_app_state(self):
        result, calls = self.run_host('-SkipApps')
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any(call[0] in ('winget', 'wezterm-installer') for call in calls))

    def test_existing_installs_are_preserved(self):
        result, calls = self.run_host(installed=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(any('install' in c for c in calls))

    def test_setup_rejects_retired_status_before_external_commands(self):
        result, calls = self.run_host('-Status')
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(calls, [])

    def test_dt_windows_check_uses_linux_dt_without_setup_or_installation(self):
        result, calls = self.run_host(checker=True, apps=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        linux = next(c for c in calls if any('utils/tools/dt.py' in str(argument) for argument in c))
        self.assertEqual(linux[:6], ['wsl', '--distribution', 'Ubuntu-24.04', '--exec', 'bash', '-lc'])
        self.assertIn("python3 -B '/mnt/c/repo space & dollar$/dotfiles/utils/tools/dt.py'", linux[6])
        self.assertIn('DT_MANIFEST', linux[6])
        self.assertTrue(linux[6].startswith('exec env -u DT_REPO'), linux[6])
        self.assertFalse(any('install' in c or 'bootstrap-wsl.sh' in str(c) for c in calls), calls)
        self.assertEqual(calls[-1], ['apps', True])

    def test_dt_windows_check_reports_linux_failure_and_still_checks_native_owners(self):
        result, calls = self.run_host(checker=True, apps=True, fail='wsl')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('DRIFT', result.stdout)
        self.assertIn('exit 37', result.stdout)
        self.assertIn(['apps', True], calls)

    def test_arguments_and_repository_path_are_preserved(self):
        result, calls = self.run_host("-RemovePack 'name & $x; literal'")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[-1], ['wsl', '--distribution', 'Ubuntu-24.04', '--exec', 'env',
                                    'BOOTSTRAP_SKIP_PLUGINS=obsidian-excalidraw-plugin',
                                    'BOOTSTRAP_REMOVE_PLUGINS=obsidian-importer',
                                    'BOOTSTRAP_WSL_WINDOWS_HOST=1', 'python3', '-B',
                                    '/mnt/c/repo space & dollar$/dotfiles/utils/tools/dt.py',
                                    'pack', 'remove', 'name & $x; literal'])
        self.assertFalse(any('install' in c for c in calls))

    def test_local_llm_option_is_forwarded_to_wsl_setup(self):
        result, calls = self.run_host('-LocalLlm -NoPackages -SkipApps')
        self.assertEqual(result.returncode, 0, result.stderr)
        linux = next(c for c in calls if 'BOOTSTRAP_WSL_WINDOWS_HOST=1' in c)
        self.assertEqual(linux[-4:], ['bash', '/mnt/c/repo space & dollar$/dotfiles/bootstrap-wsl.sh',
                                      '--no-packages', '--local-llm'])

    def test_add_pack_runs_dt_pack_add_with_the_setup_options_then_the_windows_steps(self):
        result, calls = self.run_host("-AddPack x -Order 07 -NoSync -AgentHooks -SkipApps")
        self.assertEqual(result.returncode, 0, result.stderr)
        linux = [c for c in calls if 'BOOTSTRAP_WSL_WINDOWS_HOST=1' in c]
        self.assertEqual([c[c.index('BOOTSTRAP_WSL_WINDOWS_HOST=1') + 1:] for c in linux], [
            ['python3', '-B', '/mnt/c/repo space & dollar$/dotfiles/utils/tools/dt.py', 'pack', 'add',
             '/mnt/c/repo space & dollar$/dotfiles', '--order', '07', '--no-sync', '--agent-hooks']])

    def test_git_hooks_runs_dt_hooks_after_the_full_linux_run(self):
        result, calls = self.run_host("-GitHooks -SkipApps")
        self.assertEqual(result.returncode, 0, result.stderr)
        linux = [c[c.index('BOOTSTRAP_WSL_WINDOWS_HOST=1') + 1:] for c in calls if 'BOOTSTRAP_WSL_WINDOWS_HOST=1' in c]
        self.assertEqual(linux, [['bash', '/mnt/c/repo space & dollar$/dotfiles/bootstrap-wsl.sh'],
                                 ['python3', '-B', '/mnt/c/repo space & dollar$/dotfiles/utils/tools/dt.py', 'hooks']])
        result, calls = self.run_host("-GitHooks -SkipApps", fail='wsl')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('WSL bootstrap failed (exit 37)', result.stderr)
        self.assertFalse(any('hooks' in c for c in calls))

    @drive_letters
    def test_windows_action_path_is_converted(self):
        result, calls = self.run_host("-AddVault 'C:\\vault space & $x' -Update")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue(any(c[-1] == 'C:\\vault space & $x' and 'wslpath' in c for c in calls))
        self.assertEqual(calls[-1][-4:], ['vault', 'add', '/mnt/c/repo space & dollar$/dotfiles', '--update'])

    def test_distro_spaces_and_metacharacters_are_literal_arguments(self):
        distro = 'Ubuntu space & $x; literal'
        result, calls = self.run_host("-SkipApps -Distro 'Ubuntu space & $x; literal'", distro=distro)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(calls[-1][2], distro)

    def test_native_arguments_preserve_quotes_empty_values_and_metacharacters(self):
        with tempfile.TemporaryDirectory(prefix='native argv & ') as tmp:
            script = Path(tmp) / 'echo args.py'
            script.write_text('import json,sys; print(json.dumps(sys.argv[1:]))', encoding='utf-8')
            env = dict(os.environ, HOST_LIB=str(ROOT / 'windows/lib/host.ps1'), HOST_PYTHON=sys.executable, HOST_ECHO=str(script))
            command = r'''. $env:HOST_LIB
$r = Invoke-BootstrapCommand -File $env:HOST_PYTHON -Arguments @($env:HOST_ECHO, '', 'a b', 'literal "quotes"', 'x & $y; `z')
$r.Output
exit $r.ExitCode'''
            result = subprocess.run(['pwsh', '-NoProfile', '-Command', command], env=env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), ['', 'a b', 'literal "quotes"', 'x & $y; `z'])

    def test_command_failures_propagate(self):
        for failure in ['winget', 'wsl', 'wezterm']:
            with self.subTest(failure=failure):
                result, calls = self.run_host(fail=failure)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn('failed', result.stderr)

    def test_linux_failure_stops_before_host_app_installation(self):
        result, calls = self.run_host(fail='wsl')
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(any(c[0] == 'winget' for c in calls))
        self.assertFalse(any(c[0] == 'wezterm-installer' for c in calls))

    def test_successful_install_must_pass_post_install_detection(self):
        result, calls = self.run_host(fail='false-success')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('verification failed', result.stderr)

    def test_linux_progress_is_visible_before_child_exits(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap stream ') as tmp:
            # bootstrap rejects a linked worktree as its repo, so run the copy fixture
            # the other host tests use instead of pointing at this linked worktree.
            repo = Path(tmp) / 'primary'
            (repo / 'windows/lib').mkdir(parents=True)
            for name in ('bootstrap.ps1', 'windows/lib/host.ps1', 'windows/packages.json'):
                shutil.copy2(ROOT / name, repo / name)
            child = Path(tmp) / 'progress.py'
            release = Path(tmp) / 'release'
            child.write_text(
                'import pathlib,sys,time\n'
                'print("LINUX_PROGRESS", flush=True)\n'
                'deadline=time.monotonic()+8\n'
                'while not pathlib.Path(sys.argv[1]).exists() and time.monotonic()<deadline: time.sleep(.05)\n',
                encoding='utf-8')
            env = dict(os.environ, HOST_REPO=str(repo), HOST_PYTHON=sys.executable,
                       HOST_PROGRESS=str(child), HOST_RELEASE=str(release), USERPROFILE=str(Path(tmp) / 'profile'))
            runner = FAKE_WINDOWS + r'''
function global:wsl.exe {
    $global:LASTEXITCODE = 0
    if ($args -contains '--list') { '* Ubuntu-24.04 Running 2' }
    elseif ($args -contains 'wslpath') { '/mnt/c/repo' }
    else { & $env:HOST_PYTHON $env:HOST_PROGRESS $env:HOST_RELEASE }
}
& (Join-Path $env:HOST_REPO 'bootstrap.ps1') -SkipApps
'''
            proc = subprocess.Popen(['pwsh', '-NoProfile', '-Command', runner], env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            lines: queue.Queue[str] = queue.Queue()
            # stdout=PIPE above, so it is never None.
            reader = threading.Thread(target=lambda: lines.put(cast(IO[str], proc.stdout).readline()), daemon=True)
            reader.start()
            progress = None
            running = False
            try:
                try:
                    progress = lines.get(timeout=30)
                    running = proc.poll() is None
                except queue.Empty:
                    pass
            finally:
                release.touch()
                reader.join(timeout=30)
                _, stderr = proc.communicate(timeout=30)
            self.assertEqual(proc.returncode, 0, stderr)
            self.assertEqual(progress, 'LINUX_PROGRESS\n', 'Linux progress was buffered until the child exited')
            self.assertTrue(running, 'Progress must appear while the Linux child is still waiting')


if __name__ == '__main__':
    unittest.main()
