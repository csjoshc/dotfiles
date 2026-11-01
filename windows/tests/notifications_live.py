"""Explicit live WinRT delivery/history acceptance; removes only its own test toast."""
import base64
import json
import os
import subprocess
import unittest

from test_notifications import LEGACY, ROOT


class NotificationsLive(unittest.TestCase):
    def test_expired_toast_leaves_desktop_history_without_removing_a_neighbor(self):
        # Shorten only the final platform-bound lifetime. The default payload
        # test separately verifies production delivery requests ten minutes.
        script=r'''
$ErrorActionPreference='Stop'
$ProgressPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
. (Join-Path $env:NOTIFY_REPO 'windows/lib/notifications.ps1')
Initialize-BootstrapToastRuntime
$api=[Windows.UI.Notifications.ToastNotificationManager]
$id='Bootstrap.Terminal.Notifications'
$short=[Guid]::NewGuid().ToString('N').Substring(0,16)
$neighbor=[Guid]::NewGuid().ToString('N').Substring(0,16)
$group='bootstrap-agent'
$script:originalPublish=${function:Publish-BootstrapToast}
function Publish-BootstrapToast {
 param($Notification)
 $seconds=($Notification.ExpirationTime-[DateTimeOffset]::Now).TotalSeconds
 if($seconds -lt 590 -or $seconds -gt 600){throw 'Production lifetime is not ten minutes'}
 if($Notification.Tag -ceq $short){$Notification.ExpirationTime=[DateTimeOffset]::Now.AddSeconds(2)}
 & $script:originalPublish -Notification $Notification
}
try {
 Send-BootstrapTerminalToast -Title 'Bootstrap retention test' -Message 'Short lifetime control' -Tag $short
 Send-BootstrapTerminalToast -Title 'Bootstrap retention neighbor' -Message 'Must survive the other expiry' -Tag $neighbor
 $history=@($api::History.GetHistory($id))
 foreach($tag in @($short,$neighbor)) {
  if(@($history | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group }).Count -ne 1){throw 'Initial notification missing'}
 }
 $deadline=[DateTime]::UtcNow.AddSeconds(8)
 do {
  $remaining=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $short -and $_.Group -ceq $group })
  if(-not $remaining.Count){break}
  Start-Sleep -Milliseconds 100
 } while([DateTime]::UtcNow -lt $deadline)
 if($remaining.Count){throw 'Expired notification remained in desktop history'}
 $retained=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $neighbor -and $_.Group -ceq $group })
 if($retained.Count -ne 1){throw 'Expiry removed the unrelated test neighbor'}
} finally {
 foreach($tag in @($short,$neighbor)){$api::History.Remove($tag,$group,$id)}
}
$remaining=@($api::History.GetHistory($id) | Where-Object { $_.Group -ceq $group -and $_.Tag -cin @($short,$neighbor) })
if($remaining.Count){throw 'Targeted test cleanup failed'}
@{expired=$true;neighborRetained=$true;removed=$true} | ConvertTo-Json -Compress
'''
        result=subprocess.run([str(LEGACY),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
            '-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode()],
            env=dict(os.environ,NOTIFY_REPO=str(ROOT)),capture_output=True,text=True,encoding='utf-8',timeout=20)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout),{'expired':True,'neighborRetained':True,'removed':True})

    def test_real_notification_appears_in_own_history_with_exact_text_and_is_removed(self):
        script=r'''
$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
. (Join-Path $env:NOTIFY_REPO 'windows/lib/notifications.ps1')
Set-BootstrapNotificationIdentity -Status
Initialize-BootstrapToastRuntime
$api=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$id='Bootstrap.Terminal.Notifications'
$tag=[Guid]::NewGuid().ToString('N').Substring(0,16)
$group='bootstrap-agent'
$title='Bootstrap notification test'
$message='Offline acceptance: 漢字 <a&b> $(); literal'
try {
 Send-BootstrapTerminalToast -Title $title -Message $message -Tag $tag
 $deadline=[DateTime]::UtcNow.AddSeconds(10)
 $found=$null
 do {
   $found=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
   if($found.Count){break}
   Start-Sleep -Milliseconds 100
 } while([DateTime]::UtcNow -lt $deadline)
 if($found.Count -ne 1){throw 'Test notification not found in Windows history'}
 $xml=[xml]$found[0].Content.GetXml()
 $text=$xml.SelectNodes('//text')
 if($text[0].InnerText -cne $title -or $text[1].InnerText -cne $message){throw 'Notification history text differs'}
} finally {
 $api::History.Remove($tag,$group,$id)
}
$remaining=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
if($remaining.Count){throw 'Test notification was not removed'}
@{delivered=$true;literal=$true;removed=$true} | ConvertTo-Json -Compress
'''
        result=subprocess.run([str(LEGACY),'-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
            '-EncodedCommand',base64.b64encode(script.encode('utf-16le')).decode()],
            env=dict(os.environ,NOTIFY_REPO=str(ROOT)),capture_output=True,text=True,encoding='utf-8',timeout=30)
        self.assertEqual(result.returncode,0,result.stderr)
        self.assertEqual(json.loads(result.stdout.splitlines()[-1]),{'delivered':True,'literal':True,'removed':True})


if __name__ == '__main__':
    unittest.main()
