"""OMP lifecycle adapter, with the real notification helper and tmux backend."""
import shutil
import subprocess
import unittest

import test_shell as support


class OmpNotifyTests(unittest.TestCase):
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux

    def test_session_transitions_refresh_identity_state_and_pending_prompt_ownership(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
let title = 'OMP | Old task';
extension({on:(name,handler)=>handlers.set(name,handler),getSessionName:()=>title});
const ctx = {hasUI:true};
const option = key => execFileSync('tmux',['-S',process.env.TEST_SOCKET,
  'show-options','-pqv','-t',process.env.TMUX_PANE,key],{encoding:'utf8'}).trim();
for (const [event,reason] of [['session_switch','new'],['session_switch','resume'],
                            ['session_switch','fork'],['session_branch','branch'],
                            ['session_branch','fork'],['session_branch','btw'],
                            ['session_tree',undefined]]) {
  await handlers.get('agent_start')({},ctx);
  await handlers.get('tool_approval_requested')({toolCallId:'old'},ctx);
  title = 'OMP | ' + reason + ' task';
  await handlers.get(event)({reason},{hasUI:false});
  assert.equal(option('@bootstrap_agent'),'waiting','headless switch cannot alter the owner');
  await handlers.get(event)({reason},ctx);
  assert.equal(option('@bootstrap_agent'),'idle');
  assert.equal(option('@bootstrap_agent_task'),reason + ' task');
  await handlers.get('tool_approval_resolved')({toolCallId:'old'},ctx);
  assert.equal(option('@bootstrap_agent'),'idle','departed prompt must not resume the new session');
}
for (const event of ['session_switch','session_branch','session_tree']) {
  await handlers.get(event)({reason:'fork'},
    {hasUI:true,isIdle:()=>false,getPendingPlanReview:()=>({reviewId:'restored'})});
  assert.equal(option('@bootstrap_agent'),'waiting');
  await handlers.get('plan_review_resolved')({reviewId:'restored'},ctx);
  assert.equal(option('@bootstrap_agent'),'processing');
  await handlers.get(event)({reason:'fork'},{hasUI:true,isIdle:()=>false});
  assert.equal(option('@bootstrap_agent'),'processing','active reconnect must not look idle');
}
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_session_start_publishes_idle_identity_and_discards_previous_pending_prompts(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on:(name,handler)=>handlers.set(name,handler),getSessionName:()=> 'OMP | New session'});
const ctx = {hasUI:true};
const option = key => execFileSync('tmux',['-S',process.env.TEST_SOCKET,
  'show-options','-pqv','-t',process.env.TMUX_PANE,key],{encoding:'utf8'}).trim();
await handlers.get('agent_start')({},ctx);
await handlers.get('tool_approval_requested')({toolCallId:'old'},ctx);
await handlers.get('session_start')({}, {hasUI:false});
assert.equal(option('@bootstrap_agent'),'waiting','headless startup cannot alter the owner');
await handlers.get('session_start')({},ctx);
assert.equal(option('@bootstrap_agent'),'idle','interactive startup must publish ready/idle immediately');
assert.equal(option('@bootstrap_agent_name'),'OMP');
assert.equal(option('@bootstrap_agent_task'),'New session');
await handlers.get('tool_approval_resolved')({toolCallId:'old'},ctx);
assert.equal(option('@bootstrap_agent'),'idle','a prompt from the previous session cannot resume this one');
await handlers.get('session_start')({}, {hasUI:true,isIdle:()=>false});
assert.equal(option('@bootstrap_agent'),'processing','reconnecting an active session cannot look ready');
await handlers.get('agent_start')({},ctx);
assert.equal(option('@bootstrap_agent'),'processing');
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_synchronous_spawn_failure_does_not_poison_later_notifications(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on:(name,handler)=>handlers.set(name,handler)});
const state = () => execFileSync('tmux',['-S',process.env.TEST_SOCKET,
  'show-options','-pqv','-t',process.env.TMUX_PANE,'@bootstrap_agent'],{encoding:'utf8'}).trim();
