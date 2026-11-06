import { execFile } from 'node:child_process';
import * as fs from 'node:fs/promises';
import { homedir } from 'node:os';
import { dirname, isAbsolute, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createCli } from './runtime.mjs';
import { assertSameTerminal } from './terminal-context.mjs';

export function runProcess(executable, args, {
  input, env = process.env, timeoutMs = 30000, signal, cwd, acceptedExitCodes = [],
} = {}) {
  return new Promise((accept, reject) => {
    const child = execFile(executable, args, {
      env, cwd, timeout: timeoutMs, signal, maxBuffer: 8 * 1024 * 1024,
      encoding: 'utf8', windowsHide: true,
    }, (error, stdout) => {
      if (error && !acceptedExitCodes.includes(error.code)) reject(Object.assign(new Error('Local service failed; no automatic retry was attempted.'), {
        code: error.code,
      }));
      else accept(stdout);
    });
    child.stdin.on('error', () => {});
    child.stdin.end(input);
  });
}

export function createWorkflow({
  script, python = 'python3', env = process.env, signal, run = runProcess,
}) {
  if (!isAbsolute(script)) throw new Error('Workflow bridge requires an absolute script path.');
  return async (operation, payload) => {
    if (!['inspect', 'validate', 'allocate', 'rollback', 'grid'].includes(operation)) {
      throw new Error('Unsupported workflow operation.');
    }
    const input = JSON.stringify({ operation, payload });
    if (Buffer.byteLength(input) > 1024 * 1024) throw new Error('Workflow request exceeds its size limit.');
    const text = await run(python, ['-B', '-I', script], {
      input, env, signal, timeoutMs: 30000, acceptedExitCodes: [1],
    });
    let response;
    try {
      response = JSON.parse(text);
    } catch {
      throw new Error('Workflow bridge returned invalid JSON.');
    }
    if (response?.ok !== true || !Object.hasOwn(response, 'result')) {
      const reasons = {
        unsupported_resume: 'Saved-session cloning is unsupported; start a fresh agent before cloning.',
        stale_ownership: 'Terminal ownership changed; inspect the source before retrying.',
        unsupported_process: 'Foreground process is unsupported; use an idle shell or a supported agent.',
      };
      if (response?.ok === false && typeof response.reason === 'string' &&
          Object.hasOwn(reasons, response.reason)) {
        throw Object.assign(new Error(reasons[response.reason]), { code: response.reason });
      }
      throw new Error('Workflow safety check failed; inspect the source and owned leases before retrying.');
    }
    return response.result;
  };
}

export function createTerminalWorkflow({ workflow, host }) {
  const identity = async terminalId => {
    const owner = await host('terminal.processIdentity', { terminalId });
    if (owner?.terminalId !== terminalId || !Number.isSafeInteger(owner.rootProcessId)
        || owner.rootProcessId <= 0 || owner.executionHostId !== 'local') {
      throw new Error('Authoritative local terminal ownership is unavailable.');
    }
    return owner;
  };
  const same = (expected, actual) => {
    try {
      assertSameTerminal(expected, actual);
      if (expected.rootProcessId === actual.rootProcessId) return;
    } catch {}
    throw new Error('Terminal ownership changed; no automatic retry was attempted.');
  };
  return async (operation, payload) => {
    if (!['inspect', 'validate', 'allocate'].includes(operation)) return workflow(operation, payload);
    const terminalId = operation === 'inspect' ? payload.terminal : payload.proof?.terminal;
    const owner = await identity(terminalId);
    let request;
    if (operation === 'inspect') {
      request = { terminal: terminalId, root_pid: owner.rootProcessId };
    } else {
      const { owner: expected, ...proof } = payload.proof;
      same(expected, owner);
      if (proof.root_pid !== owner.rootProcessId) throw new Error('Terminal root changed.');
      request = { proof };
    }
    const result = await workflow(operation, request);
    try {
      same(owner, await identity(terminalId));
    } catch (error) {
      if (operation === 'allocate') {
        const returned = await workflow('rollback', { receipt: result }).catch(() => null);
        if (returned?.returned !== true) {
          throw new Error('Terminal ownership changed; unused lease retained for review.');
        }
      }
      throw error;
    }
    return operation === 'inspect' ? { ...result, owner } : result;
  };
}

