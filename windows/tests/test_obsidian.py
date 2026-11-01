"""Native Obsidian startup selection with the WSL process boundary isolated."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class ObsidianTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="bootstrap Obsidian & ")
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.registry = self.root / "roaming/obsidian/obsidian.json"
        self.log = self.root / "calls.jsonl"
        self.cli_log = self.root / "cli.jsonl"
        self.env = dict(os.environ, APP_REPO=str(ROOT), APPDATA=str(self.root / "roaming"), LOCALAPPDATA=str(self.root / "local"),
                        USERPROFILE=str(self.root / "home"), OBS_LOG=str(self.log),
                        ProgramFiles=str(self.root / "programs"),
                        OBS_EXIT="0", OBS_RUNNING="0", OBS_CLI_LOG=str(self.cli_log), OBS_CLI_EXIT="0", OBS_CONFIG_DIR=".obsidian", OBS_RUNTIME="[]",
                        OBS_ENABLED=json.dumps(json.loads((ROOT / "obsidian/community-plugins.json").read_text())))
        (self.root / "home").mkdir()
        self.cli = self.root / "local/Programs/Obsidian/Obsidian.com"
        self.cli.parent.mkdir(parents=True)
        self.cli.touch()
        self.cli.with_suffix(".exe").touch()
        self.launch_log = self.root / "launch.json"
        self.env.update(OBS_LAUNCH_LOG=str(self.launch_log), OBS_READY_AFTER="0")

    def write_registry(self, data):
        self.registry.parent.mkdir(parents=True, exist_ok=True)
        self.registry.write_text(json.dumps(data), encoding="utf-8")

    def run_ps(self, args=""):
        # Process contracts: host.ps1 ConvertTo-BootstrapWslPath uses --exec wslpath;
        # bootstrap-wsl.sh accepts --add-vault <absolute path> --update. The shared
        # vault engine's real filesystem behavior is covered in wsl_bridge.py.
        stub = r'''
function global:Start-Sleep { param($Seconds, $Milliseconds) }
function global:Start-Process {
    param($FilePath)
    $registry=Get-Content -Raw -LiteralPath (Join-Path $env:APPDATA 'obsidian/obsidian.json') | ConvertFrom-Json -AsHashtable
    if ($registry.cli -ne $true) { throw 'CLI registry not written before native app launch' }
    if ($env:OBS_EXPECT_SAFE -eq '1') {
        foreach ($entry in $registry.vaults.Values) {
            $settings=Get-Content -Raw -LiteralPath (Join-Path $entry.path '.obsidian/plugins/obsidian-git/data.json') | ConvertFrom-Json
            if ($settings.autoSaveInterval -ne 0 -or $settings.autoPushInterval -ne 0 -or $settings.autoPullInterval -ne 0 -or $settings.autoPullOnBoot -or $settings.autoBackupAfterFileChange -or -not $settings.disablePush -or $settings.pullBeforePush) { throw 'Inherited Git automation still active at native app launch' }
        }
    }
    Set-Content -LiteralPath $env:OBS_LAUNCH_LOG -Value (ConvertTo-Json @{file=$FilePath;cli=$registry.cli})
    $global:fixtureStarted=$true
}
function global:Get-Process { param($Name, $ErrorAction) if ($env:OBS_RUNNING -eq '1') { [pscustomobject]@{Id=12;ProcessName='Obsidian'} } }
function global:wsl.exe {
    Add-Content -LiteralPath $env:OBS_LOG -Value (ConvertTo-Json -Compress -InputObject @($args))
    if ($args -contains 'wslpath') { $global:fixtureVault=[string]$args[-1]; '/mnt/c/' + [IO.Path]::GetFileName([string]$args[-1]); $global:LASTEXITCODE=0; return }
    if ($args -contains 'bootstrap-obsidian-sync-keys') { '["autoSaveInterval","autoPushInterval","autoPullInterval","autoPullOnBoot","disablePush","pullBeforePush","autoBackupAfterFileChange"]'; $global:LASTEXITCODE=0; return }
    if (@($args | Where-Object { "$_" -like '*bootstrap-wsl.sh' }).Count) {
        $remove = @($args | Where-Object { $_ -like 'BOOTSTRAP_REMOVE_PLUGINS=*' } | ForEach-Object { $_.Substring('BOOTSTRAP_REMOVE_PLUGINS='.Length).Split(',') })
        $pluginList = Join-Path $global:fixtureVault '.obsidian/community-plugins.json'
        if ($remove.Count -and (Test-Path -LiteralPath $pluginList)) {
            $enabled = @(Get-Content -Raw -LiteralPath $pluginList | ConvertFrom-Json)
            $kept = @($enabled | Where-Object { $_ -notin $remove })
            if (($kept -join "`n") -cne ($enabled -join "`n")) {
                Set-Content -LiteralPath $pluginList -Value (ConvertTo-Json -InputObject $kept -Compress)
            }
        }
    }
    if ($args -contains '-c') { Get-Content -Raw -LiteralPath (Join-Path $env:APP_REPO 'obsidian/community-plugins.json'); $global:LASTEXITCODE=0; return }
    if ($env:OBS_EXIT -eq '0') {
        $config=Join-Path $global:fixtureVault '.obsidian'
        $list=Join-Path $config 'community-plugins.json'
        if (-not (Test-Path -LiteralPath $list)) {
            New-Item -ItemType Directory -Force -Path $config | Out-Null
            Copy-Item -LiteralPath (Join-Path $env:APP_REPO 'obsidian/community-plugins.json') -Destination $list
        }
    }
    $global:LASTEXITCODE=[int]$env:OBS_EXIT
}
# External process boundary contract: Obsidian 1.12 CLI, https://help.obsidian.md/cli
# Invoke-BootstrapCommand merely wraps the File/Arguments spawn and exit/output.
function global:Invoke-BootstrapCommand {
    param($File, $Arguments)
    if ($File -eq 'wsl.exe') {
        $output = @(& wsl.exe @Arguments)
        return [pscustomobject]@{Output=$output;ExitCode=$global:LASTEXITCODE}
    }
    Add-Content -LiteralPath $env:OBS_CLI_LOG -Value (ConvertTo-Json -Compress -InputObject @{file=$File;args=@($Arguments)})
    if (-not $global:fixtureStarted -or ($Arguments[-1] -eq 'code=app.vault.configDir' -and ++$global:readyAttempts -le [int]$env:OBS_READY_AFTER)) {
        return [pscustomobject]@{Output=@('The CLI is unable to find Obsidian. Please make sure Obsidian is running and try again.');ExitCode=1}
    }
    $output = if ($Arguments[-1] -eq 'code=app.vault.configDir') { $env:OBS_CONFIG_DIR } elseif ($Arguments[-1] -like 'code=(async()=>*') { $env:OBS_RUNTIME } else { $env:OBS_ENABLED }
    [pscustomobject]@{Output=@('2026-10-20 Loading updated app package', "=> $output");ExitCode=[int]$env:OBS_CLI_EXIT}
}
'''
        code = "$ErrorActionPreference='Stop'; . (Join-Path $env:APP_REPO 'windows/lib/host.ps1'); . (Join-Path $env:APP_REPO 'windows/lib/apps.ps1'); . (Join-Path $env:APP_REPO 'windows/lib/obsidian.ps1'); " + stub
        code += "Invoke-BootstrapObsidianVaults -RepoRoot $env:APP_REPO -Distro Ubuntu-24.04 " + args
        return subprocess.run(["pwsh", "-NoProfile", "-NonInteractive", "-Command", code],
                              env=self.env, capture_output=True, text=True)

    def calls(self):
        return [json.loads(line) for line in self.log.read_text(encoding="utf-8-sig").splitlines()] if self.log.exists() else []

    @unittest.skipUnless(shutil.which("node"), "Node required to execute renderer probe")
    def test_runtime_probe_checks_loaded_appearance_css_core_and_plugin_settings(self):
        code = "$ErrorActionPreference='Stop'; . (Join-Path $env:APP_REPO 'windows/lib/obsidian.ps1'); Get-BootstrapObsidianRuntimeCode"
        result = subprocess.run(["pwsh", "-NoProfile", "-Command", code], env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        probe = result.stdout.strip()
        # Execute the actual JavaScript shipped to Obsidian, with independent
        # renderer/filesystem state. Incorrect runtime state must be rejected.
        harness = r"""
