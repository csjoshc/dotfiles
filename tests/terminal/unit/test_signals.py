"""Windows control-file publication while the WSL worker reads the prior signal."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


@unittest.skipUnless(os.name == 'nt' and shutil.which('pwsh'), 'native Windows file sharing')
class StatusSignals(unittest.TestCase):
    def test_processing_signal_can_replace_a_file_held_by_a_worker(self):
        with tempfile.TemporaryDirectory(prefix='terminal signal ') as temporary:
            root = Path(temporary)
            script = root / 'probe.ps1'
            script.write_text('''param($Adapter, $Directory)
$ErrorActionPreference = 'Stop'
. $Adapter
$script:run = $Directory
$script:report = @{}
function Wait-Uat { @{state='processing'; titles=@('[processing] UAT')} }
function Add-UatCase {}
$path = Join-Path $Directory 'AGENT_STATUS'
[IO.File]::WriteAllText($path, 'old')
$sharing = [IO.FileShare]::Read -bor [IO.FileShare]::Delete
$reader = [IO.File]::Open($path, [IO.FileMode]::Open, [IO.FileAccess]::Read, $sharing)
Add-Type @'
public static class WorkerRead {
    public static void Release(System.IO.FileStream stream) {
        new System.Threading.Thread(() => {
            System.Threading.Thread.Sleep(300);
            stream.Dispose();
        }).Start();
    }
}
'@
try {
    $old = [IO.StreamReader]::new($reader)
    if ($old.ReadToEnd() -cne 'old') { throw 'Reader observed a partial rewrite' }
    [WorkerRead]::Release($reader)
    Invoke-UatProcessingStatus
    if ([IO.File]::ReadAllText($path).Trim() -cne 'processing') { throw 'New signal not published' }
} finally { $reader.Dispose() }
''', encoding='utf-8')
            result = subprocess.run(['pwsh', '-NoProfile', '-File', str(script),
                                     str(ROOT / 'tests/terminal/platforms/windows/agent_status.ps1'),
                                     str(root)], capture_output=True, text=True, timeout=20)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
