"""Native COM shortcut identity acceptance; no notifications or GUI input."""
import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LEGACY = Path(os.environ.get('WINDIR', 'C:/Windows'))/'System32/WindowsPowerShell/v1.0/powershell.exe'


@unittest.skipUnless(os.name == 'nt', 'needs Windows PowerShell 5.1, $env:WINDIR and COM shortcuts: native Windows only')
class NotificationTests(unittest.TestCase):
    def test_first_delivery_initializes_missing_channel_but_preserves_disabled_settings(self):
        script = r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
. (Join-Path $env:NOTIFY_REPO 'windows/lib/notifications.ps1')
$script:mode='uninitialized'
$script:shown=0
function Get-BootstrapToastNotifier {
 $notifier=New-Object PSObject
 $notifier | Add-Member ScriptMethod get_Setting {
   if($script:mode -eq 'uninitialized'){throw [Runtime.InteropServices.COMException]::new('Element not found',-2147023728)}
   if($script:mode -eq 'unexpected'){throw [InvalidOperationException]::new('unexpected failure')}
   return $script:mode
 }
 $notifier | Add-Member ScriptMethod Show { param($notification); $script:shown++ }
 return $notifier
}
Publish-BootstrapToast -Notification ([pscustomobject]@{test=$true})
if($script:shown -ne 1){throw 'First notification did not initialize channel'}
foreach($mode in @('DisabledForUser','DisabledByGroupPolicy','unexpected')) {
 $script:mode=$mode
 $failed=$false
 try { Publish-BootstrapToast -Notification ([pscustomobject]@{test=$true}) } catch { $failed=$true }
 if(-not $failed -or $script:shown -ne 1){throw 'Disabled/failed notifier reached Show'}
}
$script:mode='Enabled'
Publish-BootstrapToast -Notification ([pscustomobject]@{test=$true})
@{shown=$script:shown} | ConvertTo-Json -Compress
'''
        result = subprocess.run([str(LEGACY), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
            '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()],
            env=dict(os.environ, NOTIFY_REPO=str(ROOT)), capture_output=True, text=True, encoding='utf-8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), {'shown': 2})

    def test_toast_payload_preserves_literal_text_and_bounds_its_lifetime(self):
        script = r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
. (Join-Path $env:NOTIFY_REPO 'windows/lib/notifications.ps1')
Set-BootstrapNotificationIdentity
$script:captured=$null
function Publish-BootstrapToast {
 param($Notification)
 $xml=[xml]$Notification.Content.GetXml()
 $text=$xml.SelectNodes('//text')
 $script:captured=@{title=$text[0].InnerText;message=$text[1].InnerText;
   tag=$Notification.Tag;group=$Notification.Group;
   seconds=($Notification.ExpirationTime-[DateTimeOffset]::Now).TotalSeconds;
   silent=$xml.toast.audio.silent}
}
Send-BootstrapTerminalToast -Title $env:NOTIFY_TITLE -Message $env:NOTIFY_MESSAGE -Tag '0123456789abcdef'
$valid=$script:captured
foreach($tag in @('bad;tag','too-long-0123456789abcdef')) {
 $script:captured=$null
 $failed=$false
 try { Send-BootstrapTerminalToast -Title 'valid' -Message 'valid' -Tag $tag } catch { $failed=$true }
 if(-not $failed -or $null -ne $script:captured){throw 'Invalid tag reached delivery'}
}
$script:captured=$null
$failed=$false
try { Send-BootstrapTerminalToast -Title 'valid' -Message ([string][char]0) -Tag '0123456789abcdef' } catch { $failed=$true }
if(-not $failed -or $null -ne $script:captured){throw 'Invalid XML reached delivery'}
$valid | ConvertTo-Json -Compress
'''
        with tempfile.TemporaryDirectory(prefix='bootstrap toast payload ') as scratch:
            title = 'Waiting <ready & "quoted">'
            message = "Repo 漢字 <a&b> $(literal); 'quoted'"
            result = subprocess.run([str(LEGACY), '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()],
                env=dict(os.environ, NOTIFY_REPO=str(ROOT), APPDATA=str(Path(scratch)/'roaming'),
                         NOTIFY_TITLE=title, NOTIFY_MESSAGE=message), capture_output=True, text=True, encoding='utf-8', timeout=30)
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual({key: payload[key] for key in ('title', 'message', 'tag', 'group', 'silent')},
                {'title': title, 'message': message, 'tag': '0123456789abcdef', 'group': 'bootstrap-agent', 'silent': 'true'})
            self.assertGreater(payload['seconds'], 590)
            self.assertLessEqual(payload['seconds'], 600)

    def test_notification_identity_is_real_idempotent_and_preserves_foreign_shortcuts(self):
        script = r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
. (Join-Path $env:NOTIFY_REPO 'windows/lib/notifications.ps1')
$path=Join-Path $env:APPDATA 'Microsoft/Windows/Start Menu/Programs/Bootstrap Terminal Notifications.lnk'
$failed=$false
try { Set-BootstrapNotificationIdentity -Status } catch { $failed=$true }
if(-not $failed){throw 'Missing identity must fail Status'}
Set-BootstrapNotificationIdentity -DryRun
if(Test-Path -LiteralPath $env:APPDATA){throw 'Dry run created APPDATA'}
Set-BootstrapNotificationIdentity
$shell=New-Object -ComObject WScript.Shell
$link=$shell.CreateShortcut($path)
$folder=(New-Object -ComObject Shell.Application).Namespace((Split-Path -Parent $path))
$id=$folder.ParseName((Split-Path -Leaf $path)).ExtendedProperty('System.AppUserModel.ID')
if($id -cne 'Bootstrap.Terminal.Notifications'){throw "Wrong Shell property: $id"}
$expected=Join-Path $env:WINDIR 'System32/WindowsPowerShell/v1.0/powershell.exe'
if($link.TargetPath -ine $expected){throw 'Unexpected shortcut target'}
if($link.Arguments -cne '-NoProfile -NonInteractive -WindowStyle Hidden -Command exit'){throw 'Unexpected activation arguments'}
$hash=[Convert]::ToBase64String([IO.File]::ReadAllBytes($path))
$stamp=(Get-Item -LiteralPath $path).LastWriteTimeUtc.Ticks
Set-BootstrapNotificationIdentity
Set-BootstrapNotificationIdentity -Status
if([Convert]::ToBase64String([IO.File]::ReadAllBytes($path)) -cne $hash -or (Get-Item -LiteralPath $path).LastWriteTimeUtc.Ticks -ne $stamp){throw 'Rerun rewrote shortcut'}
$neighbor=Join-Path (Split-Path -Parent $path) 'Personal.lnk'
[IO.File]::WriteAllText($neighbor,'preserve personal neighbor')
[Bootstrap.ToastShortcut]::Create($path,$expected,'-NoProfile','Personal.OtherApplication')
$foreign=[Convert]::ToBase64String([IO.File]::ReadAllBytes($path))
$failed=$false
try { Set-BootstrapNotificationIdentity } catch { $failed=$true }
if(-not $failed){throw 'Conflicting shortcut was accepted'}
if([Convert]::ToBase64String([IO.File]::ReadAllBytes($path)) -cne $foreign){throw 'Conflicting shortcut was overwritten'}
if([IO.File]::ReadAllText($neighbor) -cne 'preserve personal neighbor'){throw 'Neighbor changed'}
[ordered]@{id=$id;preserved=$true;idempotent=$true} | ConvertTo-Json -Compress
'''
        for runtime in ('pwsh', str(LEGACY)):
            with self.subTest(runtime=runtime), tempfile.TemporaryDirectory(prefix='bootstrap notification identity ') as scratch:
                env = dict(os.environ, NOTIFY_REPO=str(ROOT), APPDATA=str(Path(scratch)/'roaming'))
                result = subprocess.run([runtime, '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass',
                    '-EncodedCommand', base64.b64encode(script.encode('utf-16le')).decode()], env=env,
                    capture_output=True, text=True, encoding='utf-8', timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout.splitlines()[-1]), {
                    'id': 'Bootstrap.Terminal.Notifications', 'preserved': True, 'idempotent': True})


if __name__ == '__main__':
    unittest.main()