process.env.BOOTSTRAP_TEST_LARGE_ENV = 'x'.repeat(200000);
await handlers.get('agent_start')({}, {hasUI:true});
delete process.env.BOOTSTRAP_TEST_LARGE_ENV;
assert.equal(state(), '', 'the oversized environment must prevent the first helper from starting');
await handlers.get('agent_start')({}, {hasUI:true});
assert.equal(state(), 'processing', 'delivery queue must recover after a synchronous spawn error');
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_session_start_restores_an_existing_plan_reviews_waiting_state(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on:(name,handler)=>handlers.set(name,handler)});
const state = () => execFileSync('tmux',['-S',process.env.TEST_SOCKET,
  'show-options','-pqv','-t',process.env.TMUX_PANE,'@bootstrap_agent'],{encoding:'utf8'}).trim();
const ctx = {hasUI:true,isIdle:()=>false,getPendingPlanReview:()=>({reviewId:'existing-review'})};
await handlers.get('session_start')({},ctx);
assert.equal(state(),'waiting','reload must recover the review whose requested event was missed');
await handlers.get('plan_review_resolved')({reviewId:'existing-review',choice:'keep'},ctx);
assert.equal(state(),'processing','resolving the restored review must resume normal status');
await handlers.get('session_start')({}, {hasUI:false,getPendingPlanReview:()=>assert.fail('headless startup must not inspect the owner')});
assert.equal(state(),'processing');
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_interactive_agent_start_marks_processing_without_child_updates(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
let taskName = 'Repair terminal focus';
extension({on: (name, handler) => handlers.set(name, handler), getSessionName: () => taskName});
assert.ok(handlers.has('agent_start'));
assert.ok(handlers.has('session_start'));
assert.ok(handlers.has('session_shutdown'));
const noNativeListener = {onTerminalInput: () => assert.fail('tmux/headless sessions must not install native focus reporting')};
process.env.WT_SESSION = 'bootstrap-unit-focus';
await handlers.get('session_start')({}, {hasUI:false, ui:noNativeListener});
await handlers.get('session_start')({}, {hasUI:true, ui:noNativeListener});
await handlers.get('session_shutdown')({});
const state = () => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', process.env.TMUX_PANE, '@bootstrap_agent'], {encoding: 'utf8'}).trim();
assert.equal(state(), 'idle');
await handlers.get('agent_start')({type: 'agent_start'}, {hasUI: false, mode: 'print'});
assert.equal(state(), 'idle', 'headless child must not overwrite the owning pane');
await handlers.get('agent_start')({type: 'agent_start'}, {hasUI: true, mode: 'tui'});
assert.equal(state(), 'processing');
const agentName = () => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', process.env.TMUX_PANE, '@bootstrap_agent_name'], {encoding:'utf8'}).trim();
assert.equal(agentName(), 'OMP', 'identify the owning agent rather than its runtime executable');
const task = () => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', process.env.TMUX_PANE, '@bootstrap_agent_task'], {encoding:'utf8'}).trim();
assert.equal(task(), 'Repair terminal focus');
taskName = 'x'.repeat(200000);
await handlers.get('agent_start')({}, {hasUI:true});
assert.equal(task(), 'x'.repeat(96), 'bound metadata before launching the notifier');
taskName = 'Safe\\0\\n' + '😀'.repeat(100);
await handlers.get('agent_start')({}, {hasUI:true});
assert.equal(task(), 'Safe' + '😀'.repeat(92), 'remove NUL before spawn and preserve Unicode characters');
taskName = 'Repair terminal focus';
await handlers.get('session_shutdown')({}, {hasUI:false});
assert.equal(state(), 'processing', 'headless shutdown cannot clear the owning pane');
await handlers.get('session_shutdown')({}, {hasUI:true});
assert.equal(state(), '', 'interactive shutdown must clear the stale processing state');
assert.equal(agentName(), '', 'shutdown must remove the cached agent name');
assert.equal(task(), '', 'shutdown must remove the task label');
await handlers.get('agent_start')({}, {hasUI:true});
process.env.TMUX_PANE = '%999999';
await handlers.get('agent_start')({type: 'agent_start'}, {hasUI: true, mode: 'tui'});
console.log('OMP real tmux processing regression passed');
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('regression passed', result.stdout)

    def test_done_requires_terminal_success_and_ignores_headless_children(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on: (name, handler) => handlers.set(name, handler)});
