import assert from 'node:assert/strict';
import { copyFile, mkdir, mkdtemp, readFile, realpath, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { pathToFileURL } from 'node:url';
import { createExportServices, createServices, createWorkflow, createTerminalWorkflow, runProcess } from '../plugin/services.mjs';

test('owned workflow pins the native root and returns unused allocation after incarnation replacement', async () => {
  const owner = {
    terminalId: 'term_source', workspaceId: 'wt', executionHostId: 'local',
    tabId: 'tab', leafId: 'leaf', ptyId: 'pty', incarnationId: 'inc', rootProcessId: 42,
  };
  let current = owner;
  const calls = [];
  const workflow = createTerminalWorkflow({
    host: async (method, params) => {
      assert.equal(method, 'terminal.processIdentity');
      assert.deepEqual(params, { terminalId: 'term_source' });
      return current;
    },
    workflow: async (operation, payload) => {
      calls.push([operation, payload]);
      if (operation === 'inspect') return { terminal: 'term_source', root_pid: 42, kind: 'shell' };
      if (operation === 'allocate') {
        current = { ...owner, incarnationId: 'replaced' };
        return { lease: '/owned/unused', lease_id: 'lease' };
      }
      if (operation === 'rollback') return { returned: true };
      throw new Error('Unexpected bridge call');
    },
  });
  const proof = await workflow('inspect', { terminal: 'term_source' });
  assert.deepEqual(calls[0], ['inspect', { terminal: 'term_source', root_pid: 42 }]);
  assert.deepEqual(proof.owner, owner);
  await assert.rejects(workflow('allocate', { proof }), /ownership changed/);
  assert.deepEqual(calls.at(-1), ['rollback', { receipt: { lease: '/owned/unused', lease_id: 'lease' } }]);
  const count = calls.length;
  await assert.rejects(workflow('validate', { proof }), /ownership changed/);
  assert.equal(calls.length, count);
});

test('workflow bridge sends sensitive payload only on stdin and refuses unknown operations', async () => {
  const calls = [];
  const workflow = createWorkflow({
    script: '/source with spaces/orca/workflows.py',
    run: async (...args) => {
      calls.push(args);
      return '{"ok":true,"result":{"matches":true}}';
    },
  });
  assert.deepEqual(await workflow('validate', { proof: { argv: ['synthetic-private'] } }), { matches: true });
  assert.deepEqual(calls[0].slice(0, 2), ['python3', ['-B', '-I', '/source with spaces/orca/workflows.py']]);
  assert.deepEqual(JSON.parse(calls[0][2].input), {
    operation: 'validate', payload: { proof: { argv: ['synthetic-private'] } },
  });
  await assert.rejects(workflow('exec', {}), /Unsupported/);
  assert.equal(calls.length, 1);
});

test('real stdin bridge dispatches grid and bounds requests without printing payloads', async () => {
  const workflow = createWorkflow({ script: new URL('../workflows.py', import.meta.url).pathname });
  assert.deepEqual(await workflow('grid', { cols: 160, viewportRows: 44 }), { columns: 2, rows: 2 });
  await assert.rejects(workflow('validate', { proof: { argv: ['private'] } }), /Workflow safety check failed/);
  await assert.rejects(workflow('validate', { proof: 'x'.repeat(1024 * 1024) }), /size limit/);
});

test('Git export policy uses local exclude only and never writes Git configuration', async t => {
  const directory = await mkdtemp(join(tmpdir(), 'orca-git-services-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const root = join(directory, 'repo 文 with space ');
  await mkdir(root);
  const env = { ...process.env, GIT_CONFIG_NOSYSTEM: '1', GIT_CONFIG_GLOBAL: '/dev/null' };
  await runProcess('git', ['init', '--quiet', root], { env });
  const config = join(root, '.git/config');
  const before = await readFile(config, 'utf8');
  const calls = [];
  const services = createExportServices({
    env,
    run: (...args) => {
      calls.push(args);
      return runProcess(...args);
    },
  });
  assert.equal(await services.gitRoot(root), await realpath(root));
  await services.ensureHandoffIgnored(root);
  await services.ensureHandoffIgnored(root);
  assert.equal((await readFile(join(root, '.git/info/exclude'), 'utf8')).match(/\.handoff\//g).length, 1);
  assert.equal(await readFile(config, 'utf8'), before);
  assert.equal(calls.some(([, args]) => args.includes('config')), false);
});

test('clipboard service uses absolute pbcopy with literal stdin and never runs it in tests', async () => {
  const calls = [];
  const services = createExportServices({
    platform: 'darwin', run: async (...args) => { calls.push(args); return ''; },
  });
  await services.copyText('/tmp/a b/文;$(exit).txt');
  assert.deepEqual(calls[0].slice(0, 2), ['/usr/bin/pbcopy', []]);
  assert.equal(calls[0][2].input, '/tmp/a b/文;$(exit).txt');
  await assert.rejects(createExportServices({ platform: 'linux' }).copyText('text'), /macOS/);
});

test('process errors discard stderr and argv rather than exposing proofs', async t => {
  const root = await mkdtemp(join(tmpdir(), 'orca-process-services-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const script = join(root, 'fail.mjs');
  await writeFile(script, 'process.stderr.write("private-proof"); process.exitCode = 7;\n');
  await assert.rejects(runProcess(process.execPath, [script, 'private-argv']), error => {
    assert.equal(error.code, 7);
    assert.equal(error.message, 'Local service failed; no automatic retry was attempted.');
    assert.equal(error.stderr, undefined);
    return true;
  });
});

test('workflow refusals expose only fixed allowlisted reasons', async () => {
  for (const [reason, message] of [
    ['unsupported_resume', /Saved-session cloning is unsupported/],
    ['stale_ownership', /Terminal ownership changed/],
    ['unsupported_process', /Foreground process is unsupported/],
    ['private-argv', /Workflow safety check failed/],
    ['__proto__', /Workflow safety check failed/],
  ]) {
    const workflow = createWorkflow({
      script: '/source/workflows.py',
      run: async () => JSON.stringify({ ok: false, reason, error: 'private-proof' }),
    });
    await assert.rejects(workflow('allocate', { proof: {} }), error => {
      assert.match(error.message, message);
      assert.equal(error.message.includes('private'), false);
      return true;
    });
  }
});

test('real workflow bridge preserves bounded refusal JSON on exit one', async t => {
  const root = await mkdtemp(join(tmpdir(), 'orca-refusal-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const script = join(root, 'refusal.py');
  await writeFile(script, 'import sys\nprint(\'{"ok":false,"reason":"unsupported_resume","error":"private"}\')\n'
    + 'sys.stderr.write("private traceback")\nsys.exit(1)\n');
  await assert.rejects(createWorkflow({ script })('allocate', {}), /Saved-session cloning is unsupported/);
});

test('service construction uses the hosting runtime identity and source workflow bridge', async t => {
  const home = await mkdtemp(join(tmpdir(), 'orca-service-identity-'));
  t.after(() => rm(home, { recursive: true, force: true }));
  const cli = join(home, 'native-cli.mjs');
  await writeFile(cli, `console.log(JSON.stringify({ok:true,result:{
    profile:process.env.ORCA_USER_DATA_PATH,executable:process.env.ORCA_APP_EXECUTABLE,
    source:process.env.ORCA_APP_EXECUTABLE_NEEDS_APP_ROOT,
    ambient:process.env.ORCA_DEV_USER_DATA_PATH ?? null,
    config:process.env.XDG_CONFIG_HOME,cache:process.env.XDG_CACHE_HOME,
    data:process.env.XDG_DATA_HOME,state:process.env.XDG_STATE_HOME
  }}));`);
  const calls = [];
  const sdk = { host: { call: async (method, params) => {
    calls.push([method, params]);
    if (method === 'host.runtimeInfo') return {
      executablePath: process.execPath, cliEntrypoint: cli,
      userDataPath: join(home, 'selected-profile'), packaged: false, appVersion: '1.4.248',
      xdgDirectories: {
        configHome: join(home, 'config'), cacheHome: join(home, 'cache'),
        dataHome: join(home, 'data'), stateHome: join(home, 'custom-state'),
      },
    };
    if (method === 'appearance.setTheme') return { applied: true };
    throw new Error('Unexpected host method');
  } } };
  const services = await createServices(sdk, {
    home, env: { ...process.env, ORCA_DEV_USER_DATA_PATH: '/unrelated-profile' },
  });
  assert.deepEqual(await services.cli(['status']), {
    profile: join(home, 'selected-profile'), executable: process.execPath, source: '1', ambient: null,
    config: join(home, 'config'), cache: join(home, 'cache'),
    data: join(home, 'data'), state: join(home, 'custom-state'),
  });
  assert.deepEqual(await services.workflow('grid', { cols: 160, viewportRows: 44 }), { columns: 2, rows: 2 });
  await services.applyTheme('light');
  await assert.rejects(services.applyTheme('system'), /Invalid appearance/);
  assert.deepEqual(calls, [['host.runtimeInfo', {}], ['appearance.setTheme', { theme: 'light' }]]);
});

test('service subprocess is cancelled on lifecycle abort without retry or payload disclosure', async () => {
  const lifetime = new AbortController();
  const pending = runProcess(process.execPath, ['-e', 'setTimeout(() => {}, 10000)'], {
    signal: lifetime.signal,
  });
  lifetime.abort();
  await assert.rejects(pending, {
    code: 'ABORT_ERR', message: 'Local service failed; no automatic retry was attempted.',
  });
});

test('copied plugin layout refuses with the public in-place dev-load remedy', async t => {
  const root = await mkdtemp(join(tmpdir(), 'orca-relocated-plugin-'));
  t.after(() => rm(root, { recursive: true, force: true }));
  const plugin = join(root, 'plugin');
  await mkdir(plugin);
  for (const name of ['runtime.mjs', 'services.mjs', 'terminal-context.mjs']) {
    await copyFile(new URL(`../plugin/${name}`, import.meta.url), join(plugin, name));
  }
  const relocated = await import(pathToFileURL(join(plugin, 'services.mjs')));
  const sdk = { host: { call: async () => ({
    executablePath: process.execPath, cliEntrypoint: join(root, 'cli.mjs'),
    userDataPath: join(root, 'profile'), packaged: true, appVersion: '1.4.248',
    xdgDirectories: { configHome: null, cacheHome: null, dataHome: null, stateHome: null },
  }) } };
  await assert.rejects(relocated.createServices(sdk), /orca plugin dev load <absolute-dotfiles>\/orca\/plugin/);
});

for (const customState of [true, false]) {
  test(`source entry uses hosting-app ${customState ? 'custom state' : 'HOME defaults'} with real services`, async t => {
    const home = await mkdtemp(join(tmpdir(), 'orca-source-entry-'));
    t.after(() => rm(home, { recursive: true, force: true }));
    const entry = new URL('../plugin/main.mjs', import.meta.url).href;
    const input = `
    import activate, { deactivate } from ${JSON.stringify(entry)};
    const commands = new Map();
    const events = new Map();
    let theme;
    const orca = {
      api: { major: 1, minor: 4 },
      host: { has: () => true, call: async (method, params) => {
        if (method === 'host.runtimeInfo') return {
          executablePath: process.execPath, cliEntrypoint: process.env.HOME + '/cli.mjs',
          userDataPath: process.env.HOME + '/profile', packaged: false, appVersion: '1.4.248',
          xdgDirectories: {
            configHome: null, cacheHome: null, dataHome: null,
            stateHome: ${customState ? "process.env.HOME + '/custom-state'" : 'null'}
          }
        };
        if (method === 'appearance.setTheme') { theme = params.theme; return { applied: true }; }
        if (method === 'statusBar.update') return { ok: true };
        if (method === 'terminal.control') return { ran: true };
        throw new Error('Unexpected host call');
      } },
      commands: { register(id, handler) {
        commands.set(id, handler); return { dispose: () => commands.delete(id) };
      } },
      events: { on(id, handler) {
        events.set(id, handler); return { dispose: () => events.delete(id) };
      } }
    };
    await activate(orca);
    const count = commands.size;
    const silent = await commands.get('focusLeft')() === undefined;
    await commands.get('appearance')();
    await deactivate();
    console.log(JSON.stringify({ count, silent, theme, commands: commands.size, events: events.size }));
    `;
    const text = await runProcess(process.execPath, ['--input-type=module'], {
      input, env: {
        HOME: home, ...(customState ? {} : { XDG_STATE_HOME: join(home, 'worker-state') }),
      },
    });
    assert.deepEqual(JSON.parse(text), { count: 27, silent: true, theme: 'light', commands: 0, events: 0 });
    assert.equal(await readFile(join(home,
      customState ? 'custom-state/dotfiles/appearance' : '.local/state/dotfiles/appearance',
    ), 'utf8'), 'light\n');
    await assert.rejects(readFile(join(home,
      customState ? '.local/state/dotfiles/appearance' : 'worker-state/dotfiles/appearance',
    )), { code: 'ENOENT' });
  });
}

test('workflow and Git services receive only the explicit hosting XDG directories without mutating worker env', async () => {
  const env = {
    HOME: '/worker/home', PATH: '/worker/bin', GIT_DIR: '/wrong/git',
    XDG_CONFIG_HOME: '/worker/config', XDG_CACHE_HOME: '/worker/cache',
    XDG_DATA_HOME: '/worker/data', XDG_STATE_HOME: '/worker/state',
  };
  const original = { ...env };
  const processes = [];
  const sdk = { host: { call: async () => ({
    executablePath: process.execPath, cliEntrypoint: '/hosting/cli.mjs',
    userDataPath: '/hosting/profile', packaged: true, appVersion: '1.4.250',
    xdgDirectories: {
      configHome: '/hosting/config', cacheHome: '/hosting/cache',
      dataHome: '/hosting/data', stateHome: '/hosting/state',
      ORCA_AUTH_TOKEN: 'synthetic-secret', NODE_OPTIONS: '--not-a-directory',
    },
  }) } };
  const services = await createServices(sdk, {
    env, home: '/worker/home',
    run: async (executable, args, options) => {
      processes.push({ executable, env: options.env });
      return executable === 'git' ? '/repo\n' : '{"ok":true,"result":{"columns":2,"rows":2}}';
    },
  });
  await services.workflow('grid', { cols: 160, viewportRows: 44 });
  await services.gitRoot('/repo');
  const expected = {
    HOME: '/worker/home', PATH: '/worker/bin',
    XDG_CONFIG_HOME: '/hosting/config', XDG_CACHE_HOME: '/hosting/cache',
    XDG_DATA_HOME: '/hosting/data', XDG_STATE_HOME: '/hosting/state',
  };
  assert.deepEqual(processes, [
    { executable: 'python3', env: { ...expected, GIT_DIR: '/wrong/git' } },
    { executable: 'git', env: expected },
  ]);
  assert.deepEqual(services.env, { ...expected, GIT_DIR: '/wrong/git' });
  assert.deepEqual(env, original);
});

test('services refuse missing or invalid host XDG metadata rather than guessing worker paths', async () => {
  for (const xdgDirectories of [
    undefined, null, [], {},
    { configHome: null, cacheHome: null, dataHome: null, stateHome: 'relative/state' },
    { configHome: null, cacheHome: null, dataHome: null, stateHome: '/bad\nstate' },
  ]) {
    const sdk = { host: { call: async () => ({ xdgDirectories }) } };
    await assert.rejects(createServices(sdk, { env: {}, home: '/isolated' }), /XDG directory metadata/);
  }
});
