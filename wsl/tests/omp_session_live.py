"""Actual offline OMP session transition refreshes the tmux pane's state and task."""
import json
import os
import subprocess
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
    tmux_socket: str

    def launch_adapter(self, registration):
        self.launch(multiplexed=True,
            extra_imports='import adapter from ' + json.dumps((ROOT / 'wsl/omp/bootstrap-notify.js').as_uri()) + ';',
            extra_env={'BOOTSTRAP_NOTIFY_BIN': str(ROOT / 'bin' / 'notify-tmux.sh')}, extra_registration='''
 const handlers = new Map();
 adapter(new Proxy(pi, {get(target,key) {
   if(key === 'on') return (name,handler) => {
     handlers.set(name,handler);
     target.on(name, name === 'session_start' ? async (...args) => {await handler(...args); report('ready')} : handler);
   };
   return target[key];
 }}));
''' + registration)
        # OMP never runs a slash command typed while a session_start handler is pending, and the
        # adapter's handler lasts as long as its notify.sh call.
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'ready')

    def state(self, option):
        return subprocess.run(['tmux', '-S', self.tmux_socket, 'show-options', '-pqv', '-t', 'images', option],
                              capture_output=True, text=True, timeout=5).stdout.strip()

    def test_branch_discards_the_departed_waiting_status(self):
        self.transition_discards_waiting('branch', 'session_branch')

    def test_tree_navigation_discards_the_departed_waiting_status(self):
        self.transition_discards_waiting('navigateTree', 'session_tree')

    def transition_discards_waiting(self, method, event):
        self.launch_adapter('const transitionMethod = ' + json.dumps(method) + '; const transitionEvent = '
                            + json.dumps(event) + ';' + '''
 let entryId;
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
        self.until(lambda: (self.state('@bootstrap_agent'), self.state('@bootstrap_agent_task'))
                   == ('waiting', 'Departed branch'))
        os.write(self.master, b'/bootstrap-branch')
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'transitioned')
        self.until(lambda: self.state('@bootstrap_agent') == 'idle')

    def test_new_session_discards_the_departed_waiting_state_and_task(self):
        self.launch_adapter('''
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
        self.until(lambda: (self.state('@bootstrap_agent'), self.state('@bootstrap_agent_task'))
                   == ('waiting', 'Departed task'))
        os.write(self.master, b'/bootstrap-new')
        time.sleep(.3)
        os.write(self.master, b'\r')
        self.until(lambda: json.loads(self.report.read_text())['phase'] == 'switched')
        self.until(lambda: self.state('@bootstrap_agent') == 'idle'
                   and self.state('@bootstrap_agent_task') != 'Departed task')


if __name__ == '__main__':
    unittest.main()
