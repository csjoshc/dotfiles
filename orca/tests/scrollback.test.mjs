import assert from 'node:assert/strict';
import * as fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { exportScrollback } from '../plugin/scrollback.mjs';

async function fixture(t) {
  const root = await fs.mkdtemp(path.join(os.tmpdir(), 'orca-export-'));
  t.after(() => fs.rm(root, { recursive: true, force: true }));
  const repo = path.join(root, "repo's path 注意");
  const home = path.join(root, 'home');
  await fs.mkdir(repo);
  await fs.mkdir(home);
  const copied = [];
  const messages = [];
  const calls = [];
  const context = {
    terminalId: 'term-one', workspaceId: 'w1', executionHostId: 'local',
    tabId: 'tab1', leafId: 'leaf1', ptyId: 'pty1', incarnationId: 'inc1',
    cols: 160, viewportRows: 44, cwd: repo, cwdSource: 'pty',
  };
  const capture = { ...context, buffer: {
    lines: ['first', '', '第三', 'fourth', 'last'], wrapped: [false, false, false, false, false],
    retainedRows: 5, returnedRows: 5, startRow: 0, endRowExclusive: 5, bytes: 25,
    complete: true, historyComplete: false, buffer: 'normal',
  } };
  const services = {
    host: async (method, params) => {
      calls.push([method, params]);
      if (method === 'terminal.activeContext') return context;
      if (method === 'terminal.readBuffer') return capture;
      throw new Error(`Unexpected host method: ${method}`);
    },
    cli: () => { throw new Error('CLI tail export is retired'); },
    fs, home,
    gitRoot: async cwd => { assert.equal(cwd, repo); return repo; },
    ensureHandoffIgnored: async root => assert.equal(root, repo),
    copyText: async filename => {
      assert.equal((await fs.stat(filename)).mode & 0o777, 0o600);
      copied.push(filename);
    },
    notify: async message => messages.push(message),
  };
  return { root, repo, home, context, capture, copied, messages, calls, services };
}

test('native retained buffer exports unfinished visible text and only publishes an absolute filename', async t => {
  const s = await fixture(t);
  const result = await exportScrollback(s.services);
  assert.equal(path.dirname(result.path), path.join(s.repo, '.handoff'));
  assert.match(path.basename(result.path), /^scrollback-.+\.txt$/);
  assert.deepEqual(s.copied, [result.path]);
  assert.equal(await fs.readFile(result.path, 'utf8'), 'first\n\n第三\nfourth\nlast');
  assert.equal(result.lines, 5);
  assert.equal(result.complete, true);
  assert.equal(result.historyComplete, false);
  assert.equal(result.bounded, false);
  assert.ok(s.messages.some(message => message.includes('not complete process history')));
  assert.deepEqual(s.calls, [
    ['terminal.activeContext', {}],
    ['terminal.readBuffer', { terminalId: 'term-one', maxLines: 20000, maxBytes: 4194304 }],
  ]);
});

test('exports outside Git to HOME and preserves a colliding file', async t => {
  const s = await fixture(t);
  s.services.gitRoot = async () => null;
  let collision;
  s.services.fs = {
    ...fs,
    open: async (...args) => {
      if (!collision) {
        collision = args[0];
        await fs.writeFile(collision, 'existing handoff');
      }
      return fs.open(...args);
    },
  };
  const result = await exportScrollback(s.services);
  assert.equal(path.dirname(result.path), path.join(s.home, '.handoff'));
  assert.notEqual(result.path, collision);
  assert.equal(await fs.readFile(collision, 'utf8'), 'existing handoff');
  assert.deepEqual(s.copied, [result.path]);
});

test('native capture refusal publishes no clipboard and creates no partial export', async t => {
  const s = await fixture(t);
  const host = s.services.host;
  s.services.host = (method, params) => {
    if (method === 'terminal.readBuffer') throw new Error('alternate screen unavailable');
    return host(method, params);
  };
  await assert.rejects(exportScrollback(s.services), /alternate screen/);
  assert.deepEqual(s.copied, []);
  await assert.rejects(fs.stat(path.join(s.repo, '.handoff')), { code: 'ENOENT' });
});

test('write and close failures remove partial files without publishing a path', async t => {
  for (const failure of ['writeFile', 'close']) {
    const s = await fixture(t);
    s.services.fs = {
      ...fs,
      open: async (...args) => {
        const file = await fs.open(...args);
        return {
          writeFile: async (...values) => {
            await file.writeFile(...values);
            if (failure === 'writeFile') throw new Error('disk full');
          },
          close: async () => {
            await file.close();
            if (failure === 'close') throw new Error('close failed');
          },
        };
      },
    };
    await assert.rejects(exportScrollback(s.services), /finish writing/);
    assert.deepEqual(s.copied, []);
    assert.deepEqual(await fs.readdir(path.join(s.repo, '.handoff')), []);
  }
});

