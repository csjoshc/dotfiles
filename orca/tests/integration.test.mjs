import assert from 'node:assert/strict';
import * as fs from 'node:fs/promises';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { startPlugin } from '../plugin/main.mjs';

async function fixture(t, overrides = {}) {
  const home = await mkdtemp(join(tmpdir(), 'orca-integration-'));
  t.after(() => rm(home, { recursive: true, force: true }));
  const commands = new Map();
  const events = new Map();
  const calls = [];
  const context = {
    terminalId: 'term-a', workspaceId: 'work-a', executionHostId: 'local',
    tabId: 'tab-a', leafId: 'leaf-a', ptyId: 'pty-a', incarnationId: 'instance-a',
    cols: 160, viewportRows: 44, cwd: home, cwdSource: 'pty',
  };
  const sdk = {
    api: { major: 1, minor: 4 },
    host: {
      has: () => true,
      async call(method, params) {
        calls.push([method, params]);
        if (method === 'host.runtimeInfo') return {
          executablePath: process.execPath, cliEntrypoint: '/selected/cli.js',
          userDataPath: '/selected/profile', packaged: false, appVersion: '1.4.248',
          xdgDirectories: { configHome: null, cacheHome: null, dataHome: null, stateHome: null },
        };
        if (method === 'workspace.readContext') return { branch: 'main', terminals: [{ id: 'term-a' }] };
        if (method === 'terminal.activeContext') return { ...context };
        return { applied: true, ran: true, opened: true, ok: true };
      },
    },
    commands: { register(id, fn) {
      commands.set(id, fn);
      return { dispose: () => commands.delete(id) };
    } },
    events: { on(id, fn) {
      events.set(id, fn);
      return { dispose: () => events.delete(id) };
    } },
  };
  const serviceCalls = [];
  const services = {
    home, fs, env: { XDG_STATE_HOME: join(home, 'state') },
    gitRoot: async () => null,
    copyText: async () => {},
    host: (...args) => sdk.host.call(...args),
    notify: async text => serviceCalls.push(['notify', text]),
    applyTheme: async theme => sdk.host.call('appearance.setTheme', { theme }),
    cli: async args => {
      serviceCalls.push(['cli', args]);
      if (args[1] === 'show') return { terminal: {
        handle: 'term-a', tabId: 'tab-a', executionHostId: 'local',
        worktreeId: 'work-a', leafId: 'leaf-a', ptyId: 'pty-a',
        connected: true, writable: true, incarnationId: 'instance-a',
      } };
      if (args[1] === 'split') return { split: { handle: 'term-b' } };
      throw new Error('Unexpected CLI call');
    },
    workflow: async (operation, payload) => {
      serviceCalls.push([operation, payload]);
      if (operation === 'inspect') return {
        terminal: 'term-a', kind: 'shell', shell_command: 'zsh -l', owner: { ...context },
      };
      if (operation === 'validate') return { matches: true };
      throw new Error('Unexpected workflow operation');
    },
    ...overrides,
  };
  return { sdk, services, commands, events, calls, serviceCalls, home, context };
}

test('public command registration clones through policy and delegates native controls', async t => {
  const f = await fixture(t);
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  assert.equal((await f.commands.get('cloneRight')()).status, 'created');
  assert.deepEqual(f.serviceCalls.find(row => row[0] === 'validate')[1], {
    proof: { terminal: 'term-a', kind: 'shell', shell_command: 'zsh -l', owner: f.context },
  });
  assert.deepEqual(f.serviceCalls.find(row => row[0] === 'cli' && row[1][1] === 'split')[1],
    ['terminal', 'split', '--terminal', 'term-a', '--direction', 'horizontal', '--command', 'zsh -l', '--json']);
  assert.equal(await f.commands.get('focusLeft')(), undefined);
  assert.equal(await f.commands.get('help')(), undefined);
  assert.equal(await f.commands.get('fullscreen')(), undefined);
  assert.ok(f.calls.some(([method, params]) => method === 'terminal.control' && params.action === 'focusLeft'));
  assert.ok(f.calls.some(([method]) => method === 'settings.openShortcuts'));
  assert.ok(f.calls.some(([method]) => method === 'window.toggleFullscreen'));
  await f.commands.get('appearance')();
  assert.equal(await readFile(join(f.home, 'state/dotfiles/appearance'), 'utf8'), 'light\n');
  assert.ok(f.calls.some(([method, params]) => method === 'statusBar.update' && params.text === 'Appearance: light'));
  await plugin.dispose();
  assert.equal(f.commands.size, 0);
  assert.equal(f.events.size, 0);
});

