"""Explicit notify -> real tmux focus gate -> Windows history acceptance."""
import base64
import json
import re
import subprocess
import unittest
import uuid

import test_toast_policy as support
import toast_identity


@unittest.skipUnless(toast_identity.notification_identity(),
                     'requires the notification identity the host bootstrap layer creates')
class AgentToastLive(unittest.TestCase):
    setUp = support.ToastPolicyTests.setUp
    tmux = support.ToastPolicyTests.tmux
    close_clients = support.ToastPolicyTests.close_clients
    until = support.ToastPolicyTests.until
    attach = support.ToastPolicyTests.attach
    focus = support.ToastPolicyTests.focus
    # Set by the borrowed ToastPolicyTests.setUp.
    env: dict[str, str]
    pane: str

    def test_real_hook_delivers_one_fresh_unfocused_event_and_removes_own_tag(self):
        self.focus(self.attach(), False)
        task = 'Offline focus gate 漢字 <literal> ' + uuid.uuid4().hex
        env = dict(self.env, TMUX_PANE=self.pane, WT_SESSION='private-acceptance-window',
                   BOOTSTRAP_AGENT_NAME='OMP', BOOTSTRAP_AGENT_TASK=task)
        helper = subprocess.check_output(['wslpath', '-w',
            str(support.ROOT / 'windows/lib/notifications.ps1')], text=True).strip()
        prefix = ("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
                  "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); . '"
                  + helper.replace("'", "''") + "'; Initialize-BootstrapToastRuntime; "
                  "$api=[Windows.UI.Notifications.ToastNotificationManager]; "
                  "$id='Bootstrap.Terminal.Notifications'; $group='bootstrap-agent'; ")
        def native(tag, script):
            self.assertRegex(tag, r'^[a-f0-9]{16}$')
            encoded = base64.b64encode((prefix + "$tag='" + tag + "'; " + script).encode('utf-16le')).decode()
            return subprocess.run(['powershell.exe', '-NoProfile', '-NonInteractive',
                '-ExecutionPolicy', 'Bypass', '-EncodedCommand', encoded],
                capture_output=True, text=True, encoding='utf-8', timeout=15)
        try:
            result = subprocess.run(['bash', str(support.ROOT / 'wsl/notify.sh'), 'waiting'],
                                    env=env, capture_output=True, text=True, timeout=3)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.until(lambda: self.tmux('show-options', '-pv', '-t', self.pane,
                '@bootstrap_toast_delivery', check=False).stdout.startswith('sent:waiting:'))
            tag = self.tmux('show-options', '-pv', '-t', self.pane, '@bootstrap_toast_tag').stdout.strip()
            result = native(tag, r'''
$deadline=[DateTime]::UtcNow.AddSeconds(8)
do {
 $found=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
 if($found.Count){break}
 Start-Sleep -Milliseconds 100
} while([DateTime]::UtcNow -lt $deadline)
if($found.Count -ne 1){throw 'Gated hook notification missing from Windows history'}
$xml=[xml]$found[0].Content.GetXml(); $text=$xml.SelectNodes('//text')
@{title=$text[0].InnerText;message=$text[1].InnerText} | ConvertTo-Json -Compress
''')
            self.assertEqual(result.returncode, 0, result.stderr)
            payload = json.loads(result.stdout)
            self.assertEqual(payload['title'], 'Agent is waiting')
            self.assertTrue(payload['message'].startswith('OMP · '), payload)
            self.assertTrue(payload['message'].endswith(' · ' + task), payload)
        finally:
            tag = self.tmux('show-options', '-pv', '-t', self.pane,
                            '@bootstrap_toast_tag', check=False).stdout.strip()
            if re.fullmatch(r'[a-f0-9]{16}', tag):
                result = native(tag, r'''
$api::History.Remove($tag,$group,$id)
$remaining=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
if($remaining.Count){throw 'Gated hook test cleanup failed'}
''')
                self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
