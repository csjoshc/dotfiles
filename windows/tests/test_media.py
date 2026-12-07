"""Exercise native image validation and ShellExecute setup without opening a GUI."""
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# Windows PowerShell 5.1 on Windows, the interpreter herdr/windows_interop.py calls from WSL; the
# same script under pwsh elsewhere, so the validation contract runs on every OS and only 5.1 syntax needs Windows.
POWERSHELL = (str(Path(os.environ.get('WINDIR', 'C:/Windows')) / 'System32/WindowsPowerShell/v1.0/powershell.exe')
              if os.name == 'nt' else 'pwsh')


class MediaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='bootstrap images ')
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.image = self.root / "image ' $; 漢字.PNG"
        self.image.write_bytes(b'\x89PNG\r\n\x1a\n')

    def invoke(self, target):
        script = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
. ($env:MEDIA_ROOT + '/herdr/media.ps1')  # link-ok: Open-BootstrapImage is defined in media.ps1 beside windows_interop.py in herdr/, the opener's home
function Start-BootstrapImageProcess {
    param([Diagnostics.ProcessStartInfo]$StartInfo)
    [ordered]@{ path=$StartInfo.FileName; shell=$StartInfo.UseShellExecute;
        verb=$StartInfo.Verb; arguments=$StartInfo.Arguments } | ConvertTo-Json -Compress
}
Open-BootstrapImage -LiteralPath $env:IMAGE_TARGET
'''
        import base64
        return subprocess.run([str(POWERSHELL), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand',
                               base64.b64encode(script.encode('utf-16le')).decode()],
                              env=dict(os.environ, MEDIA_ROOT=str(ROOT), IMAGE_TARGET=str(target)),
                              capture_output=True, text=True, encoding='utf-8')

    def invoke_url(self, target):
        import base64
        script = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
. ($env:MEDIA_ROOT + '/herdr/media.ps1')  # link-ok: Open-BootstrapUrl is defined in media.ps1 beside windows_interop.py in herdr/, the opener's home
function Start-BootstrapUrlProcess {
    param([Diagnostics.ProcessStartInfo]$StartInfo)
    [ordered]@{ url=$StartInfo.FileName; shell=$StartInfo.UseShellExecute;
        verb=$StartInfo.Verb; arguments=$StartInfo.Arguments } | ConvertTo-Json -Compress
}
Open-BootstrapUrl -Url $env:URL_TARGET
'''
        return subprocess.run([str(POWERSHELL), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                               '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()],
                              env=dict(os.environ, MEDIA_ROOT=str(ROOT), URL_TARGET=target),
                              capture_output=True, text=True, encoding='utf-8')

    def test_web_url_uses_default_browser_with_exact_literal_target(self):
        for target in ("https://example.com/漢字?q=a'b&literal=$();#section", 'http://localhost:3000/a%20b'):
            with self.subTest(target=target):
                result = self.invoke_url(target)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout),
                                 {'url': target, 'shell': True, 'verb': 'open', 'arguments': ''})

    def test_non_web_and_malformed_urls_do_not_reach_shell_execute(self):
        for target in ('javascript:alert(1)', 'file:///C:/test.ps1', 'ms-settings:display',
                       'ftp://example.com', 'https:///missing-host', 'https://example.com/a b',
                       'https://example.com/\nnext', 'relative/path'):
            with self.subTest(target=target):
                result = self.invoke_url(target)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')

    def test_existing_image_uses_literal_path_and_windows_default_open_verb(self):
        result = self.invoke(self.image)
        self.assertEqual(result.returncode, 0, result.stderr)
        opened = json.loads(result.stdout)
        # Get-Item expands DOS short aliases used by Windows CI's temporary directory.
        self.assertTrue(Path(opened.pop('path')).samefile(self.image))
        self.assertEqual(opened, {'shell': True, 'verb': 'open', 'arguments': ''})

    def test_directory_and_non_image_do_not_reach_shell_execute(self):
        script = self.root / 'not-image.ps1'
        script.write_text('throw "must not run"\n')
        for target in (self.root, script, self.root / 'missing.png'):
            with self.subTest(target=target):
                result = self.invoke(target)
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, '')


if __name__ == '__main__':
    unittest.main()
