"""Explicit installed OMP -> native owner gate -> real Windows history test."""
import base64
import json
import os
import re
import sqlite3
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import omp_focus_live as support
import toast_identity

ROOT = support.ROOT


@unittest.skipUnless(toast_identity.notification_identity(),
                     'requires the notification identity the host bootstrap layer creates')
class OmpToast(unittest.TestCase):
    launch = support.OmpFocus.launch
    close = support.OmpFocus.close
    drain_until_exit = support.OmpFocus.drain_until_exit
    pump = support.OmpFocus.pump
    until = support.OmpFocus.until
    mark = support.OmpFocus.mark
    # Set by the borrowed OmpImages.launch.
    root: Path
    master: int
    proc: subprocess.Popen[bytes]
    output: bytes

    def test_installed_omp_unfocused_waiting_reaches_history_and_cleans_only_its_own_tag(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap omp toast receipt ') as scratch:
            records=Path(scratch)/'receipts.jsonl'
            shim=Path(scratch)/'notify'
            shim.write_text('''#!/usr/bin/python3
import json,os,sys
with open(os.environ['TOAST_RECEIPTS'],'a') as stream:
 stream.write(json.dumps([sys.argv[1],os.environ.get('BOOTSTRAP_AGENT_OBSERVATION'),os.environ.get('BOOTSTRAP_TERMINAL_FOCUS')])+'\\n')
os.execv('/bin/bash',['bash',os.environ['REAL_NOTIFY'],sys.argv[1]])
''')
            shim.chmod(0o755)
            self.launch(extra_imports='import adapter from '+json.dumps((ROOT/'wsl/omp/bootstrap-notify.js').as_uri())+';',
                extra_env={'BOOTSTRAP_NOTIFY_BIN':str(shim),'TOAST_RECEIPTS':str(records),
                           'REAL_NOTIFY':str(ROOT/'wsl/notify.sh'),'BOOTSTRAP_TERMINAL_TARGET':''},
                extra_registration='''
 const handlers=new Map();
 adapter(new Proxy(pi,{get(target,key){
   if(key==='on')return(name,handler)=>{handlers.set(name,handler);target.on(name,handler)};
   return target[key];
 }}));
 pi.registerCommand('bootstrap-state',{description:'Offline native toast control',handler:async(args,ctx)=>{
   await pi.setSessionName('OMP | Native 漢字 <literal> receipt');
   await handlers.get('agent_start')({},ctx);
   await handlers.get('tool_approval_requested')({toolCallId:'offline'},ctx);
   report('marked:'+args);
 }});
''')
            self.until(lambda:b'\x1b[?1004h' in self.output)
            os.write(self.master,b'\x1b[O')
            # A focus report can be followed by no render output, so keep
            # pumping for the full interval before typing the command.
            end=time.monotonic()+.15
            while time.monotonic()<end: self.pump(.02)
            helper=subprocess.check_output(['wslpath','-w',str(ROOT/'windows/lib/notifications.ps1')],text=True).strip()
            prefix=("$ErrorActionPreference='Stop'; $ProgressPreference='SilentlyContinue'; "
                    "[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false); . '"+helper.replace("'","''")
                    +"'; Initialize-BootstrapToastRuntime; $api=[Windows.UI.Notifications.ToastNotificationManager]; "
                    "$id='Bootstrap.Terminal.Notifications'; $group='bootstrap-agent'; ")
            def native(tag,script):
                self.assertRegex(tag,r'^[a-f0-9]{16}$')
                encoded=base64.b64encode((prefix+"$tag='"+tag+"'; "+script).encode('utf-16le')).decode()
                return subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass',
                    '-EncodedCommand',encoded],capture_output=True,text=True,encoding='utf-8',timeout=15)
            tag=''
            try:
                self.mark('waiting')
                rows=[json.loads(line) for line in records.read_text().splitlines()]
                waiting=[row for row in rows if row[0]=='waiting']
                self.assertEqual(len(waiting),1,rows)
                self.assertEqual(waiting[0][2],'unfocused')
                tag=waiting[0][1].split(':')[-1]
                reply=native(tag,r'''
$deadline=[DateTime]::UtcNow.AddSeconds(8)
do {
 $found=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
 if($found.Count){break}
 Start-Sleep -Milliseconds 100
} while([DateTime]::UtcNow -lt $deadline)
if($found.Count -ne 1){throw 'Installed OMP notification missing from Windows history'}
$xml=[xml]$found[0].Content.GetXml(); $text=$xml.SelectNodes('//text')
@{title=$text[0].InnerText;message=$text[1].InnerText} | ConvertTo-Json -Compress
''')
                self.assertEqual(reply.returncode,0,reply.stderr)
                payload=json.loads(reply.stdout)
                self.assertEqual(payload['title'],'Agent is waiting')
                self.assertEqual(payload['message'],'OMP · '+self.root.name+' · Native 漢字 <literal> receipt')
                database=self.root/'home/.cache/bootstrap-terminal-notify/state.sqlite3'
                def state():
                    with sqlite3.connect(database) as connection:
                        connection.row_factory=sqlite3.Row
                        return [dict(row) for row in connection.execute('SELECT * FROM owners')]
                self.until(lambda:state() and state()[0]['last_result']=='sent:'+waiting[0][1])
                rows=state()
                self.assertEqual(len(rows),1)
                self.assertEqual(int(rows[0]['owner'].split(':')[1]),self.proc.pid,
                                 'queued delivery must belong to the actual TUI, not a surviving parent shell')
                self.assertEqual(database.stat().st_mode & 0o777,0o600)
                self.output=b''
                os.write(self.master,b'\x1b[I')
                self.until(lambda:state()[0]['focus']=='focused' and ':clear:' in state()[0]['current'])
                self.assertIn(b'\x1b]9;4;0;0\x07',self.output)
            finally:
                # Recover the attempted tag even if an assertion above failed.
                if records.exists():
                    for line in records.read_text().splitlines():
                        row=json.loads(line)
                        if row[0]=='waiting' and row[2]=='unfocused': tag=row[1].split(':')[-1]
                if re.fullmatch(r'[a-f0-9]{16}',tag):
                    reply=native(tag,r'''
$api::History.Remove($tag,$group,$id)
$remaining=@($api::History.GetHistory($id) | Where-Object { $_.Tag -ceq $tag -and $_.Group -ceq $group })
if($remaining.Count){throw 'Installed OMP test cleanup failed'}
''')
                    self.assertEqual(reply.returncode,0,reply.stderr)


if __name__=='__main__': unittest.main()