assert.ok(handlers.has('agent_end'));
const ctx = {hasUI: true, mode: 'tui'};
const state = () => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', process.env.TMUX_PANE, '@bootstrap_agent'], {encoding: 'utf8'}).trim();
const complete = {type: 'agent_end', messages: [{role: 'assistant', stopReason: 'stop'}]};
await handlers.get('agent_start')({}, ctx);
for (const flags of [{willContinue: true}, {awaitingAsyncWork: true},
                     {isTerminal: false}, {yielded: false}]) {
  await handlers.get('agent_end')({...complete, ...flags}, ctx);
  assert.equal(state(), 'processing', 'a continuation cannot mark the pane done');
}
await handlers.get('agent_end')(complete, {hasUI: false});
assert.equal(state(), 'processing');
for (const stopReason of ['error', 'aborted']) {
  await handlers.get('agent_end')({...complete, messages: [{role: 'assistant', stopReason}]}, ctx);
  assert.notEqual(state(), 'done', 'failed/interrupted turns cannot be marked done');
  if (stopReason === 'error') assert.equal(state(), 'error', 'terminal failure needs its own indicator');
  if (stopReason === 'aborted') assert.equal(state(), 'idle', 'interruption ends the processing indicator');
}
await handlers.get('agent_end')(complete, ctx);
assert.equal(state(), 'done');
console.log('OMP real tmux completion regression passed');
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('regression passed', result.stdout)

    def test_approval_waiting_tracks_every_pending_prompt_without_changing_decisions(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js from the configured zsh environment')
        script = '''
import assert from 'node:assert/strict';
import {execFileSync} from 'node:child_process';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on: (name, handler) => handlers.set(name, handler)});
assert.ok(handlers.has('tool_approval_requested'));
assert.ok(handlers.has('tool_approval_resolved'));
const ctx = {hasUI: true};
const state = () => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', process.env.TMUX_PANE, '@bootstrap_agent'], {encoding: 'utf8'}).trim();
await handlers.get('agent_start')({}, ctx);
await handlers.get('tool_approval_requested')({toolCallId: 'child'}, {hasUI: false});
assert.equal(state(), 'processing');
for (const toolCallId of ['one', 'one', 'two']) {
  assert.equal(await handlers.get('tool_approval_requested')({toolCallId}, ctx), undefined);
  assert.equal(state(), 'waiting');
}
assert.equal(await handlers.get('tool_approval_resolved')({toolCallId: 'one', approved: true}, ctx), undefined);
assert.equal(state(), 'waiting', 'second approval is still pending');
await handlers.get('tool_approval_resolved')({toolCallId: 'unknown', approved: true}, ctx);
assert.equal(state(), 'waiting');
assert.equal(await handlers.get('tool_approval_resolved')({toolCallId: 'two', approved: false}, ctx), undefined);
assert.equal(state(), 'processing', 'the agent resumes to handle the denial');
assert.ok(handlers.has('tool_execution_start'));
assert.ok(handlers.has('tool_execution_end'));
await handlers.get('tool_execution_start')({toolName: 'bash', toolCallId: 'normal'}, ctx);
assert.equal(state(), 'processing', 'ordinary tools must not look like a question');
await handlers.get('tool_execution_start')({toolName: 'ask', toolCallId: 'question'}, ctx);
assert.equal(state(), 'waiting');
await handlers.get('tool_approval_requested')({toolCallId: 'overlap'}, ctx);
await handlers.get('tool_execution_end')({toolName: 'ask', toolCallId: 'question'}, ctx);
assert.equal(state(), 'waiting', 'approval remains pending after the question closes');
await handlers.get('tool_approval_resolved')({toolCallId: 'overlap', approved: true}, ctx);
assert.equal(state(), 'processing');
assert.ok(handlers.has('plan_review_requested'));
assert.ok(handlers.has('plan_review_resolved'));
await handlers.get('plan_review_requested')({reviewId: 'plan'}, ctx);
assert.equal(state(), 'waiting');
await handlers.get('tool_execution_start')({toolName: 'ask', toolCallId: 'review-question'}, ctx);
assert.equal(await handlers.get('plan_review_resolved')({reviewId: 'plan', choice: 'keep'}, ctx), undefined);
assert.equal(state(), 'waiting', 'question remains pending after plan review closes');
await handlers.get('tool_execution_end')({toolName: 'ask', toolCallId: 'review-question'}, ctx);
assert.equal(state(), 'processing');
console.log('OMP approval regression passed');
'''
        env = dict(self.env, TEST_MODULE=(support.ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
                   TEST_SOCKET=self.socket, BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'wsl/notify.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('regression passed', result.stdout)


if __name__ == '__main__':
    unittest.main()
