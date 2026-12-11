"""OpenCode v2 event adapter against a real disposable tmux server, offline."""
import os
import shutil
import subprocess
import unittest

import pytest
import test_shell as support


class OpenCodeNotifyTests(unittest.TestCase):
    pane: str
    socket: str
    env: dict[str, str]
    setUp = support.TmuxTests.setUp
    tmux = support.TmuxTests.tmux

    @pytest.mark.slow
    def test_session_owned_events_reach_only_their_real_pane(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('requires Linux Node.js (run through the configured zsh environment)')
        other = self.tmux('new-window', '-d', '-P', '-F', '#{pane_id}', 'sleep 120').stdout.strip()
        module = (support.ROOT / 'wsl/opencode/bootstrap-notify.js').as_uri()
        script = '''
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
const { default: plugin, handle, stateFor } = await import(process.env.TEST_MODULE);
assert.equal(plugin.id, 'bootstrap-terminal-notify');
for (const [event, state] of [
  ['permission.asked', 'waiting'], ['form.created', 'waiting'],
  ['session.execution.started', 'processing'],
  ['session.execution.failed', 'waiting'], ['session.execution.succeeded', 'done']
]) assert.equal(stateFor(event), state);
assert.equal(stateFor('session.step.ended'), null);
const dir = '/repo with spaces';
const sessions = {
  top: {id: 'top', title: 'Repair parent task', location: {directory: dir}},
  child: {id: 'child', title: 'Child-only task', parentID: 'top', location: {directory: dir}},
  elsewhere: {id: 'elsewhere', location: {directory: '/other'}},
  cycle: {id: 'cycle', parentID: 'cycle', location: {directory: dir}},
};
const ctx = {location: {directory: dir}, session: {get: async ({sessionID}) => sessions[sessionID]}};
let target = {tmux: process.env.TEST_TMUX, pane: process.env.TEST_PANE};
const targets = [];
const deps = {
  service: true,
  sessionTarget: async (id) => {targets.push(id); return target},
};
const event = (type, sessionID) => ({type, data: {sessionID}});
const option = pane => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', pane, '@bootstrap_agent'], {encoding: 'utf8'}).trim();
await handle(ctx, deps, event('session.execution.started', 'top'));
assert.equal(option(process.env.TEST_PANE), 'processing');
const agentName = pane => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', pane, '@bootstrap_agent_name'], {encoding:'utf8'}).trim();
assert.equal(agentName(process.env.TEST_PANE), 'OpenCode');
assert.equal(agentName(process.env.TEST_OTHER), '', 'the service startup pane must not receive the name');
const task = pane => execFileSync('tmux', ['-S', process.env.TEST_SOCKET,
  'show-options', '-pqv', '-t', pane, '@bootstrap_agent_task'], {encoding:'utf8'}).trim();
assert.equal(task(process.env.TEST_PANE), 'Repair parent task');
await handle(ctx, deps, event('session.execution.interrupted', 'child'));
assert.equal(option(process.env.TEST_PANE), 'processing', 'child interruption cannot mark its parent idle');
for (const reason of ['user','shutdown','superseded','inactivity']) {
  await handle(ctx, deps, {type:'session.execution.interrupted',data:{sessionID:'top',reason}});
  assert.equal(option(process.env.TEST_PANE), 'idle', 'interruption must stop the processing indicator');
  assert.equal(agentName(process.env.TEST_PANE), 'OpenCode');
  await handle(ctx, deps, event('session.execution.started','top'));
  assert.equal(option(process.env.TEST_PANE), 'processing', 'new execution must restore processing');
}
assert.equal(stateFor('session.execution.interrupted'), 'idle');
targets.length = 0;
await handle(ctx, deps, event('permission.asked', 'child'));
assert.deepEqual(targets, ['top']);
assert.equal(option(process.env.TEST_PANE), 'waiting');
assert.equal(task(process.env.TEST_PANE), 'Repair parent task', 'child events must use the root title');
assert.equal(option(process.env.TEST_OTHER), '');
await handle(ctx, deps, event('session.execution.succeeded', 'child'));
assert.equal(option(process.env.TEST_PANE), 'waiting', 'child completion must not mark parent done');
await handle(ctx, deps, event('session.execution.succeeded', 'top'));
assert.equal(option(process.env.TEST_PANE), 'done');
sessions.top.title = 'x'.repeat(200000);
await handle(ctx, deps, event('session.execution.succeeded', 'top'));
assert.equal(task(process.env.TEST_PANE), 'x'.repeat(96), 'large titles must not exceed the process environment limit');
sessions.top.title = 'Safe\\0\\n' + '😀'.repeat(100);
await handle(ctx, deps, event('session.execution.succeeded', 'top'));
assert.equal(task(process.env.TEST_PANE), 'Safe' + '😀'.repeat(92), 'sanitize before spawn and preserve Unicode characters');
sessions.top.title = undefined;
await handle(ctx, deps, event('session.execution.succeeded', 'top'));
assert.equal(task(process.env.TEST_PANE), '', 'missing title must remove obsolete task metadata');
sessions.top.title = 'Repair parent task';
target = {tmux: process.env.TEST_TMUX, pane: process.env.TEST_OTHER};
await handle(ctx, deps, {type: 'form.created', data: {form: {sessionID: 'child'}}});
assert.equal(option(process.env.TEST_OTHER), 'waiting', 'resumed session uses its new pane');
assert.equal(agentName(process.env.TEST_OTHER), 'OpenCode', 'name follows the resolved session target');
assert.equal(task(process.env.TEST_OTHER), 'Repair parent task');
await handle(ctx, deps, event('session.execution.succeeded', 'elsewhere'));
assert.equal(option(process.env.TEST_OTHER), 'waiting');
for (const invalid of [undefined, {}, {tmux: process.env.TEST_TMUX, pane: '%1;bad'},
                       {tmux: 'relative,1,0', pane: process.env.TEST_OTHER}]) {
  target = invalid;
  await handle(ctx, deps, event('session.execution.succeeded', 'top'));
}
await handle(ctx, deps, event('session.execution.succeeded', 'missing'));
await handle(ctx, deps, event('permission.asked', 'cycle'));
assert.equal(option(process.env.TEST_OTHER), 'waiting');
// A service may inherit a stale terminal environment; it must drop it before subscribing.
const events = [event('session.execution.succeeded', 'top'), event('permission.asked', 'top')];
ctx.event = {subscribe: async function* ({signal}) {
  assert.equal(signal.aborted, false);
  yield* events;
}};
let calls = 0;
const cleanup = await plugin.setup(ctx, {...deps, sessionTarget: async () => {
  if (++calls === 1) throw Error('lookup down');
  return {tmux: process.env.TEST_TMUX, pane: process.env.TEST_OTHER};
}});
await new Promise(resolve => setTimeout(resolve, 100));
assert.equal(process.env.TMUX, undefined);
assert.equal(process.env.TMUX_PANE, undefined);
assert.equal(option(process.env.TEST_OTHER), 'waiting', 'lookup failure must not kill subscription');
cleanup();
console.log('OpenCode real tmux event regression passed');
'''
        env = dict(self.env, TEST_MODULE=module, TEST_TMUX=self.env['TMUX'],
                   TEST_PANE=self.pane, TEST_OTHER=other, TEST_SOCKET=self.socket,
                   BOOTSTRAP_NOTIFY_BIN=str(support.ROOT / 'lib' / 'notify-tmux.sh'))
        result = subprocess.run([node, '--input-type=module', '-e', script], env=env,
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('regression passed', result.stdout)


WEZTERM_SCRIPT = r"""
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { readFileSync, existsSync } from 'node:fs';
const { default: plugin, handle, TARGET_QUERY, parseTarget } = await import(process.env.TEST_MODULE);
const dir = '/repo';
const sessions = {top: {id: 'top', title: 'Native task', location: {directory: dir}}};
const calls = () => existsSync(process.env.BRIDGE_CALLS)
  ? readFileSync(process.env.BRIDGE_CALLS, 'utf8').trim().split('\n') : [];
const wezterm = {WEZTERM_PANE: '42', WEZTERM_WSL_BRIDGE: process.env.TEST_BRIDGE,
  WEZTERM_AGENT_STATUS_DIR: process.env.TEST_STATUS};
// The service shell answers for the TUI's own pane; parse what the query prints there.
const query = env => execFileSync('bash', ['-c', TARGET_QUERY], {encoding: 'utf8',
  env: {PATH: process.env.PATH, ...env}});
const target = parseTarget(query(wezterm));
assert.deepEqual(target, {pane: '42', bridge: process.env.TEST_BRIDGE, statusDir: process.env.TEST_STATUS});
assert.equal(parseTarget(query({...wezterm, HERDR_ENV: '1'})), null, 'Herdr owns attention');
assert.equal(parseTarget(query({...wezterm, WEZTERM_PANE: '4;2'})), null);
assert.equal(parseTarget(query({...wezterm, WEZTERM_WSL_BRIDGE: 'relative.py'})), null);
const ctx = {location: {directory: dir}, session: {get: async ({sessionID}) => sessions[sessionID]}};
// A stale outer tmux or Rex pane in the service's own environment must not win over the session's pane.
process.env.TMUX = '/tmp/stale,1,0'; process.env.TMUX_PANE = '%9';
Object.assign(process.env, {REX_BLOCK: 'stale-block', TERM_PROGRAM: 'rex'});
await handle(ctx, {service: true, sessionTarget: async () => target},
  {type: 'permission.asked', data: {sessionID: 'top'}});
assert.deepEqual(calls(), ['notify waiting 42 OpenCode Native task']);
delete process.env.TMUX; delete process.env.TMUX_PANE;
delete process.env.REX_BLOCK; delete process.env.TERM_PROGRAM;
// Standalone: the plugin's own environment is a native WezTerm WSL pane.
Object.assign(process.env, wezterm, {WEZTERM_PANE: '7'});
ctx.event = {subscribe: async function* () {
  yield {type: 'session.execution.succeeded', data: {sessionID: 'top'}};
}};
const cleanup = await plugin.setup(ctx, {service: false});
assert.equal(typeof cleanup, 'function', 'a native WezTerm pane must not disable the plugin');
await cleanup();
assert.deepEqual(calls().at(-1), 'notify done 7 OpenCode Native task');
process.env.HERDR_ENV = '1';
assert.equal(await plugin.setup(ctx, {service: false}), undefined, 'Herdr panes stay excluded');
console.log('OpenCode WezTerm bridge regression passed');
"""


def test_native_wezterm_wsl_pane_reaches_the_bridge(tmp_path):
    node = shutil.which('node') or ''
    if not node:
        pytest.skip('requires Linux Node.js (run through the configured zsh environment)')
    bridge = tmp_path / 'bridge.py'
    bridge.write_text('import os, sys\nwith open(os.environ["BRIDGE_CALLS"], "a") as f:\n'
                      '    print(*sys.argv[1:], os.environ["BOOTSTRAP_AGENT_NAME"],'
                      ' os.environ["BOOTSTRAP_AGENT_TASK"], file=f)\n')
    env = {'PATH': os.environ['PATH'], 'HOME': str(tmp_path),
           'TEST_MODULE': (support.ROOT / 'wsl/opencode/bootstrap-notify.js').as_uri(),
           'TEST_BRIDGE': str(bridge), 'TEST_STATUS': str(tmp_path / 'status'),
           'BRIDGE_CALLS': str(tmp_path / 'calls'), 'REX_NOTIFY_TTY': str(tmp_path / 'rex-tty'),
           'BOOTSTRAP_NOTIFY_BIN': str(support.ROOT / 'bin/agent-notify.sh')}
    result = subprocess.run([node, '--input-type=module', '-e', WEZTERM_SCRIPT], env=env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'regression passed' in result.stdout


if __name__ == '__main__':
    unittest.main()
