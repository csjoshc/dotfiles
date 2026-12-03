// The OpenCode adapter maps execute.before to the gate payload and blocks by throwing.
// Run with the runtime OpenCode itself uses: BUN_BE_BUN=1 opencode test hooks/adapters/opencode
import { afterEach, describe, expect, test } from "bun:test"
import { mkdtempSync, readFileSync, rmSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import {
  ALLOW, DENY, GATE, HANG, SLOW, corpusCommands, gateStatus, gatedMcpNames, inBatches, loadAdapter, primaryCheckout,
} from "../test-support"

const ADAPTER = join(import.meta.dir, "merge-gate.ts")
const originalPath = process.env.PATH
const roots: string[] = []

afterEach(() => {
  process.env.PATH = originalPath
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

type Hook = (event: unknown) => Promise<void>

/** Loads a copy of the adapter whose ../../<script> is `gate`, and returns its hook. */
async function load(gate: string, script = "merge-gate.py") {
  const { module: plugin, root } = await loadAdapter(ADAPTER, "opencode", gate, script)
  roots.push(root)
  let hook: Hook = async () => {}
  await plugin.setup({
    location: { directory: root },
    tool: { hook: (_name: string, fn: Hook) => { hook = fn } },
  })
  return { hook, root }
}

function recorder() {
  const dir = mkdtempSync(join(tmpdir(), "merge-gate-payload-"))
  roots.push(dir)
  const path = join(dir, "payload.json")
  process.env.MERGE_GATE_RECORD = path
  return path
}

const RECORD = "import os, sys\nopen(os.environ['MERGE_GATE_RECORD'], 'w').write(sys.stdin.read())\n"

const shell = (command: string) => ({ tool: "shell", input: { command } })

describe("merge gate", () => {
  test("allows a read-only command", async () => {
    const { hook } = await load(ALLOW)
    await expect(hook(shell("gh pr view 1"))).resolves.toBeUndefined()
  })

  test("blocks a merge with the gate's reason", async () => {
    const { hook } = await load(DENY)
    await expect(hook(shell("gh pr merge 1"))).rejects.toThrow("BLOCKED [merge-gate]: gh pr merge.")
  })

  test("sends the shell command as Bash with the session directory", async () => {
    const path = recorder()
    const { hook, root } = await load(RECORD)
    await hook(shell("git push origin main"))
    const payload = JSON.parse(readFileSync(path, "utf8"))
    expect(payload).toEqual({
      tool_name: "Bash",
      tool_input: { command: "git push origin main" },
      cwd: root,
    })
  })

  test("prefixes an MCP tool the way the gate expects", async () => {
    const path = recorder()
    const { hook } = await load(RECORD)
    await hook({ tool: "github_merge_pull_request", input: {} })
    expect(JSON.parse(readFileSync(path, "utf8")).tool_name).toBe("mcp__github_merge_pull_request")
  })

  // Live OpenCode 2.0.32 code mode emitted `ghstub_merge_pull_request`; keep the dotted
  // shape working too so a server rename does not open a hole.
  test("flattens a dotted code-mode MCP name", async () => {
    const path = recorder()
    const { hook } = await load(RECORD)
    await hook({ tool: "ghstub.merge_pull_request", input: { pull_number: 1 } })
    expect(JSON.parse(readFileSync(path, "utf8")).tool_name).toBe("mcp__ghstub_merge_pull_request")
  })

  test("blocks a code-mode MCP merge through the real gate", async () => {
    const { hook } = await load(readFileSync(GATE, "utf8"))
    await expect(hook({ tool: "ghstub_merge_pull_request", input: { pull_number: 1 } }))
      .rejects.toThrow("MCP merge_pull_request")
  })

  test("allows a code-mode MCP read through the real gate", async () => {
    const { hook } = await load(readFileSync(GATE, "utf8"))
    await expect(hook({ tool: "ghstub_get_pull_request", input: { pull_number: 1 } })).resolves.toBeUndefined()
  })

  test("does not mistake an ordinary tool for a shell", async () => {
    const { hook } = await load(DENY)
    await expect(hook({ tool: "read", input: { command: "git push origin main" } })).resolves.toBeUndefined()
  })

  test("blocks when the interpreter cannot start", async () => {
    const { hook } = await load(ALLOW)
    process.env.PATH = "/nonexistent"
    await expect(hook(shell("gh pr view 1"))).rejects.toThrow("could not run")
  })

  test("blocks on an unexpected gate exit", async () => {
    const { hook } = await load("import sys\nsys.stdin.read()\nprint('boom', file=sys.stderr)\nsys.exit(3)\n")
    await expect(hook(shell("gh pr view 1"))).rejects.toThrow("boom")
  })

  test("blocks a silent unexpected exit", async () => {
    const { hook } = await load("import sys\nsys.exit(7)\n")
    await expect(hook(shell("gh pr view 1"))).rejects.toThrow("exited 7")
  })

  test("blocks a gate that never answers", async () => {
    const { hook } = await load(HANG)
    await expect(hook(shell("gh pr view 1"))).rejects.toThrow("did not answer in time")
  }, 10_000)

  // spawnSync froze OpenCode for the gate's whole run on every tool call.
  test("keeps the event loop running while the gate runs", async () => {
    const { hook } = await load(SLOW)
    let ticks = 0
    const timer = setInterval(() => ticks++, 10)
    await hook(shell("gh pr view 1"))
    clearInterval(timer)
    expect(ticks).toBeGreaterThan(10)
  })
})

// File edits go to the worktree guard alone: each tree below holds only worktree-guard.py, so a merge gate start
// would fail and block.
describe("worktree guard", () => {
  test.each(["edit", "patch", "write"])("blocks %s with the guard's reason", async (tool) => {
    const { hook } = await load(DENY, "worktree-guard.py")
    await expect(hook({ tool, input: { filePath: "a.ts" } })).rejects.toThrow("BLOCKED")
  })

  test("allows an edit the guard allows, without the merge gate", async () => {
    const { hook } = await load(ALLOW, "worktree-guard.py")
    await expect(hook({ tool: "edit", input: { filePath: "a.ts", oldString: "x", newString: "y" } })).resolves.toBeUndefined()
  })
})

describe("prefilter", () => {
  test.each([
    shell("ls -la"),
    shell("rg -n 'TODO' src/"),
    { tool: "bash", input: { command: "cat README.md | head -5" } },
    { tool: "read", input: { filePath: "README.md" } },
    { tool: "github_get_pull_request", input: { pull_number: 1 } },
  ])("skips the gate for an ordinary call: %j", async (event) => {
    const { hook } = await load(DENY)
    await expect(hook(event)).resolves.toBeUndefined()
  })

  test.each(gatedMcpNames())("starts the gate for MCP %s", async (name) => {
    const { hook } = await load(DENY)
    await expect(hook({ tool: `github_${name}`, input: {} })).rejects.toThrow("BLOCKED")
    await expect(hook({ tool: `github.${name}`, input: {} })).rejects.toThrow("BLOCKED")
  })

  // The safety property: any corpus command the adapter skips is one the real gate allows, even
  // on a primary checkout on main, where it blocks the most.
  test("skips only commands the real gate allows", async () => {
    const { hook, root } = await load(DENY)
    const repo = primaryCheckout(root)
    const commands = corpusCommands(repo)
    // A floor on collection, not a target: the gate's cases pair one spelling with one argument, so
    // the corpus is smaller by design (skills/hooks/test_merge_gate.py).
    expect(commands.length).toBeGreaterThan(100)
    const skipped: string[] = []
    await inBatches(commands, (command) => hook(shell(command)).then(() => { skipped.push(command) }, () => {}))
    expect(skipped.filter((command) => gateStatus(command, repo) !== 0)).toEqual([])
  }, 120_000)
})
