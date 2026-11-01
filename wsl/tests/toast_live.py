"""Explicit real WSL-to-Windows notification history acceptance; no UI automation."""
import base64
import json
import runpy
import subprocess
import unittest
import uuid
from pathlib import Path

import toast_identity

ROOT=Path(__file__).resolve().parents[2]


@unittest.skipUnless(toast_identity.notification_identity(),
                     'requires the notification identity the host bootstrap layer creates')
class ToastLive(unittest.TestCase):
    def test_real_bridge_delivers_literal_unicode_and_removes_only_its_test_tag(self):
        bridge=runpy.run_path(str(ROOT/'wsl/toast.py'))
        helper=subprocess.check_output(['wslpath','-w',str(ROOT/'windows/lib/notifications.ps1')],text=True).strip()
        literal=lambda text: "'"+text.replace("'","''")+"'"
        tag=uuid.uuid4().hex[:16]
        prefix=("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
                "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); . "+literal(helper)
                +"; Initialize-BootstrapToastRuntime; $api=[Windows.UI.Notifications.ToastNotificationManager]; "
                +"$id='Bootstrap.Terminal.Notifications'; $tag="+literal(tag)+"; $group='bootstrap-agent'; ")
        def native(script):
            return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                '-EncodedCommand',base64.b64encode((prefix+script).encode('utf-16le')).decode()],
                capture_output=True,text=True,encoding='utf-8',timeout=15)
        title='Bootstrap WSL bridge test'
        message="Literal 漢字 😀 <a&b> 'quote' $(no execution)"
        try:
            bridge['send_toast'](title,message,tag)
            result=native(r'''
$deadline=[DateTime]::UtcNow.AddSeconds(8)
do {
 $found=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
 if($found.Count){break}
 Start-Sleep -Milliseconds 100
} while([DateTime]::UtcNow -lt $deadline)
if($found.Count -ne 1){throw 'WSL notification missing from Windows history'}
$xml=[xml]$found[0].Content.GetXml(); $text=$xml.SelectNodes('//text')
@{title=$text[0].InnerText;message=$text[1].InnerText} | ConvertTo-Json -Compress
''')
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads(result.stdout),{'title':title,'message':message})
        finally:
            cleanup=native(r'''
$api::History.Remove($tag,$group,$id)
$remaining=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
if($remaining.Count){throw 'Test notification cleanup failed'}
''')
            self.assertEqual(cleanup.returncode,0,cleanup.stderr)


if __name__=='__main__':
    unittest.main()
