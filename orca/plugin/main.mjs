import { setupAppearance } from './appearance.mjs';
import { jumpAgent, refreshAgentLabels } from './attention.mjs';
import { createServices } from './services.mjs';
import { exportScrollback } from './scrollback.mjs';
import { readActiveTerminal } from './terminal-context.mjs';
import { clonePane, closePane, fanOut, idleCleanup } from './workflows.mjs';

const controls = {
  broadcast: 'broadcastToggle',
  focusLeft: 'focusLeft', focusRight: 'focusRight', focusUp: 'focusUp', focusDown: 'focusDown',
  resizeLeft: 'resizeLeft', resizeRight: 'resizeRight', resizeUp: 'resizeUp', resizeDown: 'resizeDown',
  paneToTab: 'movePaneToTab', pickPane: 'pickPane',
  tabMoveLeft: 'tabMoveLeft', tabMoveRight: 'tabMoveRight',
  terminalFontIncrease: 'fontIncrease', terminalFontDecrease: 'fontDecrease', terminalFontReset: 'fontReset',
};
const required = [
  'host.runtimeInfo', 'workspace.readContext', 'agents.list', 'notifications.show',
  'appearance.setTheme', 'settings.openShortcuts', 'window.toggleFullscreen',
  'terminal.control', 'statusBar.update',
  'terminal.activeContext', 'terminal.readBuffer', 'terminal.processIdentity',
];

async function checkCompatibility(orca) {
  const has = method => typeof orca.host?.has === 'function' && orca.host.has(method);
  const missing = required.filter(method => !has(method));
  if (orca.api?.major === 1 && orca.api.minor >= 4 && missing.length === 0) return;
  const message = `Dotfiles requires Orca host API 1.4 and desktop controls${missing.length ? `: ${missing.join(', ')}` : ''}.`;
  if (has('notifications.show')) {
    await orca.host.call('notifications.show', { title: 'Incompatible Orca', body: message });
  }
  throw new Error(message);
}

async function activeTerminal(services) {
  return (await readActiveTerminal(services)).terminalId;
}

export async function startPlugin(orca, options = {}) {
  await checkCompatibility(orca);
  const lifetime = new AbortController();
  const signal = options.signal ? AbortSignal.any([options.signal, lifetime.signal]) : lifetime.signal;
  const services = options.services ?? await createServices(orca, { ...options, signal });
  const subscriptions = [];
  const pending = new Set();
  let stopped = false;
  let appearance;
  let disposal;
  const track = operation => {
    if (stopped) return Promise.reject(new Error('Dotfiles plugin is stopped.'));
    const task = Promise.resolve().then(operation);
    pending.add(task);
    task.then(() => pending.delete(task), () => pending.delete(task));
    return task;
  };
  const dispose = () => {
    if (disposal) return disposal;
    stopped = true;
    disposal = (async () => {
      for (const subscription of subscriptions.splice(0)) subscription.dispose();
      lifetime.abort();
      await Promise.allSettled([...pending]);
      await appearance?.dispose();
    })();
    return disposal;
  };
  try {
    appearance = await setupAppearance({
      notify: services.notify,
      async applyTheme(theme) {
        await services.applyTheme(theme);
        await services.host('statusBar.update', {
          id: 'appearance', text: `Appearance: ${theme}`, tooltip: 'Toggle shared terminal appearance',
        });
      },
    }, { env: services.env, home: services.home });
    const handlers = {
      cloneRight: async () => clonePane({ terminalId: await activeTerminal(services), direction: 'right' }, services),
      cloneDown: async () => clonePane({ terminalId: await activeTerminal(services), direction: 'down' }, services),
      fanOut: async () => {
        const context = await readActiveTerminal(services);
        return fanOut({
          terminalId: context.terminalId, cols: context.cols, viewportRows: context.viewportRows,
          expectedContext: context,
        }, services);
      },
      saveHandoff: () => exportScrollback(services),
      jumpAgent: () => jumpAgent(services),
      refreshAgentLabels: () => refreshAgentLabels(services),
      gracefulClose: async () => closePane({ terminalId: await activeTerminal(services) }, services),
      idleCleanup: () => idleCleanup({}, services),
      appearance: () => appearance.toggle(),
      help: async () => { await services.host('settings.openShortcuts', {}); },
      fullscreen: async () => { await services.host('window.toggleFullscreen', {}); },
      ...Object.fromEntries(Object.entries(controls).map(([command, action]) => [
        command, async () => { await services.host('terminal.control', { action }); },
      ])),
    };
    for (const [id, handler] of Object.entries(handlers)) {
      subscriptions.push(orca.commands.register(id, () => track(handler)));
    }
    let labels = Promise.resolve();
    let workspaceKey;
    const refresh = () => track(() => {
      labels = labels.then(() => refreshAgentLabels(services)).catch(async () => {
        await services.notify('Agent labels could not refresh; check the focused workspace and selected Orca runtime.');
      });
      return labels;
    });
    subscriptions.push(orca.events.on('agent.status.changed', () => refresh()));
    subscriptions.push(orca.events.on('workspace.changed', ({ context }) => {
      const key = JSON.stringify(context && [context.branch, context.terminals.map(row => row.id)]);
      if (key === workspaceKey) return;
      workspaceKey = key;
      return refresh();
    }));
    return { dispose };
  } catch (error) {
    await dispose();
    throw error;
  }
}

let active;

export default async function activate(orca) {
  if (active) throw new Error('Dotfiles plugin is already active.');
  active = await startPlugin(orca);
}

export async function deactivate() {
  const plugin = active;
  active = undefined;
  await plugin?.dispose();
}
