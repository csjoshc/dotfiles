import assert from 'node:assert/strict';
import { EventEmitter, once } from 'node:events';
import { chmod, mkdtemp, mkdir, readFile, readdir, readlink, rename, rm, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import test from 'node:test';
import { setupAppearance, toggleAppearance } from '../plugin/appearance.mjs';

async function nextTheme(events) {
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 6000);
  try {
    return await once(events, 'theme', { signal: controller.signal });
  } finally {
    clearTimeout(timeout);
  }
}

async function fixture(t, { initial, xdg = true, applyTheme, notify } = {}) {
  const home = await mkdtemp(join(tmpdir(), 'orca-appearance-'));
  let appearance;
  t.after(async () => {
    await appearance?.dispose();
    await rm(home, { recursive: true, force: true });
  });
  const state = xdg ? join(home, 'state') : join(home, '.local', 'state');
  const path = join(state, 'dotfiles', 'appearance');
  const applied = [];
  const notices = [];
  const events = new EventEmitter();
  if (initial !== undefined) {
    await mkdir(join(state, 'dotfiles'), { recursive: true });
    await writeFile(path, initial);
  }
  appearance = await setupAppearance({
    applyTheme: applyTheme ?? (async (mode) => {
      applied.push(mode);
      events.emit('theme', mode);
    }),
    notify: notify ?? (async (message) => { notices.push(message); }),
  }, { home, env: xdg ? { XDG_STATE_HOME: state } : {} });
  return { appearance, applied, notices, events, path, home };
}

test('startup reads shared light and defaults an absent state to dark without writing', async (t) => {
  const light = await fixture(t, { initial: 'light\n' });
  assert.deepEqual(light.applied, ['light']);
  assert.equal(await readFile(light.path, 'utf8'), 'light\n');
  const absent = await fixture(t, { xdg: false });
  assert.deepEqual(absent.applied, ['dark']);
  await assert.rejects(readFile(absent.path), { code: 'ENOENT' });
});

test('toggle uses the shared authority, serializes rapid commands and writes the prompt convention', async (t) => {
  const { appearance, applied, path } = await fixture(t);
  assert.equal(await toggleAppearance(appearance), 'light');
  assert.equal(await readFile(path, 'utf8'), 'light\n');
  assert.deepEqual(await Promise.all([
    toggleAppearance(appearance), toggleAppearance(appearance),
  ]), ['dark', 'light']);
  assert.deepEqual(applied, ['dark', 'light', 'dark', 'light']);
  await writeFile(path, 'dark\n');
  assert.equal(await toggleAppearance(appearance), 'light');
  assert.equal(await readFile(path, 'utf8'), 'light\n');
});

test('external creation and atomic replacement propagate without writing back or repeated application', async (t) => {
  const { appearance, applied, events, path } = await fixture(t);
  const light = nextTheme(events);
  await mkdir(join(path, '..'), { recursive: true });
  await writeFile(path, 'light\n');
  assert.deepEqual(await light, ['light']);
  assert.equal(await appearance.sync(), 'light');
  assert.deepEqual(applied, ['dark', 'light']);
  const dark = nextTheme(events);
  await writeFile(`${path}.external`, 'dark');
  await rename(`${path}.external`, path);
  assert.deepEqual(await dark, ['dark']);
  assert.equal(await readFile(path, 'utf8'), 'dark');
});

test('dispose releases only its watcher and refuses commands while another lifecycle still propagates', async (t) => {
  const { appearance, applied, path, home } = await fixture(t, { initial: 'dark\n' });
  const events = new EventEmitter();
  const other = await setupAppearance({
    applyTheme: async (mode) => { events.emit('theme', mode); },
    notify: async () => {},
  }, { home, env: { XDG_STATE_HOME: join(home, 'state') } });
  t.after(() => other.dispose());
  await appearance.dispose();
  await appearance.dispose();
  await assert.rejects(toggleAppearance(appearance), /stopped/);
  const light = nextTheme(events);
  await writeFile(path, 'light\n');
  assert.deepEqual(await light, ['light']);
  assert.deepEqual(applied, ['dark']);
});

test('invalid state never becomes dark or a toggle input, and read failures preserve the applied theme', async (t) => {
  const { appearance, applied, path } = await fixture(t, { initial: 'light\n' });
  for (const invalid of ['', 'invalid\n', 'light\ndark\n', ' light \n']) {
    await writeFile(path, invalid);
    await assert.rejects(appearance.sync(), /only dark or light/);
    await assert.rejects(toggleAppearance(appearance), /only dark or light/);
    assert.equal(await readFile(path, 'utf8'), invalid);
  }
  await rm(path);
  await mkdir(path);
  await assert.rejects(appearance.sync());
  assert.deepEqual(applied, ['light']);
  await rm(path, { recursive: true });
  assert.equal(await appearance.sync(), 'dark');
  assert.deepEqual(applied, ['light', 'dark']);
  const startupApplied = [];
  await assert.rejects(fixture(t, {
    initial: 'invalid',
    applyTheme: async (mode) => { startupApplied.push(mode); },
  }), /only dark or light/);
  assert.deepEqual(startupApplied, []);
});

