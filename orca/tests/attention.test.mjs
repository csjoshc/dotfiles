import assert from 'node:assert/strict';
import test from 'node:test';
import { jumpAgent, refreshAgentLabels } from '../plugin/attention.mjs';

function scenario() {
  const context = {
    branch: 'feature/注意',
    displayName: 'project',
    terminals: ['shell', 'wait-b', 'wait-a', 'failed', 'done', 'blocked'].map(id => ({ id })),
  };
  const rows = [
    { terminalId: 'done', agent: 'codex', state: 'done', stateStartedAt: 1 },
    { terminalId: 'wait-b', agent: 'claude', state: 'waiting', stateStartedAt: 20 },
    { terminalId: 'wait-a', agent: 'claude', state: 'waiting', stateStartedAt: 20 },
    { terminalId: 'failed', agent: 'omp', state: 'done', stateStartedAt: 5 },
    { terminalId: 'blocked', agent: 'codex', state: 'blocked', stateStartedAt: 0 },
    { terminalId: 'outsider', agent: 'codex', state: 'waiting', stateStartedAt: 0 },
  ].map(row => ({ title: 'PROMPT_SECRET', ...row }));
  const terminals = context.terminals.map(({ id }) => ({
    handle: id, worktreeId: 'w1', worktreePath: '/repo path/注意',
    branch: 'feature/注意', tabId: id, leafId: 'leaf', connected: true,
    executionHostId: 'local', ptyId: id, incarnationId: `inc-${id}`,
    title: 'PROMPT_SECRET', preview: 'TRANSCRIPT_SECRET',
  }));
  const workspace = {
    worktreeId: 'w1', repo: 'project', branch: 'feature/注意',
    agents: rows.map(row => ({
      paneKey: `${row.terminalId}:leaf`, parentPaneKey: null,
      agentType: row.agent,
      state: row.state, stateStartedAt: row.stateStartedAt,
      taskTitle: row.terminalId === 'failed' ? 'Fix parser' : null,
      prompt: 'PROMPT_SECRET', lastAssistantMessage: 'TRANSCRIPT_SECRET',
      mainAgent: {
        state: row.state, stateStartedAt: row.stateStartedAt,
        ...(row.state === 'done' ? { outcome: row.terminalId === 'failed' ? 'failure' : 'success' } : {}),
      },
    })),
  };
  const focused = [];
  const messages = [];
  let active = 'shell';
  const hostMethods = {
    'workspace.readContext': async () => structuredClone(context),
    'agents.list': async () => ({ agents: structuredClone(rows) }),
    'terminal.activeContext': async () => ({
      terminalId: active, workspaceId: 'w1', executionHostId: 'local',
      tabId: active, leafId: 'leaf', ptyId: active, incarnationId: `inc-${active}`,
      cols: 80, viewportRows: 24,
    }),
  };
  const commands = {
    'terminal list': async argv => {
      assert.deepEqual(argv, ['terminal', 'list', '--json']);
      return { terminals, totalCount: terminals.length, truncated: false };
    },
    'worktree ps': async () => ({ worktrees: [workspace], truncated: false }),
    'terminal show': async argv => {
      assert.equal(argv.includes('--worktree'), false);
      return { terminal: terminals.find(t => t.handle === argv[3]) };
    },
    'terminal switch': async argv => {
      active = argv[argv.indexOf('--terminal') + 1];
      focused.push(active);
      return { focus: { handle: active, tabId: active, worktreeId: 'w1', navigated: true } };
    },
  };
  return {
    context, rows, terminals, workspace, focused, messages, commands, hostMethods,
    services: {
      host: (method, params) => hostMethods[method](params),
      cli: argv => commands[argv.slice(0, 2).join(' ')](argv),
      notify: async message => messages.push(message),
    },
  };
}

test('public plugin agents and runtime worktree/terminal contracts yield priority cycles and safe context', async () => {
  const s = scenario();
  for (let i = 0; i < 5; i++) await jumpAgent(s.services);
  assert.deepEqual(s.focused, ['wait-a', 'wait-b', 'failed', 'done', 'wait-a']);
  assert.ok(s.messages.some(message => message.includes('omp · project · feature/注意 · Fix parser')));
  assert.ok(s.messages.every(message => !message.includes('SECRET')));
});

