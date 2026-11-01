"""Real WSL/Windows WinRT payload bridge, with only delivery replaced."""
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
class ToastTests(unittest.TestCase):
    def test_literal_unicode_text_reaches_native_winrt_without_shell_expansion(self):
        helper = runpy.run_path(str(ROOT/'wsl/toast.py'))
        original = subprocess.run
        records = []
        def boundary(argv, **kwargs):
            if argv[0] != 'powershell.exe':
                return original(argv, **kwargs)
            self.assertEqual(argv[:6], ['powershell.exe', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand'])
            script = base64.b64decode(argv[6]).decode('utf-16le')
            stub = '''; function Set-BootstrapNotificationIdentity { param([switch]$Status); if(-not $Status){throw 'Unexpected registration'} };
function Publish-BootstrapToast { param($Notification)
$xml=[xml]$Notification.Content.GetXml(); $text=$xml.SelectNodes('//text');
@{title=$text[0].InnerText;message=$text[1].InnerText;tag=$Notification.Tag;group=$Notification.Group} | ConvertTo-Json -Compress
}; Send-BootstrapTerminalToast'''
            self.assertIn('; Send-BootstrapTerminalToast', script)
            script = script.replace('; Send-BootstrapTerminalToast', stub)
            result = original(argv[:6]+[base64.b64encode(script.encode('utf-16le')).decode()],
                            capture_output=True, text=True, encoding='utf-8', timeout=15)
            result.check_returncode()
            records.append(json.loads(result.stdout))
            return result
        title = 'Waiting <"ready" & 漢字>'
        message = "Repo 'quoted' ‘curly’ $(literal); <a&b> 😀"
        with patch.object(subprocess, 'run', side_effect=boundary):
            helper['send_toast'](title, message, '0123456789abcdef')
        self.assertEqual(records, [{'title': title, 'message': message, 'tag': '0123456789abcdef', 'group': 'bootstrap-agent'}])

    def test_invalid_data_is_rejected_before_path_conversion_or_windows_launch(self):
        helper = runpy.run_path(str(ROOT/'wsl/toast.py'))
        invalid = [('', 'valid', '0123456789abcdef'), ('valid', '\0', '0123456789abcdef'),
                 ('valid', 'valid', 'bad;tag'), ('valid', 'valid', 'A'*16),
                 ('😀'*129, 'valid', '0123456789abcdef'), ('valid', '😀'*513, '0123456789abcdef')]
        for args in invalid:
            with self.subTest(args=args), patch.object(subprocess, 'run') as launch, patch.object(subprocess, 'check_output') as convert:
                with self.assertRaises(ValueError): helper['send_toast'](*args)
                launch.assert_not_called()
                convert.assert_not_called()

    def test_native_delivery_error_propagates_without_retry(self):
        helper = runpy.run_path(str(ROOT/'wsl/toast.py'))
        with patch.object(subprocess, 'check_output', return_value='C:/fixture/notifications.ps1\n'), \
             patch.object(subprocess, 'run', side_effect=subprocess.CalledProcessError(1, 'powershell.exe')) as launch:
            with self.assertRaises(subprocess.CalledProcessError):
                helper['send_toast']('waiting', 'fixture', '0123456789abcdef')
            self.assertEqual(launch.call_count, 1)


if __name__ == '__main__':
    unittest.main()
