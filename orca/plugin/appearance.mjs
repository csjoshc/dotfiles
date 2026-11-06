import { randomUUID } from 'node:crypto';
import { unwatchFile, watchFile } from 'node:fs';
import { lstat, mkdir, open, readFile, rename, rm } from 'node:fs/promises';
import { homedir } from 'node:os';
import { dirname, join } from 'node:path';

async function readAppearance(path, forWrite = false) {
  let text;
  try {
    if (forWrite && !(await lstat(path)).isFile()) {
      throw new Error('Shared appearance must be a regular file to toggle.');
    }
    text = await readFile(path, 'utf8');
  } catch (error) {
    if (error.code === 'ENOENT') return { mode: 'dark', text: null };
    throw error;
  }
  if (!/^(dark|light)\n?$/.test(text)) {
    throw new Error('Shared appearance must contain only dark or light.');
  }
  return { mode: text.trim(), text };
}

export async function setupAppearance(
  { applyTheme, notify },
  { env = process.env, home = homedir() } = {},
) {
  const path = join(env.XDG_STATE_HOME || join(home, '.local', 'state'), 'dotfiles', 'appearance');
  let applied;
  let stopped = false;
  let queue = Promise.resolve();
  let watching = false;
  let changedAgain = false;

  function run(operation) {
    const next = queue.then(async () => {
      if (stopped) throw new Error('Appearance lifecycle is stopped.');
      try {
        return await operation();
      } catch (error) {
        try {
          await notify('Appearance update failed; check the shared state and native theme service.');
        } catch (notificationError) {
          throw new AggregateError([error, notificationError], 'Appearance update and notification failed.');
        }
        throw error;
      }
    });
    queue = next.catch(() => {});
    return next;
  }

  async function apply(mode) {
    if (mode !== applied) {
      await applyTheme(mode);
      applied = mode;
    }
    return mode;
  }

  const appearance = {
    async sync() {
      return run(async () => {
        for (let attempt = 0; attempt < 3; attempt += 1) {
          const state = await readAppearance(path);
          await apply(state.mode);
          if ((await readAppearance(path)).text === state.text) return state.mode;
        }
        throw new Error('Shared appearance kept changing during synchronization.');
      });
    },
    async toggle() {
      return run(async () => {
        const previous = await readAppearance(path, true);
        let rollbackMode = applied;
        const mode = previous.mode === 'dark' ? 'light' : 'dark';
        await mkdir(dirname(path), { recursive: true });
        const temporary = `${path}.${randomUUID()}.tmp`;
        const errors = [];
        let handle;
        let ownsTemporary = false;
        try {
          handle = await open(temporary, 'wx', 0o600);
          ownsTemporary = true;
          await handle.writeFile(`${mode}\n`);
          await handle.close();
          handle = undefined;
          await apply(mode);
          const latest = await readAppearance(path, true);
          if (latest.text !== previous.text) {
            rollbackMode = latest.mode;
            throw new Error('Shared appearance changed during the toggle; try again.');
          }
          await rename(temporary, path);
          ownsTemporary = false;
        } catch (error) {
          errors.push(error);
          try {
            await apply(rollbackMode);
          } catch (rollbackError) {
            errors.push(rollbackError);
          }
        } finally {
          if (handle) {
            try {
              await handle.close();
            } catch (closeError) {
              errors.push(closeError);
            }
          }
          if (ownsTemporary) {
            try {
              await rm(temporary, { force: true });
            } catch (cleanupError) {
              errors.push(cleanupError);
            }
          }
        }
        if (errors.length === 1) throw errors[0];
        if (errors.length > 1) throw new AggregateError(errors, 'Appearance update recovery failed.');
        return mode;
      });
    },
    async dispose() {
      stopped = true;
      unwatchFile(path, changed);
      await queue;
    },
  };

  function changed() {
    if (stopped) return;
    if (watching) {
      changedAgain = true;
      return;
    }
    watching = true;
    changedAgain = false;
    appearance.sync().catch(() => {}).finally(() => {
      watching = false;
      if (changedAgain) changed();
    });
  }

  watchFile(path, { interval: 2000, persistent: false }, changed);
  try {
    await appearance.sync();
  } catch (error) {
    await appearance.dispose();
    throw error;
  }
  return appearance;
}

export async function toggleAppearance(appearance) {
  return appearance.toggle();
}
