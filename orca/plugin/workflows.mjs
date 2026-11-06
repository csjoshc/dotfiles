import { assertSameTerminal } from './terminal-context.mjs';

const busyTabs = new WeakMap();
const delay = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

async function exclusive(services, tabId, work) {
  let busy = busyTabs.get(services);
  if (!busy) busyTabs.set(services, busy = new Set());
  if (!tabId || busy.has(tabId)) throw new Error("A workflow is already running in this tab.");
  busy.add(tabId);
  try {
    return await work();
  } finally {
    busy.delete(tabId);
  }
}

async function source(terminalId, services, expectedContext) {
  if (typeof terminalId !== "string" || !/^[A-Za-z0-9_-]{1,256}$/.test(terminalId)) {
    throw new Error("Select an explicit terminal.");
  }
  const { terminal } = await services.cli(["terminal", "show", "--terminal", terminalId, "--json"]);
  if (terminal?.handle !== terminalId || terminal.executionHostId !== "local"
      || terminal.connected !== true || terminal.writable !== true || !terminal.incarnationId) {
    throw new Error("A writable local terminal with verified identity is required.");
  }
  if (expectedContext) {
    assertSameTerminal(expectedContext, {
      terminalId: terminal.handle, workspaceId: terminal.worktreeId,
      executionHostId: terminal.executionHostId, tabId: terminal.tabId, leafId: terminal.leafId,
      ptyId: terminal.ptyId, incarnationId: terminal.incarnationId,
    });
  }
  const proof = await services.workflow("inspect", { terminal: terminalId });
  assertSameTerminal(proof?.owner, {
    terminalId: terminal.handle, workspaceId: terminal.worktreeId,
    executionHostId: terminal.executionHostId, tabId: terminal.tabId, leafId: terminal.leafId,
    ptyId: terminal.ptyId, incarnationId: terminal.incarnationId,
  });
  if (proof?.terminal !== terminalId || !["shell", "agent"].includes(proof.kind)) {
    throw new Error("Unknown foreground process; no terminal was changed.");
  }
  return { terminal, proof };
}

async function validate(proof, services) {
  const result = await services.workflow("validate", { proof });
  if (result?.matches !== true) throw new Error("The source process changed.");
}

async function splitShell(proof, target, direction, services, targetProof = proof) {
  await validate(proof, services);
  if (targetProof !== proof) await validate(targetProof, services);
  const result = await services.cli([
    "terminal", "split", "--terminal", target, "--direction", direction,
    "--command", proof.shell_command, "--json",
  ]);
  if (!result?.split?.handle || result.split.handle === target) {
    throw new Error("Split reply is uncertain; inspect existing terminals before retrying.");
  }
  return result.split.handle;
}

async function createAgent(terminal, proof, services) {
  const receipt = await services.workflow("allocate", { proof });
  if (!receipt?.lease?.startsWith("/") || !receipt.lease_id || !receipt.holder
      || typeof receipt.command !== "string" || !receipt.command) {
    throw new Error("Invalid lease receipt; inspect allocations before retrying.");
  }
  let launched = false;
  try {
    let worktree;
    // Git registers the lease before Orca's catalog observes it; retry only this read.
    for (let attempt = 0; ; attempt++) {
      try {
        ({ worktree } = await services.cli([
          "worktree", "show", "--worktree", `path:${receipt.lease}`, "--json",
        ]));
        break;
      } catch (error) {
        if (error.code !== "selector_not_found" || attempt === 8) throw error;
        await delay(250);
      }
    }
    if (!worktree?.id || worktree.id === terminal.worktreeId || worktree.path !== receipt.lease
        || worktree.hostId !== "local") {
      throw new Error("The lease is not a distinct Orca workspace.");
    }
    await validate(proof, services);
    launched = true;
    const result = await services.cli([
      "terminal", "create", "--worktree", `id:${worktree.id}`,
      "--command", receipt.command, "--json",
    ]);
    if (!result?.terminal?.handle || result.terminal.handle === terminal.handle
        || result.terminal.worktreeId !== worktree.id || result.terminal.isReattach === true
        || result.terminal.surface !== "visible") {
      throw new Error("Uncertain terminal creation.");
    }
    return result.terminal.handle;
  } catch {
    if (launched) {
      throw new Error("Launch outcome uncertain; lease retained. Inspect terminals before retrying.");
    }
    let returned = false;
    try {
      returned = (await services.workflow("rollback", { receipt }))?.returned === true;
    } catch {}
    throw new Error(returned
      ? "Could not launch in the allocated workspace; unused lease returned."
      : "Could not launch in the allocated workspace; lease retained for review.");
  }
}

export async function clonePane({ terminalId, direction = "right" }, services) {
  if (!["right", "down"].includes(direction)) throw new Error("Invalid split direction.");
  const { terminal, proof } = await source(terminalId, services);
  return exclusive(services, terminal.tabId, async () => {
    const created = proof.kind === "shell"
      ? await splitShell(proof, terminalId, direction === "right" ? "horizontal" : "vertical", services)
      : await createAgent(terminal, proof, services);
    return {
      status: "created", terminals: [created],
      conversation: proof.kind === "shell" ? "none" : "fresh-command",
    };
  });
}

