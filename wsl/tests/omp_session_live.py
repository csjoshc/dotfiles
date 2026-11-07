"""Actual offline OMP session transition refreshes terminal state and task."""
import json
import os
import time
import unittest
from pathlib import Path

import omp_images_live as support

ROOT = Path(__file__).resolve().parents[2]


class OmpSession(unittest.TestCase):
    launch = support.OmpImages.launch
    close = support.OmpImages.close
    drain_until_exit = support.OmpImages.drain_until_exit
    pump = support.OmpImages.pump
    until = support.OmpImages.until
    # Set by the borrowed OmpImages.launch.
    report: Path
    master: int
    output: bytes

    def test_branch_discards_the_departed_waiting_status(self):
        self.transition_discards_waiting('branch', 'session_branch')

    def test_tree_navigation_discards_the_departed_waiting_status(self):
        self.transition_discards_waiting('navigateTree', 'session_tree')

    def transition_discards_waiting(self, method, event):
        self.launch(extra_imports='import adapter from ' + json.dumps((ROOT / 'wsl/omp/bootstrap-notify.js').as_uri()) + ';',
            extra_env={'BOOTSTRAP_NOTIFY_BIN': str(ROOT / 'wsl/notify.sh')}, extra_registration='const transitionMethod = '
                + json.dumps(method) + '; const transitionEvent = ' + json.dumps(event) + ';' + '''
 const handlers = new Map();
 let entryId;
 adapter(new Proxy(pi, {get(target,key) {
   if(key === 'on') return (name,handler) => {handlers.set(name,handler); target.on(name,handler)};
   return target[key];
 }}));
 pi.on(transitionEvent, () => report('transitioned'));
 pi.registerCommand('bootstrap-seed', {description:'Offline branch fixture',handler:async(_args,ctx)=>{
   await ctx.newSession({setup:async manager=>{
     manager.appendMessage({role:'user',content:[{type:'text',text:'Offline draft'}],timestamp:Date.now()});
     entryId = manager.getLeafId();
   }});
   await pi.setSessionName('OMP | Departed branch');
   await handlers.get('agent_start')({},ctx);
   await handlers.get('tool_approval_requested')({toolCallId:'old'},ctx);
   report('waiting');
 }});
 pi.registerCommand('bootstrap-branch', {description:'Offline real branch',handler:async(_args,ctx)=>{
   const result = await ctx[transitionMethod](entryId);
   if(result.cancelled) report('cancelled');
 }});
''')
        os.write(self.master, b'/bootstrap-seed')
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'waiting')
        self.until(lambda: b'Departed branch\x1b\\' in self.output)
        self.assertIn(b'\x1b]9;4;4;100\x07', self.output)
        self.output = b''
        os.write(self.master, b'/bootstrap-branch')
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'transitioned')
        self.until(lambda: '\x1b]0;[idle] OMP · '.encode() in self.output)
        self.assertIn(b'\x1b]9;4;0;0\x07', self.output)

    def test_new_session_discards_the_departed_waiting_state_and_task(self):
        self.launch(extra_imports='import adapter from ' + json.dumps((ROOT / 'wsl/omp/bootstrap-notify.js').as_uri()) + ';',
            extra_env={'BOOTSTRAP_NOTIFY_BIN': str(ROOT / 'wsl/notify.sh')}, extra_registration='''
 const handlers = new Map();
 adapter(new Proxy(pi, {get(target,key) {
   if(key === 'on') return (name,handler) => {handlers.set(name,handler); target.on(name,handler)};
   return target[key];
 }}));
 pi.registerCommand('bootstrap-old', {description:'Offline old state',handler:async(_args,ctx)=>{
   await pi.setSessionName('OMP | Departed task');
   await handlers.get('agent_start')({},ctx);
   await handlers.get('tool_approval_requested')({toolCallId:'old'},ctx);
   report('waiting');
 }});
 pi.registerCommand('bootstrap-new', {description:'Offline real new session',handler:async(_args,ctx)=>{
   const result = await ctx.newSession();
   report(result.cancelled ? 'cancelled' : 'switched');
 }});
''')
        os.write(self.master, b'/bootstrap-old')
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'waiting')
        self.until(lambda: b'Departed task\x1b\\' in self.output)
        self.assertIn(b'\x1b]9;4;4;100\x07', self.output)
        self.output = b''
        os.write(self.master, b'/bootstrap-new')
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'switched')
        self.until(lambda: '\x1b]0;[idle] OMP · '.encode() in self.output)
        self.assertNotIn(b'Departed task\x1b\\', self.output)
        self.assertIn(b'\x1b]9;4;0;0\x07', self.output)


if __name__ == '__main__':
    unittest.main()