test('native refusal leaves shared state unchanged and clears staged files', async (t) => {
  const { appearance, path, notices } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      if (mode === 'light') throw new Error('capability denied');
    },
  });
  await assert.rejects(toggleAppearance(appearance), /capability denied/);
  assert.equal(await readFile(path, 'utf8'), 'dark\n');
  assert.deepEqual(await readdir(join(path, '..')), ['appearance']);
  assert.equal(notices.length, 1);
});

test('failed atomic publication restores the native theme and preserves the previous word', async (t) => {
  let directory;
  const applied = [];
  const { appearance, path } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      applied.push(mode);
      if (directory) await chmod(directory, mode === 'light' ? 0o500 : 0o700);
    },
  });
  directory = join(path, '..');
  try {
    await assert.rejects(toggleAppearance(appearance));
  } finally {
    await chmod(directory, 0o700);
  }
  assert.deepEqual(applied, ['dark', 'light', 'dark']);
  assert.equal(await readFile(path, 'utf8'), 'dark\n');
  assert.deepEqual(await readdir(directory), ['appearance']);
});

test('a shared change during native application wins over a stale toggle', async (t) => {
  let externalPath;
  const { appearance, path } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      if (mode === 'light') await writeFile(externalPath, 'light');
    },
  });
  externalPath = path;
  await assert.rejects(toggleAppearance(appearance), /changed during/);
  assert.equal(await readFile(path, 'utf8'), 'light');
  assert.equal(await appearance.sync(), 'light');
});

test('sync catches shared changes made while the native request was in flight', async (t) => {
  let externalPath;
  const applied = [];
  const { appearance, path } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      applied.push(mode);
      if (mode === 'light') await writeFile(externalPath, 'dark\n');
    },
  });
  externalPath = path;
  await writeFile(path, 'light\n');
  assert.equal(await appearance.sync(), 'dark');
  assert.deepEqual(applied, ['dark', 'light', 'dark']);
});

test('dispose drains an active command and cancels queued commands before returning', async (t) => {
  const started = Promise.withResolvers();
  const finish = Promise.withResolvers();
  const { appearance, path } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      if (mode === 'light') {
        started.resolve();
        await finish.promise;
      }
    },
  });
  const active = toggleAppearance(appearance);
  await started.promise;
  const queued = assert.rejects(toggleAppearance(appearance), /stopped/);
  const disposed = appearance.dispose();
  finish.resolve();
  assert.equal(await active, 'light');
  await disposed;
  await queued;
  assert.equal(await readFile(path, 'utf8'), 'light\n');
  await assert.rejects(appearance.sync(), /stopped/);
});

test('notification failure retains the native refusal and leaves the lifecycle usable', async (t) => {
  const { appearance, path } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      if (mode === 'light') throw new Error('native refusal');
    },
    notify: async () => { throw new Error('notification unavailable'); },
  });
  await assert.rejects(toggleAppearance(appearance), (error) => {
    assert.ok(error instanceof AggregateError);
    assert.deepEqual(error.errors.map((item) => item.message), [
      'native refusal', 'notification unavailable',
    ]);
    return true;
  });
  assert.equal(await readFile(path, 'utf8'), 'dark\n');
  assert.equal(await appearance.sync(), 'dark');
});

test('cleanup failure does not hide a failed native rollback', async (t) => {
  let directory;
  const { appearance, path } = await fixture(t, {
    initial: 'dark\n',
    applyTheme: async (mode) => {
      if (!directory) return;
      if (mode === 'light') await chmod(directory, 0o500);
      else throw new Error('native rollback refused');
    },
  });
  directory = join(path, '..');
  try {
    await assert.rejects(toggleAppearance(appearance), (error) => {
      assert.ok(error instanceof AggregateError);
      assert.equal(error.errors[0].code, 'EACCES');
      assert.equal(error.errors[1].message, 'native rollback refused');
      assert.equal(error.errors[2].code, 'EACCES');
      return true;
    });
  } finally {
    await chmod(directory, 0o700);
  }
  assert.equal(await readFile(path, 'utf8'), 'dark\n');
});

test('toggle refuses to replace a shared-state symlink or change its target', async (t) => {
  const { appearance, applied, path, home } = await fixture(t, { initial: 'dark\n' });
  const target = join(home, 'linked-appearance');
  await rename(path, target);
  await symlink(target, path);
  await assert.rejects(toggleAppearance(appearance), /regular file/);
  assert.equal(await readlink(path), target);
  assert.equal(await readFile(target, 'utf8'), 'dark\n');
  assert.deepEqual(applied, ['dark']);
  await rm(target);
  await assert.rejects(toggleAppearance(appearance), /regular file/);
  assert.equal(await readlink(path), target);
  await assert.rejects(readFile(target), { code: 'ENOENT' });
});
