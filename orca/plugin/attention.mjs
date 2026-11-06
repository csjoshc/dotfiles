import { assertSameTerminal, readActiveTerminal } from './terminal-context.mjs';

const cycles = new WeakMap();
const priority = { waiting: 0, failed: 1, done: 2 };

function labelPart(value) {
  return typeof value === 'string'
    ? value.replace(/[\p{Cc}\p{Cf}]/gu, ' ').trim().slice(0, 100)
    : '';
}

async function agentContext(services, allLocal = false) {
  const context = await services.host('workspace.readContext', {});
  if (!context) return { context, agents: [] };
  const [{ agents }, listing, roster] = await Promise.all([
    services.host('agents.list', {}),
    services.cli(['terminal', 'list', '--json']),
    services.cli(['worktree', 'ps', '--json']),
  ]);
  if (listing.truncated || roster.truncated) {
    throw new Error('Agent listing is incomplete; narrow the workspace before jumping.');
  }
  const members = new Set(context.terminals.map(terminal => terminal.id));
  const resolved = listing.terminals.flatMap(terminal => {
    if (terminal.executionHostId !== 'local' || terminal.connected !== true) return [];
    if (!allLocal && !members.has(terminal.handle)) return [];
    const agent = agents.find(row => row.terminalId === terminal.handle);
    const workspace = roster.worktrees.find(row => row.worktreeId === terminal.worktreeId);
    const row = workspace?.agents.find(row =>
      row.paneKey === `${terminal.tabId}:${terminal.leafId}` && row.parentPaneKey === null);
    if (!row && !agent) return [];
    const state = row?.mainAgent?.state ?? row?.state ?? agent?.state;
    const kind = state === 'done' && row?.mainAgent?.outcome === 'failure' ? 'failed' : state;
    const since = row?.mainAgent?.stateStartedAt ?? row?.stateStartedAt ?? agent?.stateStartedAt;
    return [{
      terminalId: terminal.handle,
      workspaceId: terminal.worktreeId,
      identity: {
        terminalId: terminal.handle, workspaceId: terminal.worktreeId,
        executionHostId: terminal.executionHostId, tabId: terminal.tabId, leafId: terminal.leafId,
        ptyId: terminal.ptyId, incarnationId: terminal.incarnationId,
      },
      kind,
      since,
      fingerprint: `${kind}:${since}`,
      failureStatusAvailable: row?.mainAgent !== undefined,
      label: [row?.agentType ?? agent?.agent, workspace?.repo, workspace?.branch, row?.taskTitle]
        .map(labelPart).filter(Boolean).join(' · '),
    }];
  });
  return { context, agents: resolved };
}

async function jump(services, cycle) {
  const current = await readActiveTerminal(services);
  const { context, agents } = await agentContext(services, true);
  if (!context || agents.length === 0) {
    await services.notify('No connected local agents in this Orca profile.');
    return { status: 'empty' };
  }
  const candidates = agents.filter(agent => Object.hasOwn(priority, agent.kind))
    .sort((a, b) => priority[a.kind] - priority[b.kind] || a.since - b.since ||
      (a.terminalId < b.terminalId ? -1 : a.terminalId > b.terminalId ? 1 : 0));
  cycle.seen = new Map(candidates.filter(agent =>
    cycle.seen.get(agent.terminalId) === agent.fingerprint)
    .map(agent => [agent.terminalId, agent.fingerprint]));
  const focused = candidates.find(agent => agent.terminalId === current.terminalId);
  if (focused) cycle.seen.set(focused.terminalId, focused.fingerprint);
  let target = candidates.find(agent => !cycle.seen.has(agent.terminalId));
  if (!target) {
    cycle.seen.clear();
    target = candidates.find(agent => agent.terminalId !== current.terminalId);
  }
  const failureStatusAvailable = agents.every(agent => agent.failureStatusAvailable);
  if (!target) {
    await services.notify('No other waiting, failed or finished agents.');
    return { status: 'empty', failureStatusAvailable };
  }
  assertSameTerminal(current, await readActiveTerminal(services));
  const { terminal: latest } = await services.cli([
    'terminal', 'show', '--terminal', target.terminalId, '--json',
  ]);
  if (latest?.connected !== true || !latest.ptyId || !latest.incarnationId) {
    throw new Error('Selected agent is no longer connected; retry the jump.');
  }
  assertSameTerminal(target.identity, {
    terminalId: latest.handle, workspaceId: latest.worktreeId,
    executionHostId: latest.executionHostId, tabId: latest.tabId, leafId: latest.leafId,
    ptyId: latest.ptyId, incarnationId: latest.incarnationId,
  });
  const { focus } = await services.cli([
    'terminal', 'switch', '--terminal', target.terminalId, '--json',
  ]);
  if (focus?.handle !== target.terminalId || focus.navigated !== true) {
    throw new Error('Orca could not focus the selected agent.');
  }
  cycle.seen.set(target.terminalId, target.fingerprint);
  await services.notify(`${target.kind}: ${target.label || 'Agent'}`);
  return { status: 'focused', terminalId: target.terminalId, kind: target.kind, failureStatusAvailable };
}

export async function jumpAgent(services) {
  let cycle = cycles.get(services);
  if (!cycle) {
    cycle = { seen: new Map(), pending: Promise.resolve() };
    cycles.set(services, cycle);
  }
  const operation = cycle.pending.then(() => jump(services, cycle));
  cycle.pending = operation.catch(() => {});
  return operation;
}

export async function refreshAgentLabels(services) {
  const { agents } = await agentContext(services);
  const labeled = [];
  for (const agent of agents) {
    if (!agent.label) continue;
    const latest = await services.host('workspace.readContext', {});
    if (!latest?.terminals.some(terminal => terminal.id === agent.terminalId)) {
      throw new Error('Focused workspace changed; retry labeling.');
    }
    await services.cli([
      'terminal', 'set-pane-title', '--terminal', agent.terminalId, '--title', agent.label, '--json',
    ]);
    labeled.push(agent.terminalId);
  }
  return { terminalIds: labeled };
}
