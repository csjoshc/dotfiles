"""Real WSL paths and Windows validation; replace only the GUI launch boundary."""
import base64
import importlib.util
import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import patch

if TYPE_CHECKING:
    from importlib.abc import Loader
    from importlib.machinery import ModuleSpec

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which('powershell.exe') and shutil.which('wslpath'), 'requires Windows/WSL interop')
class OpenImageTests(unittest.TestCase):
    def setUp(self):
        self.assertTrue((ROOT / 'herdr/open-image.py').is_file(), 'missing image opener')  # link-ok: the open-* helpers live with quick-select in herdr/
        spec = cast("ModuleSpec", importlib.util.spec_from_file_location('open_image', ROOT / 'herdr/open-image.py'))  # link-ok: load the image opener module from its herdr home for the Windows-validation contract
        self.module = importlib.util.module_from_spec(spec)
        cast("Loader", spec.loader).exec_module(self.module)
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap images ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.records = []
        self.real_run = subprocess.run

    def run_at_native_boundary(self, argv, **kwargs):
        if argv[0] != 'powershell.exe':
            return self.real_run(argv, **kwargs)
        self.assertEqual(argv[1:6], ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand'])
        script = base64.b64decode(argv[6]).decode('utf-16le')
        # The helper really runs on Windows and reads the WSL file. Only the
        # final ShellExecute call is replaced, to leave desktop acceptance human.
        stub = '''; function Start-BootstrapImageProcess {
param([Diagnostics.ProcessStartInfo]$StartInfo)
[ordered]@{ path=$StartInfo.FileName; shell=$StartInfo.UseShellExecute;
verb=$StartInfo.Verb; arguments=$StartInfo.Arguments } | ConvertTo-Json -Compress
}; Open-BootstrapImage'''
        script = script.replace('; Open-BootstrapImage', stub)
        argv = argv[:6] + [base64.b64encode(script.encode('utf-16le')).decode()]
        result = self.real_run(argv, capture_output=True, text=True, encoding='utf-8')
        if result.returncode:
            raise subprocess.CalledProcessError(result.returncode, argv, stderr=result.stderr)
        self.records.append(json.loads(result.stdout))
        return result

    def test_ext4_image_crosses_to_windows_with_literal_unicode_and_shell_characters(self):
        target = self.root / "image ' ‘quoted’ $; 漢字.png"
        target.write_bytes(base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII='))
        with patch.object(self.module.subprocess, 'run', side_effect=self.run_at_native_boundary):
            self.module.open_image(target.name, str(self.root))
        windows = subprocess.check_output(['wslpath', '-w', str(target)], text=True).strip()
        self.assertEqual(self.records, [{'path': windows, 'shell': True, 'verb': 'open', 'arguments': ''}])

    def test_windows_drive_image_is_resolved_and_line_targets_are_rejected(self):
        windows_temp = subprocess.check_output(
            ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', '$env:TEMP'], text=True).strip()
        temp_dir = subprocess.check_output(['wslpath', '-u', windows_temp], text=True).strip()
        with tempfile.TemporaryDirectory(prefix='image bridge ', dir=temp_dir) as directory:
            target = Path(directory) / 'image.bmp'
            target.write_bytes(b'BM')
            windows = subprocess.check_output(['wslpath', '-w', str(target)], text=True).strip()
            with patch.object(self.module.subprocess, 'run', side_effect=self.run_at_native_boundary):
                self.module.open_image(windows, str(self.root))
            self.assertEqual(self.records[0]['path'], windows)
            for value in (str(target) + ':12', str(self.root), 'missing.png', 'bad\n.png'):
                with self.subTest(value=value), patch.object(self.module.subprocess, 'run', side_effect=self.run_at_native_boundary):
                    with self.assertRaises((ValueError, OSError)):
                        self.module.open_image(value, str(self.root))
            self.assertEqual(len(self.records), 1)


if __name__ == '__main__':
    unittest.main()
