"""The opt-in combined gate runs each existing test surface once, without desktop input."""
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


@unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell')
class CombinedRunnerTests(unittest.TestCase):
    def test_all_frontends_runs_all_boundaries_and_preserves_failure(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            native = root / 'windows/tests'
            wezterm = root / 'wezterm/tests'
            native.mkdir(parents=True)
            wezterm.mkdir(parents=True)
            (root / 'tests/terminal/unit').mkdir(parents=True)
            (root / 'wave/tests').mkdir(parents=True)
            shutil.copyfile(Path(__file__).with_name('run.ps1'), native / 'run.ps1')
            (wezterm / 'run.ps1').write_text("$global:calls.Add('wezterm'); exit 7\n", encoding='utf-8')
            (root / 'wave/tests/run.ps1').write_text("$global:calls.Add('wave'); exit 0\n", encoding='utf-8')
            script = root / 'probe.ps1'
            script.write_text("""$global:calls=[Collections.Generic.List[string]]::new()
function python {
    $global:calls.Add($(if ($args[0] -like '*wsl_bridge.py') { 'windows-wsl' }
        elseif (($args -join ' ') -like '*terminal*unit*') { 'terminal-offline' } else { 'native' }))
    $global:LASTEXITCODE=0
}
function wsl.exe {
    if ($args -contains 'wslpath') { '/mnt/c/fixture' }
    else { $global:calls.Add('wsl'); }
    $global:LASTEXITCODE=0
}
& "$PSScriptRoot/windows/tests/run.ps1" -AllFrontends
$result=$LASTEXITCODE
$global:calls | ConvertTo-Json -Compress
exit $result
""", encoding='utf-8')
            result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script)],
                                    capture_output=True, text=True, timeout=30)
            self.assertEqual(json.loads(result.stdout.strip()),
                             ['native', 'terminal-offline', 'wave', 'wezterm', 'windows-wsl', 'wsl'])
            self.assertNotEqual(result.returncode, 0, result.stderr)
