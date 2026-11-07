"""Installed OMP native focus protocol, with offline lifecycle controls."""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import subprocess

import omp_images_live as support

ROOT = Path(__file__).resolve().parents[2]


class OmpFocus(unittest.TestCase):
    launch = support.OmpImages.launch
    close = support.OmpImages.close
    drain_until_exit = support.OmpImages.drain_until_exit
    pump = support.OmpImages.pump
    until = support.OmpImages.until
    # Set by the borrowed OmpImages.launch.
    root: Path
    report: Path
    master: int
    proc: 'subprocess.Popen[bytes]'
    output: bytes

    def test_native_focus_snapshot_is_forwarded_to_hooks_and_inherited_focus_is_ignored(self):
        with tempfile.TemporaryDirectory(prefix='bootstrap omp focus receipt ') as scratch:
            records = Path(scratch) / 'events.jsonl'
            shim = Path(scratch) / 'notify'
            shim.write_text('''#!/usr/bin/python3
import json,os,sys
from pathlib import Path
with Path(os.environ['FOCUS_RECEIPTS']).open('a') as stream:
 stream.write(json.dumps([sys.argv[1],os.environ.get('BOOTSTRAP_TERMINAL_FOCUS')])+'\\n')
os.environ.pop('BOOTSTRAP_AGENT_OBSERVATION',None)  # This test checks focus transport, without live toasts.
os.execv('/bin/bash',['bash',os.environ['REAL_NOTIFY'],sys.argv[1]])
''')
            shim.chmod(0o755)
            self.launch(extra_imports='import adapter from ' + json.dumps((ROOT / 'wsl/omp/bootstrap-notify.js').as_uri()) + ';',
                extra_env={'BOOTSTRAP_NOTIFY_BIN':str(shim), 'FOCUS_RECEIPTS':str(records),
                           'REAL_NOTIFY':str(ROOT / 'wsl/notify.sh'), 'BOOTSTRAP_TERMINAL_FOCUS':'unfocused'},
                extra_registration='''
 const handlers = new Map();
 adapter(new Proxy(pi, {get(target,key) {
   if(key === 'on') return (name,handler) => {handlers.set(name,handler); target.on(name,handler)};
   return target[key];
 }}));
 pi.registerCommand('bootstrap-state', {description:'Offline focus state control',handler:async(args,ctx)=>{
   await handlers.get('agent_start')({},ctx);
   if(args==='waiting') await handlers.get('tool_approval_requested')({toolCallId:'offline'},ctx);
   if(args==='done') await handlers.get('agent_end')({messages:[{role:'assistant',stopReason:'stop'}]},ctx);
   report('marked:'+args);
 }});
''')
            def events():
                result=[]
                if records.exists():
                    for line in records.read_text().splitlines():
                        try: result.append(json.loads(line))
                        except json.JSONDecodeError: pass
                return result
            self.until(lambda: events() and b'\x1b[?1004h' in self.output)
            self.assertEqual(events()[0], ['idle','unknown'], 'inherited unfocused state must not be trusted')
            self.mark('waiting')
            self.assertEqual(events()[-1], ['waiting','unknown'])
            os.write(self.master, b'\x1b[O')
            self.pump(.15)
            before = len(events())
            self.mark('waiting')
            self.until(lambda: len(events()) >= before + 2)
            self.assertEqual(events()[-1], ['waiting','unfocused'])
            os.write(self.master, b'\x1b[I')
            self.until(lambda: events()[-1] == ['clear','focused'])
            self.mark('done')
            self.assertEqual(events()[-1], ['done','focused'])
            os.write(self.master, b'\x04')
            deadline = time.monotonic() + 5
            while self.proc.poll() is None and time.monotonic() < deadline:
                try: self.pump(.05)
                except OSError: break  # Linux reports EIO when the PTY closes.
            self.proc.wait(timeout=3)
            self.assertEqual(events()[-1], ['clear','unknown'], 'shutdown must forget the native focus snapshot')

    def mark(self, state):
        self.output = b''
        os.write(self.master, ('/bootstrap-state ' + state).encode())
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'marked:' + state)

    def test_focus_acknowledges_native_alerts_preserves_processing_and_cleans_up(self):
        self.launch(extra_imports='import adapter from ' + json.dumps((ROOT / 'wsl/omp/bootstrap-notify.js').as_uri()) + ';',
                    extra_env={'BOOTSTRAP_NOTIFY_BIN': str(ROOT / 'wsl/notify.sh')}, extra_registration='''
 const handlers = new Map();
 adapter(new Proxy(pi, {get(target,key) {
   if(key === 'on') return (name,handler) => {handlers.set(name,handler); target.on(name,handler)};
   return target[key];
 }}));
 pi.registerCommand('bootstrap-state', {description:'Offline lifecycle control',handler:async(args,ctx)=>{
   await pi.setSessionName('OMP | Repair terminal focus');
   await handlers.get('agent_start')({},ctx);
   if(args==='waiting') await handlers.get('tool_approval_requested')({toolCallId:'offline'},ctx);
   if(args==='done'||args==='error') await handlers.get('agent_end')({messages:[{role:'assistant',stopReason:args==='error'?'error':'stop'}]},ctx);
   report('marked:'+args);
 }});
 pi.on('session_start',(_event,ctx)=>ctx.ui.onTerminalInput(data=>{
   if(data==='\\x18') {report({text:ctx.ui.getEditorText()});ctx.ui.setEditorText('');return {consume:true};}
 }));
''')
        self.until(lambda: '\x1b]0;[idle] OMP · '.encode() in self.output)
        self.until(lambda: b'\x1b[?1004h' in self.output)
        self.assertIn(b'\x1b[?1004h', self.output, 'adapter must request focus reports from the terminal')
        for state in ('waiting', 'done', 'error'):
            self.mark(state)
            self.assertIn(('\x1b]0;[' + state + ']').encode(), self.output)
            self.assertIn(('\x1b]0;[' + state + '] OMP · ').encode(), self.output)
            self.assertIn(' · Repair terminal focus\x1b\\'.encode(), self.output)
            self.output = b''
            os.write(self.master, b'\x1b[O')
            self.pump(.15)
            self.assertNotIn(b'\x1b]9;4;0;0\x07', self.output, 'losing focus cannot acknowledge an alert')
            os.write(self.master, b'draft\x1b[I')
            self.until(lambda: b'\x1b]9;4;0;0\x07' in self.output)
            self.assertIn('\x1b]0;OMP · '.encode(), self.output, 'focus acknowledgement keeps the active agent name')
            time.sleep(.3)
            os.write(self.master, b'\x18')
            self.until(lambda: isinstance(json.loads(self.report.read_text())['phase'], dict))
            self.assertEqual(json.loads(self.report.read_text())['phase'], {'text': 'draft'})
        self.mark('processing')
        self.assertIn(b'\x1b]9;4;3;0\x07', self.output)
        self.output = b''
        os.write(self.master, b'\x1b[I')
        end = time.monotonic() + .3
        while time.monotonic() < end:
            self.pump(.05)
        self.assertNotIn(b'\x1b]9;4;0;0\x07', self.output)
        os.write(self.master, b'\x04')
        end = time.monotonic() + 5
        while self.proc.poll() is None and time.monotonic() < end:
            try:
                self.pump(.05)
            except OSError:
                break
        self.assertIsNotNone(self.proc.poll(), 'empty-editor Ctrl+D should exit the private TUI')
        self.assertIn(b'\x1b[?1004l', self.output, 'exit must disable focus reports')
        self.assertIn(b'\x1b]9;4;0;0\x07', self.output, 'exit must clear the native processing indicator')
        self.assertIn(('\x1b]0;' + self.root.name + '\x1b\\').encode(), self.output,
                      'shutdown must restore the plain project title')


if __name__ == '__main__':
    unittest.main()
