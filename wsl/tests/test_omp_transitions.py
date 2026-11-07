"""OMP session transitions at the notification adapter boundary."""
import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import cast

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.slow
@pytest.mark.parametrize(('event', 'reason'), [
    ('session_switch', 'new'), ('session_switch', 'resume'), ('session_switch', 'fork'),
    ('session_branch', 'branch'), ('session_branch', 'fork'), ('session_branch', 'btw'),
    ('session_tree', None),
])
def test_transition_resets_session_and_restores_review(tmp_path, event, reason):
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    helper = tmp_path / 'notify'
    helper.write_text('#!/bin/sh\nprintf "%s|%s\\n" "$1" "$BOOTSTRAP_AGENT_TASK" >> "$RECEIPT"\n')
    helper.chmod(0o755)
    script = r'''
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
let title = 'OMP | Old task';
extension({on:(name,handler)=>handlers.set(name,handler),getSessionName:()=>title});
const ctx = {hasUI:true};
const event = process.env.EVENT, reason = JSON.parse(process.env.REASON) ?? undefined;
const rows = () => readFileSync(process.env.RECEIPT,'utf8').trim().split('\n');
await handlers.get('agent_start')({},ctx);
await handlers.get('tool_approval_requested')({toolCallId:'old'},ctx);
title = 'OMP | ' + reason + ' task';
await handlers.get(event)({reason:reason ?? undefined},{hasUI:false});
assert.deepEqual(rows(), ['processing|Old task','waiting|Old task']);
await handlers.get(event)({reason:reason ?? undefined},ctx);
assert.equal(rows().at(-1), 'idle|' + reason + ' task');
await handlers.get('tool_approval_resolved')({toolCallId:'old'},ctx);
assert.equal(rows().at(-1), 'idle|' + reason + ' task');
assert.equal(rows().length, 3);
await handlers.get(event)({reason:'fork'},
  {hasUI:true,isIdle:()=>false,getPendingPlanReview:()=>({reviewId:'restored'})});
assert.equal(rows().at(-1), 'waiting|' + reason + ' task');
await handlers.get('plan_review_resolved')({reviewId:'restored'},ctx);
assert.equal(rows().at(-1), 'processing|' + reason + ' task');
await handlers.get(event)({reason:'fork'},{hasUI:true,isIdle:()=>false});
assert.equal(rows().at(-1), 'processing|' + reason + ' task');
'''
    env = dict(os.environ, TEST_MODULE=(ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
               BOOTSTRAP_NOTIFY_BIN=str(helper), RECEIPT=str(tmp_path / 'receipt'),
               EVENT=event, REASON=json.dumps(reason), TMUX='')
    result = subprocess.run([cast(str, node), '--input-type=module', '-e', script], env=env,
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.slow
def test_approval_waiting_tracks_every_pending_prompt(tmp_path):
    node = shutil.which('node')
    if not node:
        pytest.skip('node is required')
    helper = tmp_path / 'notify'
    helper.write_text('#!/bin/sh\nprintf \"%s\\n\" \"$1\" > \"$RECEIPT\"\n')
    helper.chmod(0o755)
    script = r'''
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
const {default: extension} = await import(process.env.TEST_MODULE);
const handlers = new Map();
extension({on: (name, handler) => handlers.set(name, handler)});
assert.ok(handlers.has('tool_approval_requested'));
assert.ok(handlers.has('tool_approval_resolved'));
const ctx = {hasUI: true};
const state = () => readFileSync(process.env.RECEIPT, 'utf8').trim();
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
    env = dict(os.environ, TEST_MODULE=(ROOT / 'wsl/omp/bootstrap-notify.js').as_uri(),
               BOOTSTRAP_NOTIFY_BIN=str(helper), RECEIPT=str(tmp_path / 'receipt'), TMUX='')
    result = subprocess.run([cast(str, node), '--input-type=module', '-e', script], env=env,
                            capture_output=True, text=True, timeout=10)
    assert result.returncode == 0, result.stdout + result.stderr
    assert 'regression passed' in result.stdout
