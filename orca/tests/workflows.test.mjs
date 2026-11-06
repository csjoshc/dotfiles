import assert from "node:assert/strict";
import { test } from "node:test";
import { clonePane, closePane, fanOut, idleCleanup } from "../plugin/workflows.mjs";

export const upstreamContracts = [
  "src/cli/handlers/terminal.ts",
  "src/shared/runtime-terminal-contracts.ts",
  "src/shared/runtime-terminal-create-contract.ts",
  "src/shared/runtime-worktree-contracts.ts",
];

function terminal(handle = "term_source") {
  return {
    handle, worktreeId: "repo::/source", worktreePath: "/source",
    tabId: "tab_source", leafId: "leaf_source", ptyId: "pty_source",
    incarnationId: "inc_source", executionHostId: "local",
    connected: true, writable: true,
  };
}

function processProof(kind = "shell") {
  return {
    terminal: "term_source", root_pid: 10, root_start: "10.1",
    owner: {
      terminalId: "term_source", workspaceId: "repo::/source", executionHostId: "local",
      tabId: "tab_source", leafId: "leaf_source", ptyId: "pty_source",
      incarnationId: "inc_source", rootProcessId: 10,
    },
    pid: kind === "shell" ? 10 : 20, start: kind === "shell" ? "10.1" : "20.1",
    tty: "42", directory: "/source/nested", kind,
    agent: kind === "shell" ? null : "codex",
    argv: kind === "shell" ? ["-zsh"] : ["/bin/codex"],
    executable: kind === "shell" ? "/bin/zsh" : "/bin/codex",
    exit_text: kind === "shell" ? null : "/quit",
    shell_command: "cd -- /source/nested",
  };
}

function fixture(steps) {
  const calls = [];
  let mismatch;
  const run = async (service, ...args) => {
    calls.push([service, ...args]);
    const step = steps.shift();
    try {
      assert.ok(step, `Unexpected ${service}`);
      assert.equal(service, step[0]);
      assert.deepEqual(args, step[1]);
    } catch (error) {
      mismatch ??= error;
      throw error;
    }
    if (step[2] instanceof Error) throw step[2];
    return step[2];
  };
  return {
    calls,
    services: {
      cli: (argv) => run("cli", argv),
      workflow: (method, payload) => run("workflow", method, payload),
      notify: (message) => run("notify", message),
    },
    done() {
      assert.ifError(mismatch);
      assert.deepEqual(steps, []);
    },
  };
}

test("shell cloning splits the actual source and preserves its nested cwd", async () => {
  const proof = processProof();
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], proof],
    ["workflow", ["validate", { proof }], { matches: true }],
    ["cli", [["terminal", "split", "--terminal", "term_source", "--direction", "horizontal",
      "--command", "cd -- /source/nested", "--json"]],
    { split: { handle: "term_new", tabId: "tab_source", paneRuntimeId: 2 } }],
  ]);
  assert.deepEqual(await clonePane({ terminalId: "term_source", direction: "right" }, f.services),
    { status: "created", terminals: ["term_new"], conversation: "none" });
  f.done();
});

const lease = {
  lease: "/pool/lease", lease_id: "lease_1", holder: "bootstrap-fanout-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  revision: "abc", command: "cd -- /pool/lease && codex -C /pool/lease",
};

test("fan-out revalidates the new column after source validation at the split boundary", async () => {
  const proof = processProof();
  let targetChanged = false;
  let inspectedColumn = false;
  const splits = [];
  const services = {
    workflow: async (operation, payload) => {
      if (operation === "grid") return { columns: 2, rows: 2 };
      if (operation === "inspect") {
        if (payload.terminal === "term_source") return proof;
        inspectedColumn = true;
        return { ...proof, terminal: payload.terminal,
          owner: { ...proof.owner, terminalId: payload.terminal } };
      }
      assert.equal(operation, "validate");
      if (payload.proof.terminal === "term_source") {
        if (inspectedColumn) targetChanged = true;
        return { matches: true };
      }
      return { matches: !targetChanged };
    },
    cli: async argv => {
      if (argv[1] === "show") return { terminal: terminal(argv[3]) };
      assert.equal(argv[1], "split");
      splits.push(argv[3]);
      return { split: { handle: `term_new${splits.length}` } };
    },
    notify: async () => {},
  };
  assert.deepEqual(await fanOut({ terminalId: "term_source", cols: 160, viewportRows: 44 }, services),
    { status: "partial", terminals: ["term_new1", "term_new2"], conversation: "none" });
  assert.deepEqual(splits, ["term_source", "term_source"]);
});

