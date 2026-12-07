"""Exercise the real Windows URL bridge while replacing only browser launch."""
import base64
import json
import runpy
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(shutil.which('powershell.exe') and shutil.which('wslpath'), 'requires real WSL interop')
class OpenUrl(unittest.TestCase):
    def test_exact_unicode_url_reaches_native_shell_execute_boundary(self):
        helper = runpy.run_path(str(ROOT / 'herdr/open-url.py'))  # link-ok: the open-* helpers live with quick-select in herdr/
        original = subprocess.run
        records = []
        def native_boundary(argv, **kwargs):
            if argv[0] != 'powershell.exe':
                return original(argv, **kwargs)
            self.assertEqual(argv[1:6], ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand'])
            script = base64.b64decode(argv[6]).decode('utf-16le')
            stub = '''; function Start-BootstrapUrlProcess {
param([Diagnostics.ProcessStartInfo]$StartInfo)
[ordered]@{url=$StartInfo.FileName;shell=$StartInfo.UseShellExecute;
verb=$StartInfo.Verb;arguments=$StartInfo.Arguments} | ConvertTo-Json -Compress
}; Open-BootstrapUrl'''
            script = script.replace('; Open-BootstrapUrl', stub)
            result = original(argv[:6] + [base64.b64encode(script.encode('utf-16le')).decode()],
                              capture_output=True, text=True, encoding='utf-8')
            result.check_returncode()
            records.append(json.loads(result.stdout))
            return result
        target = "https://example.com/漢字?q=a'b‘quoted’&literal=$();#section"
        with patch.object(subprocess, 'run', side_effect=native_boundary):
            helper['open_url'](target)
        self.assertEqual(records, [{'url': target, 'shell': True, 'verb': 'open', 'arguments': ''}])

    def test_invalid_urls_fail_before_invoking_windows(self):
        helper = runpy.run_path(str(ROOT / 'herdr/open-url.py'))  # link-ok: invalid URLs must fail before any Windows launch, open-url's contract from its herdr home
        for target in ('file:///tmp/a', 'javascript:alert(1)', 'https:///missing',
                       'https://example.com/a b', 'https://example.com/\nnext', ''):
            with self.subTest(target=target), patch.object(subprocess, 'run') as launch:
                with self.assertRaises(ValueError):
                    helper['open_url'](target)
                launch.assert_not_called()


if __name__ == '__main__':
    unittest.main()