const files={
 '.obsidian/appearance.json':{cssTheme:'AnuPpuccin',enabledCssSnippets:['style'],baseFontSize:15},
 '.obsidian/core-plugins.json':{'graph':true,'sync':false},
 '.obsidian/community-plugins.json':['obsidian-style-settings'],
 '.obsidian/plugins/obsidian-style-settings/data.json':{'theme@@accent':'blue'}
};
const appearance=files['.obsidian/appearance.json'];
global.app={vault:{configDir:'.obsidian',getConfig:k=>appearance[k],adapter:{getBasePath:()=>process.env.BAD==='path'?'C:/wrong':'C:/notes',exists:async p=>p in files,read:async p=>JSON.stringify(files[p])}},
 customCss:{theme:'AnuPpuccin',enabledSnippets:new Set(['style']),styleEl:{textContent:'theme css'},extraStyleEls:[{textContent:'snippet css'}]},
 internalPlugins:{plugins:{graph:{enabled:true},sync:{enabled:false}}},
 plugins:{plugins:{'obsidian-style-settings':{settingsManager:{settings:{'theme@@accent':'blue'}}}}}};
if(process.env.BAD==='folder')app.vault.configDir='.other';
if(process.env.BAD==='plugin')app.plugins.plugins={};
if(process.env.BAD==='theme')app.customCss.theme='Default';
if(process.env.BAD==='css')app.customCss.styleEl.textContent='';
if(process.env.BAD==='snippet')app.customCss.extraStyleEls=[];
if(process.env.BAD==='core')app.internalPlugins.plugins.graph.enabled=false;
if(process.env.BAD==='settings')app.plugins.plugins['obsidian-style-settings'].settingsManager.settings['theme@@accent']='red';
Promise.resolve(eval(process.env.PROBE)).then(value=>{console.log(value); if(JSON.parse(value).length)process.exit(3)}).catch(e=>{console.error(e);process.exit(4)});
"""
        for bad in ("", "theme", "css", "snippet", "core", "settings", "folder", "plugin", "path"):
            with self.subTest(bad=bad):
                env = dict(self.env, PROBE=probe.replace("const expectedVault=null;", 'const expectedVault="C:/notes";'), BAD=bad)
                result = subprocess.run(["node", "-e", harness], env=env, capture_output=True, text=True)
                self.assertEqual(result.returncode, 3 if bad else 0, result.stderr + result.stdout)

    def test_first_windows_launch_pauses_inherited_git_timers_but_later_choices_survive(self):
        vault = self.root / "notes"
        git_data = vault / ".obsidian/plugins/obsidian-git/data.json"
        git_data.parent.mkdir(parents=True)
        self.env["OBS_EXPECT_SAFE"] = "1"
        inherited = {"autoSaveInterval": 1, "autoPullInterval": 10, "autoPushInterval": 5,
                     "autoPullOnBoot": True, "disablePush": False, "pullBeforePush": True, "commitMessage": "keep", "autoBackupAfterFileChange": True}
        git_data.write_text(json.dumps(inherited))
        self.write_registry({"vaults": {"notes": {"path": str(vault), "open": True}}})
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        safe = json.loads(git_data.read_text())
        self.assertEqual(safe, dict(inherited, autoSaveInterval=0, autoPullInterval=0, autoPushInterval=0,
                                    autoPullOnBoot=False, disablePush=True, pullBeforePush=False, autoBackupAfterFileChange=False))
        self.assertTrue(list(git_data.parent.glob("data.json.pre-bootstrap.*")))
        self.assertEqual(json.loads((self.root / "local/bootstrap/obsidian-git/notes.pre-bootstrap.json").read_text()), inherited)
        self.assertEqual(json.loads((self.root / "local/bootstrap/obsidian-vaults.json").read_text()), {"vaults": [str(vault)]})
        # After successful enrollment, an explicit user's auto-sync choice is retained.
        self.env["OBS_EXPECT_SAFE"] = "0"
        git_data.write_text(json.dumps(inherited))
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(git_data.read_text()), inherited)

    def test_unfinished_merge_stops_before_any_seed_registry_write_or_app_launch(self):
        vault = self.root / "merging"
        (vault / ".git").mkdir(parents=True)
        (vault / ".git/MERGE_HEAD").write_text("existing merge")
        self.write_registry({"vaults": {"notes": {"path": str(vault), "open": True}}})
        before = self.registry.read_bytes()
        result = self.run_ps()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unfinished Git operation", result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.launch_log.exists())
        self.assertEqual(self.registry.read_bytes(), before)

    def test_native_app_is_launched_after_registry_write_and_cli_readiness_is_bounded(self):
        self.env["OBS_READY_AFTER"] = "3"
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        launch = json.loads(self.launch_log.read_text(encoding="utf-8-sig"))
        self.assertEqual(Path(launch["file"]), self.cli.with_suffix(".exe"))
        self.assertTrue(launch["cli"])
        commands = [json.loads(line)["args"] for line in self.cli_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(cmd[-1] == "code=app.vault.configDir" for cmd in commands), 4)
        self.env["OBS_READY_AFTER"] = "999"
        result = self.run_ps()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("did not become ready", result.stderr)

    def test_normal_launch_vaults_are_seeded_without_losing_other_registry_data(self):
        vault = self.root / "notes & 日本語"
        vault.mkdir()
        note = vault / "private.md"
        note.write_text("untouched")
        data = {"theme": "obsidian", "vaults": {"selected": {"path": str(vault), "ts": 17, "open": True},
                                                "other": {"path": str(self.root / "other"), "ts": 2}}}
        self.write_registry(data)
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        actual = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertTrue(actual.pop("cli"))
        self.assertEqual(actual, data)
        self.assertEqual(note.read_text(), "untouched")
        seed = [call for call in self.calls() if any('bootstrap-wsl.sh' in arg for arg in call)]
        # The shared vault engine skips Excalidraw and removes the Importer for Windows.
        self.assertEqual(seed, [["--distribution", "Ubuntu-24.04", "--exec", "env",
                                "BOOTSTRAP_SKIP_PLUGINS=obsidian-excalidraw-plugin",
                                "BOOTSTRAP_REMOVE_PLUGINS=obsidian-importer",
                                "bash", f"/mnt/c/{ROOT.name}/bootstrap-wsl.sh", "--add-vault",
                                "/mnt/c/notes & 日本語", "--update"]])
        self.assertEqual(len([call for call in self.calls() if 'bootstrap-obsidian-sync-keys' in call]), 1)
        commands = [json.loads(line) for line in self.cli_log.read_text(encoding="utf-8").splitlines()]
        self.assertEqual([cmd["args"] for cmd in commands], [
            ["vault=selected", "eval", "code=app.vault.configDir"],
            ["vault=selected", "plugins:restrict", "off"],
            ["vault=selected", "eval", "code=JSON.stringify(Object.keys(app.plugins.plugins))"],
            commands[-1]["args"]])
        self.assertTrue(commands[-1]["args"][-1].startswith("code=(async()=>"))
        self.assertTrue(all(Path(cmd["file"]) == self.cli for cmd in commands))

    def test_empty_registry_gets_a_deterministic_default_and_rerun_is_idempotent(self):
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertEqual(len(data["vaults"]), 1)
        entry = next(iter(data["vaults"].values()))
        self.assertEqual(Path(entry["path"]), self.root / "home/Documents/Obsidian/Main")
        self.assertTrue(entry["open"])
        stamp = self.registry.stat().st_mtime_ns
        self.assertEqual(self.run_ps().returncode, 0)
        self.assertEqual(self.registry.stat().st_mtime_ns, stamp)

    def test_latest_existing_vault_is_selected_when_none_were_open(self):
        old, latest = self.root / "old", self.root / "latest"
        old.mkdir()
        latest.mkdir()
        self.write_registry({"vaults": {"old": {"path": str(old), "ts": 1},
                                       "latest": {"path": str(latest), "ts": 5},
                                       "deleted": {"path": str(self.root / "gone"), "ts": 99}}})
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.registry.read_text(encoding="utf-8"))["vaults"]
        self.assertTrue(data["latest"]["open"])
        self.assertNotIn("open", data["old"])
        self.assertEqual(len([c for c in self.calls() if any("bootstrap-wsl.sh" in arg for arg in c)]), 1)

    def test_explicit_vault_registration_becomes_next_icon_launch_without_reseeding(self):
        vault = self.root / "explicit notes"
        vault.mkdir()
        shutil.copytree(ROOT / "obsidian", vault / ".obsidian")
        self.write_registry({"vaults": {"old": {"path": str(self.root / "old"), "ts": 1, "open": True}}, "sync": "keep"})
        self.env["OBS_VAULT"] = str(vault)
        result = self.run_ps("-VaultPath $env:OBS_VAULT -RegisterOnly")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads(self.registry.read_text(encoding="utf-8"))
        self.assertEqual(data["sync"], "keep")
        self.assertFalse(data["vaults"]["old"]["open"])
        selected = [entry["path"] for entry in data["vaults"].values() if entry.get("open")]
        self.assertEqual(len(selected), 1)
        self.assertTrue(os.path.samefile(selected[0], vault))
        self.assertFalse(any("bootstrap-wsl.sh" in arg for call in self.calls() for arg in call))
        self.assertTrue(list(self.registry.parent.glob("obsidian.json.pre-bootstrap.*")))

    def test_windows_skips_the_importer_but_keeps_user_enabled_layers(self):
        vault = self.root / "notes"
        config = vault / ".obsidian"
        config.mkdir(parents=True)
        # A machine converted mid-flight: the engine seed (fixture copies the
        # repository layer below) lists the Importer, and an earlier copy of the
        # vault enabled it plus the per-vault excalidraw plugin.
        pre = json.loads((ROOT / "obsidian/community-plugins.json").read_text())
        (config / "community-plugins.json").write_text(json.dumps(pre + ["obsidian-excalidraw-plugin"]))
        self.env["OBS_ENABLED"] = json.dumps(pre + ["obsidian-excalidraw-plugin"])
        self.write_registry({"vaults": {"notes": {"path": str(vault), "open": True}}})
        result = self.run_ps()
        self.assertEqual(result.returncode, 0, result.stderr)
        enabled = json.loads((config / "community-plugins.json").read_text())
        self.assertNotIn("obsidian-importer", enabled)
        self.assertIn("obsidian-excalidraw-plugin", enabled)
        self.assertIn("obsidian-git", enabled)
        stamp = (config / "community-plugins.json").stat().st_mtime_ns
        self.assertEqual(self.run_ps().returncode, 0)
        self.assertEqual(stamp, (config / "community-plugins.json").stat().st_mtime_ns)
        self.assertIn("BOOTSTRAP_SKIP_PLUGINS=", self.log.read_text(encoding="utf-8-sig"))

    def test_wsl_failure_does_not_register_an_unconfigured_startup_vault(self):
        self.env["OBS_EXIT"] = "19"
        result = self.run_ps()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("exit 19", result.stderr)
        self.assertFalse(self.registry.exists())

    def test_dry_run_missing_status_and_running_app_never_mutate_user_files(self):
        result = self.run_ps("-DryRun")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertFalse(self.registry.exists())
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "home/Documents").exists())
        result = self.run_ps("-Status")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.registry.exists())
        self.env["OBS_RUNNING"] = "1"
        result = self.run_ps()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Quit Obsidian", result.stderr)
        self.assertFalse(self.registry.exists())
        self.assertEqual(self.calls(), [])
        self.assertFalse((self.root / "home/Documents").exists())

    def test_malformed_registry_fails_closed(self):
        for invalid in ("{broken", "[]", '{"vaults":[]}', '{"vaults":{"x":{"path":"relative"}}}'):
            with self.subTest(invalid=invalid):
                self.registry.parent.mkdir(parents=True, exist_ok=True)
                self.registry.write_text(invalid)
                result = self.run_ps()
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(self.registry.read_text(), invalid)
                self.assertEqual(self.calls(), [])

    def test_status_checks_files_the_selected_native_vault_will_load(self):
        vault = self.root / "startup"
        shutil.copytree(ROOT / "obsidian", vault / ".obsidian")
        # Runtime packages are installed upstream, never vendored in this repo.
        theme = vault / '.obsidian/themes/AnuPpuccin'
        theme.mkdir(parents=True, exist_ok=True)
        (theme / 'manifest.json').write_text('{}')
        (theme / 'theme.css').write_text('/* fixture */')
        for plugin in json.loads((vault / '.obsidian/community-plugins.json').read_text()):
            directory = vault / '.obsidian/plugins' / plugin
            directory.mkdir(parents=True, exist_ok=True)
            (directory / 'manifest.json').write_text('{}')
            (directory / 'main.js').write_text('// fixture')
        self.write_registry({"cli": True, "vaults": {"primary": {"path": str(vault), "ts": 1, "open": True}}})
        before = self.registry.read_bytes()
        result = self.run_ps("-Status")
        self.assertEqual(result.returncode, 0, result.stderr)
        theme_css = vault / ".obsidian/themes/AnuPpuccin/theme.css"
        theme_bytes = theme_css.read_bytes()
        theme_css.unlink()
        result = self.run_ps("-Status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("appearance file missing", result.stderr)
        theme_css.write_bytes(theme_bytes)
        (vault / ".obsidian/plugins/obsidian-git/main.js").unlink()
        result = self.run_ps("-Status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("obsidian-git/main.js", result.stderr)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertTrue(all("--add-vault" not in call for call in self.calls()))
        (vault / ".obsidian/community-plugins.json").write_text("[]")
        result = self.run_ps("-Status")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("differ from bootstrap layers", result.stderr)

    def test_missing_startup_vault_is_not_recreated(self):
        gone = self.root / "deleted notes"
        self.write_registry({"vaults": {"gone": {"path": str(gone), "ts": 1, "open": True}}})
        before = self.registry.read_bytes()
        result = self.run_ps()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("startup vault is missing", result.stderr)
        self.assertEqual(self.registry.read_bytes(), before)
        self.assertFalse(gone.exists())
        self.assertEqual(self.calls(), [])

    def test_cli_plugin_failure_or_wrong_configuration_folder_is_not_success(self):
        for key, value, expected in [("OBS_CLI_EXIT", "7", "CLI"),
                                     ("OBS_ENABLED", "[]", "not loaded"),
                                     ("OBS_CONFIG_DIR", ".other-config", "Override config folder"),
                                     ("OBS_RUNTIME", '["theme CSS not loaded"]', "runtime configuration differs")]:
            with self.subTest(key=key):
                previous = self.env[key]
                self.env[key] = value
                result = self.run_ps()
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(expected, result.stderr)
                self.env[key] = previous


if __name__ == "__main__":
    unittest.main()