test("fan-out reports allowlisted refusal codes without forwarding exception messages", async () => {
  for (const code of ["unsupported_resume", "stale_ownership", "unsupported_process", "private-code"]) {
    const notices = [];
    const services = {
      cli: async () => ({ terminal: terminal() }),
      workflow: async operation => {
        if (operation === "grid") return { columns: 2, rows: 1 };
        if (operation === "inspect") return processProof("agent");
        throw Object.assign(new Error("private-proof"), { code });
      },
      notify: async message => notices.push(message),
    };
    assert.equal((await fanOut({ terminalId: "term_source", cols: 160, viewportRows: 24 }, services)).status,
      "failed");
    assert.equal(notices[0].includes("private"), false);
    if (code !== "private-code") assert.ok(notices[0].includes(code));
  }
});

function agentSource() {
  return [
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["allocate", { proof: processProof("agent") }], lease],
  ];
}

test("agent clone starts a fresh command in its actual leased Orca workspace, not a split", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", repoId: "repo", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "create", "--worktree", "id:repo::/pool/lease",
      "--command", lease.command, "--json"]],
    { terminal: { handle: "term_agent", worktreeId: "repo::/pool/lease", surface: "visible" } }],
  ]);
  assert.deepEqual(await clonePane({ terminalId: "term_source" }, f.services), {
    status: "created", terminals: ["term_agent"], conversation: "fresh-command",
  });
  f.done();
});

test("agent clone waits for catalog discovery without allocating or launching twice", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    Object.assign(new Error("not yet discovered"), { code: "selector_not_found" })],
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "create", "--worktree", "id:repo::/pool/lease",
      "--command", lease.command, "--json"]],
    { terminal: { handle: "term_agent", worktreeId: "repo::/pool/lease", surface: "visible" } }],
  ]);
  assert.equal((await clonePane({ terminalId: "term_source" }, f.services)).status, "created");
  f.done();
});

test("an unconsumed lease is returned if Orca cannot resolve its workspace", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    new Error("not found")],
    ["workflow", ["rollback", { receipt: lease }], { returned: true }],
  ]);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /workspace/);
  f.done();
});

test("ambiguous create never returns a potentially consumed lease or retries in the source", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "create", "--worktree", "id:repo::/pool/lease",
      "--command", lease.command, "--json"]], new Error("timeout")],
  ]);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /retained/);
  f.done();
});

test("a background-only launch is not reported as a visible workspace tab", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "create", "--worktree", "id:repo::/pool/lease",
      "--command", lease.command, "--json"]],
    { terminal: { handle: "term_agent", worktreeId: "repo::/pool/lease", surface: "background" } }],
  ]);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /retained/);
  f.done();
});

test("a changed source returns the unconsumed owned lease without creating a terminal", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: false }],
    ["workflow", ["rollback", { receipt: lease }], { returned: true }],
  ]);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /unused lease returned/);
  f.done();
});

test("remote terminal identity refuses before local process inspection", async () => {
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]],
    { terminal: { ...terminal(), executionHostId: "ssh:host" } }],
  ]);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /local terminal/);
  f.done();
});

test("a repeated shortcut cannot allocate concurrently in the same tab", async () => {
  let resolveLease;
  const allocation = new Promise((resolve) => { resolveLease = resolve; });
  const initial = agentSource();
  initial[2][2] = allocation;
  const f = fixture([
    ...initial,
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "create", "--worktree", "id:repo::/pool/lease",
      "--command", lease.command, "--json"]],
    { terminal: { handle: "term_agent", worktreeId: "repo::/pool/lease", surface: "visible" } }],
  ]);
  const first = clonePane({ terminalId: "term_source" }, f.services);
  await new Promise(setImmediate);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /already running/);
  resolveLease(lease);
  assert.deepEqual(await first, {
    status: "created", terminals: ["term_agent"], conversation: "fresh-command",
  });
  f.done();
});