test('pane labels use structured agent/repo/branch/task and never terminal title or prompt', async () => {
  const s = scenario();
  const labels = new Map();
  s.workspace.agents.find(row => row.paneKey === 'failed:leaf').taskTitle = 'Fix\nparser\u001b';
  s.commands['terminal set-pane-title'] = async argv => {
    labels.set(argv[argv.indexOf('--terminal') + 1], argv[argv.indexOf('--title') + 1]);
    return { paneTitle: { handle: argv[3], title: argv[5] } };
  };
  await refreshAgentLabels(s.services);
  assert.equal(labels.get('failed'), 'omp · project · feature/注意 · Fix parser');
  assert.equal(labels.has('outsider'), false);
  assert.ok([...labels.values()].every(label => !label.includes('SECRET')));
});

test('blocked is not failure and old hosts report missing failure evidence', async () => {
  const s = scenario();
  s.rows.splice(0, s.rows.length,
    { terminalId: 'blocked', agent: 'codex', state: 'blocked', stateStartedAt: 0 },
    { terminalId: 'done', agent: 'codex', state: 'done', stateStartedAt: 1 });
  s.workspace.agents = s.workspace.agents.filter(row =>
    ['blocked:leaf', 'done:leaf'].includes(row.paneKey));
  s.workspace.agents.forEach(row => delete row.mainAgent);
  assert.deepEqual(await jumpAgent(s.services), {
    status: 'focused', terminalId: 'done', kind: 'done', failureStatusAvailable: false,
  });
  assert.deepEqual(s.focused, ['done']);
});

test('failed focus does not consume a candidate, and simultaneous jumps stay ordered', async () => {
  const s = scenario();
  const focus = s.commands['terminal switch'];
  s.commands['terminal switch'] = async () => ({ focus: { handle: 'wait-a', navigated: false } });
  await assert.rejects(jumpAgent(s.services), /could not focus/);
  s.commands['terminal switch'] = focus;
  await Promise.all([jumpAgent(s.services), jumpAgent(s.services)]);
  assert.deepEqual(s.focused, ['wait-a', 'wait-b']);
});

test('terminal replacement refuses to focus an old candidate', async () => {
  const s = scenario();
  s.commands['terminal show'] = async () => ({
    terminal: { ...s.terminals.find(t => t.handle === 'wait-a'), incarnationId: 'replacement' },
  });
  await assert.rejects(jumpAgent(s.services), /identity changed/);
  assert.deepEqual(s.focused, []);
});

test('jump includes local fan-out workspaces but excludes disconnected and remote terminals', async () => {
  const s = scenario();
  s.terminals.push(
    { ...s.terminals[1], handle: 'lease', worktreeId: 'w2', tabId: 'lease' },
    { ...s.terminals[1], handle: 'remote', worktreeId: 'w3', executionHostId: 'ssh', tabId: 'remote' },
    { ...s.terminals[1], handle: 'offline', worktreeId: 'w2', connected: false, tabId: 'offline' },
  );
  s.commands['worktree ps'] = async () => ({
    truncated: false, worktrees: [s.workspace, {
      worktreeId: 'w2', repo: 'leased', branch: 'lease-branch',
      agents: ['lease', 'offline'].map(id => ({
        paneKey: `${id}:leaf`, parentPaneKey: null, agentType: 'codex',
        mainAgent: { state: 'waiting', stateStartedAt: 1 },
      })),
    }, {
      worktreeId: 'w3', agents: [{
        paneKey: 'remote:leaf', parentPaneKey: null, agentType: 'codex',
        mainAgent: { state: 'waiting', stateStartedAt: 0 },
      }],
    }],
  });
  assert.equal((await jumpAgent(s.services)).terminalId, 'lease');
  assert.deepEqual(s.focused, ['lease']);
  assert.ok(s.messages[0].includes('codex · leased · lease-branch'));
});

test('unready active terminal refuses without switching', async () => {
  for (const value of [null, new Error('Not ready')]) {
    const s = scenario();
    s.hostMethods['terminal.activeContext'] = async () => {
      if (value instanceof Error) throw value;
      return value;
    };
    await assert.rejects(jumpAgent(s.services));
    assert.deepEqual(s.focused, []);
  }
});
