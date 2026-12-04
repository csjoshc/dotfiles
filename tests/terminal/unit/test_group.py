"""Offline registered-suite dispatch and owned evidence export; never drives a desktop."""
import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
SPEC = importlib.util.spec_from_file_location('terminal_catalog', ROOT / 'catalog.py')
assert SPEC is not None and SPEC.loader is not None
catalog = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(catalog)


class GroupRunnerTests(unittest.TestCase):
    @pytest.mark.slow
    def test_matrix_expands_only_current_registered_suites(self):
        self.assertEqual(catalog.suite_matrix('WezTerm', 'All'), [
            dict(frontend='WezTerm', suite=suite) for suite in ('Native', 'Macros', 'Appearance')])
        self.assertEqual(catalog.suite_matrix('WezTerm', 'Native'),
                         [dict(frontend='WezTerm', suite='Native')])
        for frontend, suite in (('Both', 'Macros'), ('Terminal', 'Native'), ('WezTerm', 'Agents')):
            with self.subTest(frontend=frontend, suite=suite), self.assertRaises(ValueError):
                catalog.suite_matrix(frontend, suite)

    def fake_group(self, root, mode):
        script = root / 'probe.ps1'
        script.write_text("""
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
. '__GROUP__'
$repo='__REPO__'
$mode='__MODE__'
$script:count=0
$script:reviews=0
if($mode -eq 'stale') {
    $script:stale=Join-Path $repo ('.plan/live/terminal-uat-'+[Guid]::NewGuid().ToString('N'))
    $null=New-Item -ItemType Directory -Path $script:stale
}
function Invoke-UatGroupReview {
    param([string[]]$Reports)
    $script:reviews++
    return @{exit_code=$(if($mode -eq 'incomplete'){1}else{0});lines=@('current reviewer subprocess boundary')}
}
function Invoke-UatChild {
    param($Driver, $Distro, $Frontend, $Suite)
    $script:count++
    $nonce=[Guid]::NewGuid().ToString('N')
    $run=Join-Path $repo ".plan/live/terminal-uat-$nonce"
    if($mode -eq 'stale' -and $script:count -eq 1) {
        $run=$script:stale
        $nonce=[IO.Path]::GetFileName($run).Substring(13)
    } else {$null=New-Item -ItemType Directory -Path $run}
    $screenshot='case.png'
    if($mode -eq 'outside' -and $script:count -eq 1) {
        $screenshot='../private.png'
        'must not be exported' | Set-Content (Join-Path (Split-Path $run) 'private.png')
    }
    $cases=@(@{id='case';screenshot=$screenshot})
    if($mode -eq 'incomplete'){$cases=@()}
    @{nonce=$nonce;frontend=$Frontend;suite=$Suite;cases=$cases} |
        ConvertTo-Json -Depth 5 | Set-Content (Join-Path $run 'report.json')
    '{"complete":true}' | Set-Content (Join-Path $run 'review.json')
    if($mode -ne 'missing' -or $script:count -ne 1){'synthetic pixels' | Set-Content (Join-Path $run 'case.png')}
    $lines=@("Evidence: $run", 'child synthetic log')
    if($mode -eq 'duplicate' -and $script:count -eq 1){$lines+= "Evidence: $run"}
    return @{exit_code= $(if($mode -eq 'first-fails' -and $script:count -eq 1){1}else{0});lines=$lines}
}
$result=Invoke-UatGroup -Repo $repo -Driver 'unused.ps1' -Distro 'offline' -Frontend WezTerm -Suite All
if($script:count -ne 3){throw 'independent later suites were not dispatched'}
if($script:reviews -ne 1){throw 'current reviewer was not independently invoked'}
$manifest=Get-Content -Raw (Join-Path $result.directory 'group.json') | ConvertFrom-Json
if($manifest.runs.Count -ne 3 -or $manifest.runs[1].exit_code -ne 0){throw 'lost child bookkeeping'}
$result | ConvertTo-Json -Depth 5
""".replace('__GROUP__', str(ROOT / 'platforms/windows/group.ps1').replace("'", "''"))
            .replace('__REPO__', str(root).replace("'", "''")).replace('__MODE__', mode), encoding='utf-8')
        # pwsh alone takes ~17 s to start on an ARM64 Pi 400; 30 s left the probe no room to finish.
        run = subprocess.run(['pwsh', '-NoProfile', '-NonInteractive', '-File', str(script)],
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(run.returncode, 0, run.stderr)
        return json.loads(run.stdout)

    @unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell for offline orchestration')
    def test_children_continue_after_failure_and_archive_contains_only_owned_evidence(self):
        import zipfile
        with tempfile.TemporaryDirectory() as temp:
            result = self.fake_group(Path(temp), 'first-fails')
            self.assertEqual(result['exit_code'], 1)
            manifest = json.loads((Path(result['directory']) / 'group.json').read_text(encoding='utf-8-sig'))
            self.assertEqual([row['exit_code'] for row in manifest['runs']], [1, 0, 0])
            suites = ('Native', 'Macros', 'Appearance')
            with zipfile.ZipFile(result['archive']) as archive:
                self.assertEqual(set(archive.namelist()), {
                    'group.json', 'review.log', *{f'logs/WezTerm-{suite}.log' for suite in suites},
                    *{f'runs/WezTerm-{suite}/{name}' for suite in suites
                      for name in ('report.json', 'review.json', 'case.png')}})
                self.assertTrue(all(not name.startswith(('/', '..')) for name in archive.namelist()))

    @pytest.mark.slow
    @unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell for offline orchestration')
    def test_missing_outside_duplicate_and_stale_artifacts_fail_closed(self):
        for mode in ('missing', 'outside', 'duplicate', 'stale'):
            with self.subTest(mode=mode), tempfile.TemporaryDirectory() as temp:
                result = self.fake_group(Path(temp), mode)
                self.assertEqual(result['exit_code'], 1)
                self.assertIsNone(result['archive'])
                self.assertFalse(Path(result['directory'] + '.zip.tmp').exists())
                manifest = json.loads((Path(result['directory']) / 'group.json').read_text(encoding='utf-8-sig'))
                self.assertFalse(manifest['complete'])
                self.assertTrue(manifest['archive_error'])

    @pytest.mark.slow
    @unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell for offline orchestration')
    def test_successful_children_produce_zero_exit_and_complete_group(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.fake_group(Path(temp), 'success')
            self.assertEqual(result['exit_code'], 0)
            self.assertTrue(Path(result['archive']).is_file())


    @pytest.mark.slow
    @unittest.skipUnless(shutil.which('pwsh'), 'requires PowerShell for offline orchestration')
    def test_zero_exit_and_forged_saved_review_cannot_override_current_review_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            result = self.fake_group(Path(temp), 'incomplete')
            self.assertEqual(result['exit_code'], 1)
            manifest = json.loads((Path(result['directory']) / 'group.json').read_text(encoding='utf-8-sig'))
            self.assertEqual([row['exit_code'] for row in manifest['runs']], [0, 0, 0])
            self.assertEqual(manifest['review_exit_code'], 1)
            self.assertFalse(manifest['complete'])
            self.assertIn('not full parity', manifest['scope'])
