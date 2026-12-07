"""The opt-in combined gate runs each existing test surface once, without desktop input."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'requires native Windows PowerShell')
class NativeRuntimeRunnerTests(unittest.TestCase):
    def run_gate(self, empty=''):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            tests = root / 'wezterm/tests'
            tests.mkdir(parents=True)
            source = Path(__file__).resolve().parents[2] / 'wezterm/tests/run.ps1'
            shutil.copyfile(source, tests / 'run.ps1')
            # run.ps1 defines this wrapper/report protocol; real WezTerm exercises it in the gate.
            (root / 'wezterm.ps1').write_text(r'''$wrapper = $args[1]
$suite = [IO.Path]::GetFileNameWithoutExtension($wrapper)
$source = Get-Content -Raw -LiteralPath $wrapper
$report = [regex]::Match($source, 'io.stderr = assert\(io.open\("([^"]+)"').Groups[1].Value
Add-Content -LiteralPath $env:PROBE_RECEIPTS -Value "$suite=$env:WEZTERM_FRONTEND"
if ($suite -eq $env:PROBE_EMPTY -or ($suite -eq 'windows' -and $env:WEZTERM_FRONTEND -ne 'native')) {
    [IO.File]::WriteAllText($report, '')
} else {
    [IO.File]::WriteAllText($report, "$($suite.ToUpperInvariant()) TEST: 1 passed, 0 failed`n")
}
$global:LASTEXITCODE = 0
''', encoding='utf-8')
            (root / 'probe.ps1').write_text(r'''$env:WEZTERM_FRONTEND = 'tmux'
$env:PROBE_RECEIPTS = Join-Path $PSScriptRoot 'receipts.txt'
function python { $global:LASTEXITCODE = 0 }
function wsl.exe {
    if ($args -contains 'wslpath') { '/fixture/tmux_wsl_test.py' }
    $global:LASTEXITCODE = 0
}
try {
    & "$PSScriptRoot/wezterm/tests/run.ps1" -WezTerm "$PSScriptRoot/wezterm.ps1"
    $result = $LASTEXITCODE
} catch {
    Write-Output $_.Exception.Message
    $result = 99
}
Write-Output "RESTORED=$env:WEZTERM_FRONTEND"
exit $result
''', encoding='utf-8')
            result = subprocess.run(['pwsh', '-NoProfile', '-File', str(root / 'probe.ps1')],
                                    capture_output=True, text=True, timeout=30,
                                    env={**os.environ, 'PROBE_EMPTY': empty})
            receipts = (root / 'receipts.txt').read_text(encoding='utf-8-sig').splitlines()
            return result, receipts

    def test_native_suites_ignore_and_restore_the_inherited_frontend(self):
        result, receipts = self.run_gate()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(receipts, [f'{suite}=native' for suite in
                                   ('logic', 'windows', 'workspace', 'palette', 'links', 'prune')])
        self.assertIn('RESTORED=tmux', result.stdout)

    def test_empty_report_fails_the_suite_and_continues_the_gate(self):
        result, receipts = self.run_gate(empty='windows')
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn('FAIL windows:', result.stdout)
        self.assertIn('WINDOWS RUNTIME GATE: 1 failing suites', result.stdout)
        self.assertEqual(len(receipts), 6)
        self.assertIn('RESTORED=tmux', result.stdout)


@unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell')
class CombinedRunnerTests(unittest.TestCase):
    """The gate runs each check file once, in its own process, and keeps going after a failure. The files
    run at four workers, so their start order is no contract; each one's presence and the exit code are."""

    # The wsl suite runs dt_platform_test.py on Linux, so run.ps1 runs it only on native Windows.
    DT = ['dt-native'] if os.name == 'nt' else []
    # The bindings contract runs on native Windows with the dt check, not in the container units.
    BINDINGS = ['bindings'] if os.name == 'nt' else []

    def run_probe(self, *switches):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            native = root / 'windows/tests'
            wezterm = root / 'wezterm/tests'
            native.mkdir(parents=True)
            wezterm.mkdir(parents=True)
            (root / 'tests/terminal/unit').mkdir(parents=True)
            # One check per directory: the gate runs each file in its own process, so a directory with no
            # file would start none, and the probe would assert nothing.
            (native / 'test_here.py').write_text('', encoding='utf-8')
            (root / 'tests/terminal/unit/test_there.py').write_text('', encoding='utf-8')
            shutil.copyfile(Path(__file__).with_name('run.ps1'), native / 'run.ps1')
            (wezterm / 'run.ps1').write_text("$global:calls.Add('wezterm'); exit 7\n", encoding='utf-8')
            script = root / 'probe.ps1'
            # A `python` executable on PATH records each start: the gate runs its files in its own
            # runspaces, so a PowerShell function of the caller's is not what it calls.
            script.write_text("""param([switch]$AllFrontends)
$global:calls=[Collections.Generic.List[string]]::new()
function wsl.exe {
    if ($args -contains 'wslpath') { '/mnt/c/fixture' }
    else { $global:calls.Add('wsl'); }
    $global:LASTEXITCODE=0
}
$bin = Join-Path $PSScriptRoot 'bin'
New-Item -ItemType Directory -Path $bin -Force | Out-Null
$receipts = Join-Path $PSScriptRoot 'python-calls.txt'
$body = if ($IsWindows) { '@echo %* >> "' + $receipts + '"' + "`r`nexit /b 0" } else { "#!/bin/sh`necho `"`$*`" >> '$receipts'`nexit 0" }
$name = if ($IsWindows) { 'python.cmd' } else { 'python' }
Set-Content -LiteralPath (Join-Path $bin $name) -Value $body
if (-not $IsWindows) { & chmod +x (Join-Path $bin $name) }
$env:PATH = "$bin$([IO.Path]::PathSeparator)$env:PATH"
& "$PSScriptRoot/windows/tests/run.ps1" -AllFrontends:$AllFrontends
$result=$LASTEXITCODE
$starts = if (Test-Path $receipts) { @(Get-Content $receipts) } else { @() }
[pscustomobject]@{ starts = $starts; calls = $global:calls.ToArray() } | ConvertTo-Json -Compress
exit $result
""", encoding='utf-8')
            result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script), *switches],
                                    capture_output=True, text=True, timeout=60)
            # The gate prints one line per file before the probe's own JSON, its last line.
            answer = json.loads(result.stdout.strip().splitlines()[-1])
            ran = ['terminal-offline' if 'terminal' in line and 'unit' in line
                   else 'bindings' if 'terminal_bindings_test.py' in line
                   else 'dt-native' if 'dt_platform_test.py' in line
                   else 'windows-wsl' if 'wsl_bridge.py' in line else 'native' for line in answer['starts']]
            return result, sorted(ran), answer['calls']

    def test_all_frontends_runs_all_boundaries_and_preserves_failure(self):
        result, ran, calls = self.run_probe('-AllFrontends')
        self.assertEqual(ran, sorted(['native', 'terminal-offline', 'windows-wsl', *self.DT, *self.BINDINGS]))
        self.assertEqual(calls, ['wezterm', 'wsl'])
        self.assertNotEqual(result.returncode, 0, result.stderr)

    def test_the_default_gate_runs_the_dt_check_only_on_windows(self):
        result, ran, calls = self.run_probe()
        self.assertEqual(ran, sorted(['native', 'terminal-offline', *self.DT, *self.BINDINGS]))
        self.assertEqual(calls, [])
        self.assertEqual(result.returncode, 0, result.stderr)