export function createExportServices({
  env = process.env, signal, home = homedir(), run = runProcess, filesystem = fs,
  platform = process.platform,
} = {}) {
  const gitEnv = Object.fromEntries(Object.entries(env).filter(([key]) =>
    !['GIT_DIR', 'GIT_WORK_TREE', 'GIT_COMMON_DIR', 'GIT_INDEX_FILE', 'GIT_OBJECT_DIRECTORY',
      'GIT_ALTERNATE_OBJECT_DIRECTORIES', 'GIT_CEILING_DIRECTORIES'].includes(key)));
  const git = (cwd, args) => run('git', ['-C', cwd, ...args], {
    env: gitEnv, signal, timeoutMs: 5000,
  });
  const absolute = value => {
    if (typeof value !== 'string' || !isAbsolute(value) || /[\0\r\n]/.test(value)) {
      throw new Error('Export requires an absolute local directory.');
    }
    return value;
  };
  return {
    fs: filesystem, home,
    async gitRoot(cwd) {
      absolute(cwd);
      try {
        return absolute((await git(cwd, ['rev-parse', '--show-toplevel'])).replace(/\r?\n$/, ''));
      } catch (error) {
        if (error.code === 128) return null;
        throw error;
      }
    },
    async ensureHandoffIgnored(root) {
      absolute(root);
      let ignored = true;
      try {
        await git(root, ['check-ignore', '-q', '.handoff/probe']);
      } catch (error) {
        if (error.code !== 1) throw error;
        ignored = false;
      }
      const exclude = absolute((await git(root, [
        'rev-parse', '--path-format=absolute', '--git-path', 'info/exclude',
      ])).replace(/\r?\n$/, ''));
      let text = '';
      try {
        if (!(await filesystem.lstat(exclude)).isFile()) throw new Error('Git exclusion must be a regular file.');
        text = await filesystem.readFile(exclude, 'utf8');
      } catch (error) {
        if (error.code !== 'ENOENT') throw error;
      }
      if (!ignored || !text.split(/\r?\n/).some(line => ['.handoff/', '/.handoff/'].includes(line))) {
        await filesystem.mkdir(dirname(exclude), { recursive: true });
        await filesystem.appendFile(exclude, '\n.handoff/\n', { mode: 0o600 });
      }
      await git(root, ['check-ignore', '-q', '.handoff/probe']);
    },
    async copyText(text) {
      if (platform !== 'darwin') throw new Error('Clipboard publication currently requires macOS.');
      if (typeof text !== 'string' || text.includes('\0') || Buffer.byteLength(text) > 1024 * 1024) {
        throw new Error('Invalid clipboard text.');
      }
      await run('/usr/bin/pbcopy', [], { input: text, env, signal, timeoutMs: 5000 });
    },
  };
}

export async function createServices(orca, {
  env = process.env, home = homedir(), signal, run = runProcess,
} = {}) {
  const host = (method, params) => orca.host.call(method, params, { signal });
  const runtime = await host('host.runtimeInfo', {});
  const directories = runtime.xdgDirectories;
  if (!directories || typeof directories !== 'object' || Array.isArray(directories)) {
    throw new Error('Hosting Orca lacks XDG directory metadata; rebuild or update the selected runtime.');
  }
  const serviceEnv = { ...env };
  for (const [field, key] of [
    ['configHome', 'XDG_CONFIG_HOME'], ['cacheHome', 'XDG_CACHE_HOME'],
    ['dataHome', 'XDG_DATA_HOME'], ['stateHome', 'XDG_STATE_HOME'],
  ]) {
    const value = directories[field];
    if (value === null) delete serviceEnv[key];
    else if (typeof value === 'string' && isAbsolute(value) && !/[\0\r\n]/.test(value)) {
      serviceEnv[key] = value;
    } else {
      throw new Error('Hosting Orca returned invalid XDG directory metadata.');
    }
  }
  const source = await fs.realpath(fileURLToPath(import.meta.url));
  const script = resolve(dirname(source), '../workflows.py');
  try {
    await fs.access(script);
  } catch {
    throw new Error('Load this first-party plugin in place with orca plugin dev load <absolute-dotfiles>/orca/plugin; copied plugin install layouts lack the shared policy.');
  }
  return Object.freeze({
    env: serviceEnv, home, host,
    cli: createCli({
      executable: runtime.executablePath, entrypoint: runtime.cliEntrypoint,
      userDataPath: runtime.userDataPath, packaged: runtime.packaged, environment: serviceEnv, signal,
    }),
    workflow: createTerminalWorkflow({
      host, workflow: createWorkflow({ script, env: serviceEnv, signal, run }),
    }),
    ...createExportServices({ env: serviceEnv, home, signal, run }),
    notify: message => host('notifications.show', {
      title: 'Dotfiles', body: String(message).replace(/[\p{Cc}\p{Cf}]/gu, ' ').slice(0, 1000),
    }),
    async applyTheme(theme) {
      if (!['light', 'dark'].includes(theme)) throw new Error('Invalid appearance mode.');
      const result = await host('appearance.setTheme', { theme });
      if (result?.applied !== true) throw new Error('Native appearance was not applied.');
    },
  });
}
