const identity = ['terminalId', 'workspaceId', 'tabId', 'leafId', 'ptyId', 'incarnationId'];

export function validateTerminalContext(context) {
  if (context?.executionHostId !== 'local' ||
      identity.some(key => typeof context[key] !== 'string' || !context[key])) {
    throw new Error('A verified focused local terminal is required.');
  }
  if (![context.cols, context.viewportRows].every(value => Number.isSafeInteger(value) && value > 0)) {
    throw new Error('Native terminal geometry is unavailable.');
  }
  return context;
}

export async function readActiveTerminal(services) {
  return validateTerminalContext(await services.host('terminal.activeContext', {}));
}

export function assertSameTerminal(expected, actual) {
  if (!expected || actual?.executionHostId !== 'local' || identity.some(key => actual[key] !== expected[key])) {
    throw new Error('Focused terminal identity changed; retry the command.');
  }
}