test('incompatible host refuses before constructing services or applying appearance', async t => {
  const f = await fixture(t);
  f.sdk.api.minor = 3;
  await assert.rejects(startPlugin(f.sdk, { services: f.services }), /API 1.4/);
  assert.equal(f.commands.size, 0);
  assert.equal(f.calls.some(([method]) => method === 'appearance.setTheme'), false);
  f.sdk.api.minor = 4;
  f.sdk.host.has = method => method !== 'terminal.control';
  await assert.rejects(startPlugin(f.sdk, { services: f.services }), /terminal.control/);
  delete f.sdk.host.has;
  await assert.rejects(startPlugin(f.sdk, { services: f.services }), /API 1.4/);
});

test('fan-out uses native geometry and verifies the observed source before splitting', async t => {
  const f = await fixture(t);
  f.context.cols = 200;
  f.context.viewportRows = 24;
  const original = f.services.workflow;
  f.services.workflow = async (operation, payload) => {
    if (operation === 'grid') {
      assert.deepEqual(payload, { cols: 200, viewportRows: 24 });
      return { columns: 2, rows: 1 };
    }
    return original(operation, payload);
  };
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  assert.deepEqual(await f.commands.get('fanOut')(), {
    status: 'created', terminals: ['term-b'], conversation: 'none',
  });
  assert.equal(f.commands.has('close'), false);
});

test('fan-out refuses a changed terminal incarnation before inspection or mutation', async t => {
  const f = await fixture(t);
  f.context.incarnationId = 'old-instance';
  f.services.workflow = async operation => {
    if (operation === 'grid') return { columns: 2, rows: 1 };
    assert.fail('must refuse before process inspection');
  };
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  await assert.rejects(f.commands.get('fanOut')(), /changed/);
  assert.equal(f.serviceCalls.some(([kind, args]) => kind === 'cli' && args[1] === 'split'), false);
});

test('handoff command saves over 2000 native rows with unfinished text and publishes after close', async t => {
  const f = await fixture(t);
  const original = f.services.host;
  f.services.host = async (method, params) => {
    if (method === 'terminal.readBuffer') {
      assert.deepEqual(params, { terminalId: 'term-a', maxLines: 20000, maxBytes: 4194304 });
      return { ...f.context, buffer: {
        lines: [...Array(2100).fill('row'), 'prompt>'], wrapped: Array(2101).fill(false),
        retainedRows: 2101, returnedRows: 2101, startRow: 0, endRowExclusive: 2101,
        bytes: 8407, complete: true, historyComplete: false, buffer: 'normal',
      } };
    }
    return original(method, params);
  };
  let closed = false;
  f.services.fs = { ...fs, open: async (...args) => {
    const file = await fs.open(...args);
    return {
      writeFile: (...values) => file.writeFile(...values),
      close: async () => { await file.close(); closed = true; },
    };
  } };
  f.services.copyText = async filename => {
    assert.equal(closed, true);
    assert.equal(await readFile(filename, 'utf8'), `${'row\n'.repeat(2100)}prompt>`);
  };
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  const result = await f.commands.get('saveHandoff')();
  assert.equal(result.lines, 2101);
  assert.equal(result.copied, true);
  assert.equal(result.historyComplete, false);
  assert.equal(f.serviceCalls.some(([kind]) => kind === 'cli'), false);
});

test('handoff command refuses a changed workspace without resolving paths or touching clipboard', async t => {
  const f = await fixture(t);
  const original = f.services.host;
  f.services.host = async (method, params) => method === 'terminal.readBuffer'
    ? { ...f.context, workspaceId: 'different-workspace' } : original(method, params);
  f.services.gitRoot = () => assert.fail('must not resolve a raced path');
  f.services.copyText = () => assert.fail('must not publish a raced capture');
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  await assert.rejects(f.commands.get('saveHandoff')(), /identity changed/);
  await assert.rejects(fs.stat(join(f.home, '.handoff')), { code: 'ENOENT' });
});