test('does not follow a symlinked handoff directory', async t => {
  const s = await fixture(t);
  await fs.symlink(s.home, path.join(s.repo, '.handoff'));
  await assert.rejects(exportScrollback(s.services), /real directory/);
  assert.deepEqual(s.copied, []);
  assert.deepEqual(await fs.readdir(s.home), []);
});

test('ignore update failure leaves no export and never publishes a clipboard path', async t => {
  const s = await fixture(t);
  s.services.ensureHandoffIgnored = async () => { throw new Error('exclude denied'); };
  await assert.rejects(exportScrollback(s.services), /exclude denied/);
  assert.deepEqual(s.copied, []);
  await assert.rejects(fs.stat(path.join(s.repo, '.handoff')), { code: 'ENOENT' });
});

test('clipboard failure leaves the completed file and reports that publication failed', async t => {
  const s = await fixture(t);
  s.services.copyText = async () => { throw new Error('clipboard denied'); };
  const result = await exportScrollback(s.services);
  assert.equal(result.copied, false);
  assert.equal(await fs.readFile(result.path, 'utf8'), 'first\n\n第三\nfourth\nlast');
  assert.ok(s.messages.some(message => message.includes('clipboard publication failed')));
});

test('identity or cwd races between context and capture fail before resolving a local path', async t => {
  for (const field of ['terminalId', 'workspaceId', 'executionHostId', 'tabId', 'leafId', 'ptyId', 'incarnationId', 'cwd']) {
    const s = await fixture(t);
    s.capture[field] = field === 'cwd' ? '/changed' : 'changed';
    let resolved = false;
    s.services.gitRoot = async () => { resolved = true; return s.repo; };
    await assert.rejects(exportScrollback(s.services), /changed|local terminal/);
    assert.equal(resolved, false);
    assert.deepEqual(s.copied, []);
  }
});

test('unknown or remote cwd cannot fall back to the worktree or be resolved locally', async t => {
  for (const change of [
    { executionHostId: 'ssh:server' }, { executionHostId: undefined },
    { cwd: null, cwdSource: 'unknown' }, { cwd: '/guessed', cwdSource: 'unknown' },
    { cwd: 'relative' },
  ]) {
    const s = await fixture(t);
    Object.assign(s.context, change, { worktreePath: s.repo });
    s.services.gitRoot = () => { throw new Error('must not resolve'); };
    await assert.rejects(exportScrollback(s.services), /local terminal|working directory/);
    assert.equal(s.calls.length, 1);
    assert.deepEqual(s.copied, []);
  }
});

test('exports more than 2000 rows including the unfinished final row and joins soft wraps', async t => {
  const s = await fixture(t);
  const lines = ['start', 'continued', ...Array(2098).fill('row'), 'unfinished>'];
  Object.assign(s.capture.buffer, {
    lines, wrapped: [false, true, ...Array(2099).fill(false)],
    retainedRows: 2101, returnedRows: 2101, startRow: 0, endRowExclusive: 2101, bytes: 8419,
  });
  const result = await exportScrollback(s.services);
  assert.equal(result.lines, 2101);
  assert.equal(await fs.readFile(result.path, 'utf8'), `startcontinued\n${'row\n'.repeat(2098)}unfinished>`);
});

test('bounded native capture discloses retained rows, incomplete history and a partial first line', async t => {
  const s = await fixture(t);
  Object.assign(s.capture.buffer, {
    retainedRows: 22000, startRow: 21995, endRowExclusive: 22000, complete: false,
    wrapped: [true, false, false, false, false],
  });
  const result = await exportScrollback(s.services);
  assert.equal(result.bounded, true);
  assert.equal(result.startsMidLine, true);
  assert.equal(result.complete, false);
  assert.equal(result.historyComplete, false);
  assert.ok(s.messages.some(message => message.includes('5 of 22000 retained rows') && message.includes('mid-line')));
});

test('malformed or oversized native snapshots fail closed before filesystem or clipboard writes', async t => {
  for (const change of [
    { bytes: 24 }, { returnedRows: 4 }, { wrapped: [false] }, { complete: false },
    { historyComplete: true }, { buffer: 'alternate' }, { endRowExclusive: 4 },
    { lines: ['é'.repeat(2100000)], wrapped: [false], bytes: 4200000, returnedRows: 1,
      retainedRows: 1, startRow: 0, endRowExclusive: 1 },
  ]) {
    const s = await fixture(t);
    Object.assign(s.capture.buffer, change);
    await assert.rejects(exportScrollback(s.services), /buffer|bound/);
    assert.deepEqual(s.copied, []);
    await assert.rejects(fs.stat(path.join(s.repo, '.handoff')), { code: 'ENOENT' });
  }
});
