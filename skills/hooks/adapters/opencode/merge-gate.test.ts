// The OpenCode adapter maps execute.before to the gate payload and blocks by throwing.
// Run with the runtime OpenCode itself uses: BUN_BE_BUN=1 opencode test hooks/adapters/opencode
import { afterEach, describe, expect, test } from "bun:test"
import { chmodSync, copyFileSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { pathToFileURL } from "node:url"
import {
  ALLOW, DENY, GATE, HANG, SLOW, corpusCommands, gateStatus, gatedMcpNames, inBatches, primaryCheckout,
} from "../test-support"

const ADAPTER = join(import.meta.dir, "merge-gate.ts")
const originalPath = process.env.PATH
const roots: string[] = []

afterEach(() => {
  process.env.PATH = originalPath
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

type Hook = (event: unknown) => Promise<void>

/** Loads a copy of the adapter whose ../../merge-gate.py is `gate`, and returns its hook. */
async function load(gate: string) {
  const root = mkdtempSync(join(tmpdir(), "merge-gate-"))
  roots.push(root)
  const holder = join(root, "skills", "hooks", "adapters", "opencode")
  mkdirSync(holder, { recursive: true })
  copyFileSync(ADAPTER, join(holder, "merge-gate.ts"))
  mkdirSync(join(root, "git", "guard"), { recursive: true })
  copyFileSync(join(import.meta.dir, "../../../../git/guard/branch-policy.sh"), join(root, "git", "guard", "branch-policy.sh"))
  const script = join(root, "skills", "hooks", "merge-gate.py")
  writeFileSync(script, gate)
  chmodSync(script, 0o755)
  const plugin = (await import(pathToFileURL(join(holder, "merge-gate.ts")).href)).default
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

  test("real gate reads its shared policy and fails closed without it", async () => {
    const { hook, root } = await load(readFileSync(GATE, "utf8"))
    await expect(hook(shell("git push origin feature"))).resolves.toBeUndefined()
    await expect(hook(shell("git push origin dev"))).rejects.toThrow("git push to a protected branch")
    rmSync(join(root, "git", "guard", "branch-policy.sh"))
    await expect(hook(shell("git push origin feature"))).rejects.toThrow("shared branch policy")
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

describe("prefilter", () => {
  test.each([
    shell("ls -la"),
    shell("rg -n 'TODO' src/"),
    { tool: "bash", input: { command: "cat README.md | head -5" } },
    { tool: "read", input: { filePath: "README.md" } },
    { tool: "edit", input: { filePath: "a.ts", oldString: "x", newString: "y" } },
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
    expect(commands.length).toBeGreaterThan(300)
    const skipped: string[] = []
    await inBatches(commands, (command) => hook(shell(command)).then(() => { skipped.push(command) }, () => {}))
    expect(skipped.filter((command) => gateStatus(command, repo) !== 0)).toEqual([])
  }, 120_000)
})