export async function fanOut({ terminalId, cols, viewportRows, expectedContext }, services) {
  const grid = await services.workflow("grid", { cols, viewportRows });
  if (!Number.isInteger(grid?.columns) || !Number.isInteger(grid.rows)
      || grid.columns < 1 || grid.rows < 1 || grid.rows > 2 || grid.columns * grid.rows > 8) {
    throw new Error("Invalid fan-out dimensions.");
  }
  if (grid.columns * grid.rows === 1) {
    return { status: "unchanged", terminals: [], conversation: "none" };
  }
  const { terminal, proof } = await source(terminalId, services, expectedContext);
  return exclusive(services, terminal.tabId, async () => {
    const terminals = [];
    const conversation = proof.kind === "shell" ? "none" : "fresh-command";
    try {
      if (proof.kind === "agent") {
        for (let cell = 1; cell < grid.columns * grid.rows; cell++) {
          terminals.push(await createAgent(terminal, proof, services));
        }
      } else {
        const columns = [terminalId];
        for (let column = 1; column < grid.columns; column++) {
          const handle = await splitShell(proof, terminalId, "horizontal", services);
          columns.push(handle);
          terminals.push(handle);
        }
        if (grid.rows === 2) {
          for (const column of columns) {
            let targetProof = proof;
            if (column !== terminalId) {
              const target = await source(column, services);
              if (target.proof.kind !== "shell" || target.proof.directory !== proof.directory
                  || target.terminal.worktreeId !== terminal.worktreeId) {
                throw new Error("New shell changed before fan-out completed.");
              }
              targetProof = target.proof;
            }
            terminals.push(await splitShell(proof, column, "vertical", services, targetProof));
          }
        }
      }
      return { status: "created", terminals, conversation };
    } catch (error) {
      const reason = ["unsupported_resume", "stale_ownership", "unsupported_process"].includes(error?.code)
        ? ` Reason: ${error.code}.` : "";
      await services.notify(`Fan-out stopped; created terminals and consumed leases were retained.${reason}`);
      return { status: terminals.length ? "partial" : "failed", terminals, conversation };
    }
  });
}

function sameRoot(original, current) {
  return current?.terminal === original.terminal && current.root_pid === original.root_pid
    && current.root_start === original.root_start && current.tty === original.tty
    && current.owner?.incarnationId === original.owner?.incarnationId;
}

async function closeShell(proof, services) {
  if (proof.kind !== "shell") throw new Error("The terminal is not a proven idle shell.");
  await validate(proof, services);
  const result = await services.cli(["terminal", "close", "--terminal", proof.terminal, "--json"]);
  if (result?.close?.handle !== proof.terminal || result.close.ptyKilled !== true) {
    throw new Error("Terminal close was not confirmed; inspect it before retrying.");
  }
  return { status: "closed" };
}

export async function closePane({ terminalId }, services) {
  const { terminal, proof } = await source(terminalId, services);
  return exclusive(services, terminal.tabId, async () => {
    if (proof.kind === "shell") return closeShell(proof, services);
    if (!["/exit", "/quit"].includes(proof.exit_text)) {
      throw new Error("Graceful exit is unverified for this agent; exit it manually before closing.");
    }
    await validate(proof, services);
    await services.cli(["terminal", "send", "--terminal", terminalId, "--interrupt", "--json"]);
    await delay(300);
    let current = await services.workflow("inspect", { terminal: terminalId });
    if (!sameRoot(proof, current)) throw new Error("Terminal ownership changed; close refused.");
    if (current.kind === "shell") return closeShell(current, services);
    if (current.pid !== proof.pid || current.start !== proof.start || current.agent !== proof.agent
        || current.kind !== "agent" || current.executable !== proof.executable
        || JSON.stringify(current.argv) !== JSON.stringify(proof.argv)) {
      throw new Error("Foreground process changed; no exit command was sent.");
    }
    await validate(current, services);
    await services.cli([
      "terminal", "send", "--terminal", terminalId, "--text", `${proof.exit_text}\r`, "--json",
    ]);
    for (let attempt = 0; attempt < 20; attempt++) {
      await delay(250);
      current = await services.workflow("inspect", { terminal: terminalId });
      if (!sameRoot(proof, current)) throw new Error("Terminal ownership changed; close refused.");
      if (current.kind === "shell") return closeShell(current, services);
      if (current.kind !== "agent" || current.pid !== proof.pid || current.start !== proof.start) {
        throw new Error("Foreground process changed; close refused.");
      }
    }
    throw new Error("Agent did not exit; terminal retained. Exit it manually before closing.");
  });
}

export async function idleCleanup(_args, services) {
  await services.notify(
    "Idle cleanup is unavailable: Orca does not expose detached-window ownership and conditional close.",
  );
  return { status: "unsupported", terminals: [] };
}
