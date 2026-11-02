"""Actual adapter subprocess delivery carries stable state observations."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class OmpObservationTests(unittest.TestCase):
    def test_observation_age_and_identity_survive_repeats_and_change_with_state_or_session(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        with tempfile.TemporaryDirectory(prefix='bootstrap omp observation ') as scratch:
            root = Path(scratch)
            receipt = root / 'events.jsonl'
            helper = root / 'notify'
            helper.write_text('''#!/usr/bin/python3
import json,os,sys
with open(os.environ['OBSERVATION_RECEIPTS'],'a') as stream:
 stream.write(json.dumps([sys.argv[1],os.environ.get('BOOTSTRAP_AGENT_OBSERVATION')])+'\\n')
''')
            helper.chmod(0o755)
            script = '''
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on:(name,callback)=>handlers.set(name,callback)});
const ctx={hasUI:true};
const start=Date.now();
await handlers.get('session_start')({},ctx);
await handlers.get('tool_approval_requested')({toolCallId:'a'},ctx);
await handlers.get('tool_approval_requested')({toolCallId:'b'},ctx);
await handlers.get('tool_approval_resolved')({toolCallId:'a'},ctx);
await handlers.get('tool_approval_resolved')({toolCallId:'b'},ctx);
const done={messages:[{role:'assistant',stopReason:'stop'}]};
await handlers.get('agent_end')(done,ctx);
await handlers.get('agent_end')(done,ctx);
const restored={hasUI:true,getPendingPlanReview:()=>({reviewId:'restored'})};
await handlers.get('session_switch')({},restored);
await handlers.get('session_switch')({},restored);
// Queue both callbacks before the first child process finishes. Each must
// retain the observation captured for its own event at enqueue time.
await Promise.all([handlers.get('agent_start')({},ctx),
                  handlers.get('tool_approval_requested')({toolCallId:'queued'},ctx)]);
const rows=readFileSync(process.env.OBSERVATION_RECEIPTS,'utf8').trim().split('\\n').map(JSON.parse);
assert.deepEqual(rows.map(row=>row[0]),['idle','waiting','waiting','processing','done','done','waiting','waiting','processing','waiting']);
for(const [state,token] of rows) {
 assert.equal(typeof token,'string','every owned event needs an observation');
 const match=/^v1:([a-z]+):([0-9]{13}):([a-f0-9]{16})$/.exec(token);
 assert.ok(match,'observation has a bounded versioned format');
 assert.equal(match[1],state,'queued delivery must retain its event state');
 assert.ok(Number(match[2])>=start && Number(match[2])<=Date.now(),'age starts at the event, not process launch');
}
assert.equal(rows[1][1],rows[2][1],'another pending approval keeps the first waiting observation');
assert.equal(rows[4][1],rows[5][1],'repeated completion cannot refresh age or identity');
assert.notEqual(rows[6][1],rows[7][1],'a new/restored session gets a new observation even with the same state');
const unique=rows.filter((row,index)=>index!==2 && index!==5).map(row=>row[1]);
assert.equal(new Set(unique).size,unique.length,'each new state/session is distinct');
'''
            env = dict(os.environ, TEST_MODULE=(ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                BOOTSTRAP_NOTIFY_BIN=str(helper), OBSERVATION_RECEIPTS=str(receipt), TMUX='',
                BOOTSTRAP_AGENT_OBSERVATION='v1:waiting:1000000000000:0000000000000000')
            result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                    capture_output=True, text=True, timeout=8)
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)


if __name__ == '__main__':
    unittest.main()