test("fan-out keeps successful agents and stops on the next allocation failure without source fallback", async () => {
  const f = fixture([
    ["workflow", ["grid", { cols: 160, viewportRows: 44 }], { columns: 2, rows: 2 }],
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "repo::/pool/lease", path: "/pool/lease", hostId: "local" } }],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "create", "--worktree", "id:repo::/pool/lease",
      "--command", lease.command, "--json"]],
    { terminal: { handle: "term_agent", worktreeId: "repo::/pool/lease", surface: "visible" } }],
    ["workflow", ["allocate", { proof: processProof("agent") }], new Error("no lease")],
    ["notify", ["Fan-out stopped; created terminals and consumed leases were retained."]],
  ]);
  assert.deepEqual(await fanOut({ terminalId: "term_source", cols: 160, viewportRows: 44 }, f.services),
    { status: "partial", terminals: ["term_agent"], conversation: "fresh-command" });
  f.done();
});

test("small fan-out does not inspect or allocate", async () => {
  const f = fixture([
    ["workflow", ["grid", { cols: 80, viewportRows: 24 }], { columns: 1, rows: 1 }],
  ]);
  assert.deepEqual(await fanOut({ terminalId: "term_source", cols: 80, viewportRows: 24 }, f.services),
    { status: "unchanged", terminals: [], conversation: "none" });
  f.done();
});

test("shell fan-out builds both rows without allocating any worktree", async () => {
  const proof = processProof();
  const right = {
    ...proof, terminal: "term_right", root_pid: 30, pid: 30, root_start: "30.1", start: "30.1",
    owner: { ...proof.owner, terminalId: "term_right", rootProcessId: 30 },
  };
  const f = fixture([
    ["workflow", ["grid", { cols: 160, viewportRows: 44 }], { columns: 2, rows: 2 }],
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], proof],
    ["workflow", ["validate", { proof }], { matches: true }],
    ["cli", [["terminal", "split", "--terminal", "term_source", "--direction", "horizontal",
      "--command", "cd -- /source/nested", "--json"]],
    { split: { handle: "term_right", tabId: "tab_source", paneRuntimeId: 2 } }],
    ["workflow", ["validate", { proof }], { matches: true }],
    ["cli", [["terminal", "split", "--terminal", "term_source", "--direction", "vertical",
      "--command", "cd -- /source/nested", "--json"]],
    { split: { handle: "term_bottom_left", tabId: "tab_source", paneRuntimeId: 3 } }],
    ["cli", [["terminal", "show", "--terminal", "term_right", "--json"]], { terminal: terminal("term_right") }],
    ["workflow", ["inspect", { terminal: "term_right" }], right],
    ["workflow", ["validate", { proof }], { matches: true }],
    ["workflow", ["validate", { proof: right }], { matches: true }],
    ["cli", [["terminal", "split", "--terminal", "term_right", "--direction", "vertical",
      "--command", "cd -- /source/nested", "--json"]],
    { split: { handle: "term_bottom_right", tabId: "tab_source", paneRuntimeId: 4 } }],
  ]);
  assert.deepEqual(await fanOut({ terminalId: "term_source", cols: 160, viewportRows: 44 }, f.services), {
    status: "created", terminals: ["term_right", "term_bottom_left", "term_bottom_right"],
    conversation: "none",
  });
  f.done();
});

test("graceful Codex close never types quit into the shell after interrupt already exited it", async () => {
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--interrupt", "--json"]], {}],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof()],
    ["workflow", ["validate", { proof: processProof() }], { matches: true }],
    ["cli", [["terminal", "close", "--terminal", "term_source", "--json"]],
    { close: { handle: "term_source", tabId: "tab_source", ptyKilled: true } }],
  ]);
  assert.deepEqual(await closePane({ terminalId: "term_source" }, f.services), { status: "closed" });
  f.done();
});