test('concurrent clones share the workflow exclusion and disposal waits for the command', async t => {
  let release;
  const pending = new Promise(resolve => { release = resolve; });
  const f = await fixture(t);
  const original = f.services.cli;
  let splitting;
  const entered = new Promise(resolve => { splitting = resolve; });
  f.services.cli = async args => {
    if (args[1] === 'split') {
      splitting();
      await pending;
    }
    return original(args);
  };
  const plugin = await startPlugin(f.sdk, { services: f.services });
  const first = f.commands.get('cloneRight')();
  await entered;
  await assert.rejects(f.commands.get('cloneDown')(), /already running/);
  let disposed = false;
  const stopping = plugin.dispose().then(() => { disposed = true; });
  await new Promise(resolve => setImmediate(resolve));
  assert.equal(disposed, false);
  release();
  await first;
  await stopping;
  assert.equal(disposed, true);
});

test('manifest commands are real registered handlers and retain native close ownership', async t => {
  const manifest = JSON.parse(await readFile(new URL('../plugin/orca-plugin.json', import.meta.url)));
  const bindings = JSON.parse(await readFile(new URL('../keybindings.json', import.meta.url)));
  const f = await fixture(t);
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  assert.deepEqual([...f.commands.keys()].sort(), manifest.contributes.commands.map(row => row.id).sort());
  assert.equal(manifest.execution, 'trusted-worker');
  assert.equal(manifest.contributes.statusBarItems[0].command, 'appearance');
  assert.equal(manifest.contributes.keybindings.some(row => row.key === 'Mod+W'), false);
  assert.equal(manifest.contributes.keybindings.some(row => row.command === 'gracefulClose'), false);
  assert.equal(Object.hasOwn(bindings.platforms.darwin, 'terminal.close'), false);
  assert.deepEqual(bindings.platforms.darwin['tab.nextAllTypes'], ['Mod+ArrowRight']);
  assert.deepEqual(bindings.platforms.darwin['workspace.selectByIndex'], ['Ctrl+1']);
  for (const displaced of [
    'voice.dictation', 'sidebar.explorer.toggle', 'sidebar.sourceControl.toggle',
    'editor.addReviewNote', 'tab.reopenClosed', 'sidebar.left.toggle',
    'worktree.history.back', 'worktree.history.forward', 'tab.newBrowser', 'worktree.palette', 'zoom.reset',
  ]) assert.deepEqual(bindings.platforms.darwin[displaced], []);
});

test('native control refusal propagates without selecting another terminal or faking focus', async t => {
  const f = await fixture(t);
  const original = f.services.host;
  f.services.host = (method, params) => {
    if (method === 'terminal.control') throw new Error('A focused terminal textarea is required.');
    return original(method, params);
  };
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  await assert.rejects(f.commands.get('broadcast')(), /focused terminal textarea/);
  assert.equal(f.serviceCalls.length, 0);
});

test('workspace label refresh ignores its own title events and unsubscribes on stop', async t => {
  const f = await fixture(t);
  const original = f.services.host;
  f.services.host = async (method, params) => {
    if (method === 'agents.list') return { agents: [{
      terminalId: 'term-a', agent: 'codex', state: 'waiting', stateStartedAt: 1,
    }] };
    return original(method, params);
  };
  const cliCalls = [];
  f.services.cli = async args => {
    cliCalls.push(args);
    if (args[0] === 'worktree') return { worktrees: [{
      worktreeId: 'work-a', repo: 'repo', branch: 'main', agents: [],
    }] };
    if (args[1] === 'list') return { terminals: [{
      handle: 'term-a', connected: true, executionHostId: 'local',
      worktreeId: 'work-a', tabId: 'tab-a', leafId: 'leaf-a',
    }] };
    return {};
  };
  const plugin = await startPlugin(f.sdk, { services: f.services });
  t.after(() => plugin.dispose());
  const changed = f.events.get('workspace.changed');
  await changed({ context: { branch: 'main', terminals: [{ id: 'term-a' }] } });
  assert.deepEqual(cliCalls.find(args => args[1] === 'set-pane-title'), [
    'terminal', 'set-pane-title', '--terminal', 'term-a', '--title', 'codex · repo · main', '--json',
  ]);
  await changed({ context: { branch: 'main', terminals: [{ id: 'term-a', title: 'codex · repo · main' }] } });
  assert.equal(cliCalls.filter(args => args[1] === 'set-pane-title').length, 1);
  await plugin.dispose();
  assert.equal(f.events.size, 0);
});