test("graceful exit refuses to send the old command to a new process generation", async () => {
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--interrupt", "--json"]], {}],
    ["workflow", ["inspect", { terminal: "term_source" }], { ...processProof("agent"), start: "20.2" }],
  ]);
  await assert.rejects(closePane({ terminalId: "term_source" }, f.services), /changed/);
  f.done();
});

test("graceful exit refuses an exec-changed foreground even when its pid survives", async () => {
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--interrupt", "--json"]], {}],
    ["workflow", ["inspect", { terminal: "term_source" }], {
      ...processProof("agent"), argv: ["/bin/codex", "resume", "another-session"],
    }],
  ]);
  await assert.rejects(closePane({ terminalId: "term_source" }, f.services), /changed/);
  f.done();
});

test("graceful close submits quit only to the unchanged agent and waits for its shell", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--interrupt", "--json"]], {}],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--text", "/quit\r", "--json"]], {}],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof()],
    ["workflow", ["validate", { proof: processProof() }], { matches: true }],
    ["cli", [["terminal", "close", "--terminal", "term_source", "--json"]],
    { close: { handle: "term_source", tabId: "tab_source", ptyKilled: true } }],
  ]);
  const pending = closePane({ terminalId: "term_source" }, f.services);
  await new Promise(setImmediate);
  t.mock.timers.tick(300);
  await new Promise(setImmediate);
  t.mock.timers.tick(250);
  assert.deepEqual(await pending, { status: "closed" });
  f.done();
});

test("an agent that never exits is retained rather than force-closed", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture([
    ["cli", [["terminal", "show", "--terminal", "term_source", "--json"]], { terminal: terminal() }],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--interrupt", "--json"]], {}],
    ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")],
    ["workflow", ["validate", { proof: processProof("agent") }], { matches: true }],
    ["cli", [["terminal", "send", "--terminal", "term_source", "--text", "/quit\r", "--json"]], {}],
    ...Array.from({ length: 20 }, () =>
      ["workflow", ["inspect", { terminal: "term_source" }], processProof("agent")]),
  ]);
  const pending = assert.rejects(closePane({ terminalId: "term_source" }, f.services), /retained/);
  await new Promise(setImmediate);
  t.mock.timers.tick(300);
  for (let attempt = 0; attempt < 20; attempt++) {
    await new Promise(setImmediate);
    t.mock.timers.tick(250);
  }
  await pending;
  f.done();
});

test("idle cleanup never treats disconnected or quiet terminals as proven detached shells", async () => {
  const f = fixture([
    ["notify", ["Idle cleanup is unavailable: Orca does not expose detached-window ownership and conditional close."]],
  ]);
  assert.deepEqual(await idleCleanup({}, f.services), { status: "unsupported", terminals: [] });
  f.done();
});

test("a remote workspace at the same lease path is refused before launch", async () => {
  const f = fixture([
    ...agentSource(),
    ["cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
    { worktree: { id: "remote::/pool/lease", path: "/pool/lease", hostId: "ssh:other" } }],
    ["workflow", ["rollback", { receipt: lease }], { returned: true }],
  ]);
  await assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /unused lease returned/);
  f.done();
});

test("an undiscovered lease is returned after the bounded read wait", async t => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const f = fixture([
    ...agentSource(),
    ...Array.from({ length: 9 }, () => [
      "cli", [["worktree", "show", "--worktree", "path:/pool/lease", "--json"]],
      Object.assign(new Error("undiscovered"), { code: "selector_not_found" }),
    ]),
    ["workflow", ["rollback", { receipt: lease }], { returned: true }],
  ]);
  const pending = assert.rejects(clonePane({ terminalId: "term_source" }, f.services), /unused lease returned/);
  for (let attempt = 0; attempt < 8; attempt++) {
    await new Promise(setImmediate);
    t.mock.timers.tick(250);
  }
  await pending;
  f.done();
});
