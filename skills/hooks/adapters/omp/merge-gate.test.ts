// The OMP adapter maps tool_call to the gate payload and blocks by returning {block, reason}.
// Run with the runtime OMP itself uses: BUN_BE_BUN=1 omp test hooks/adapters/omp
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

type Verdict = { block: true, reason: string } | undefined
type Handler = (event: unknown, ctx: { cwd: string }) => Promise<Verdict>

/** Loads a copy of the adapter whose ../../merge-gate.py is `gate`; returns a call runner. */
async function load(gate: string) {
  const root = mkdtempSync(join(tmpdir(), "merge-gate-omp-"))
  roots.push(root)
  const holder = join(root, "skills", "hooks", "adapters", "omp")
  mkdirSync(holder, { recursive: true })
  copyFileSync(ADAPTER, join(holder, "merge-gate.ts"))
  mkdirSync(join(root, "git", "guard"), { recursive: true })
  copyFileSync(join(import.meta.dir, "../../../../git/guard/branch-policy.sh"), join(root, "git", "guard", "branch-policy.sh"))
  const script = join(root, "skills", "hooks", "merge-gate.py")
  writeFileSync(script, gate)
  chmodSync(script, 0o755)
  const extension = (await import(pathToFileURL(join(holder, "merge-gate.ts")).href)).default
  let handler: Handler = async () => undefined
  extension({ on: (_name: string, fn: Handler) => { handler = fn } })
  const call = (toolName: string, input: unknown) => handler({ toolName, toolCallId: "1", input }, { cwd: root })
  return { call, root }
}

const bash = (command: string) => ["bash", { command }] as const

describe("merge gate", () => {
  test("allows a read-only command", async () => {
    const { call } = await load(ALLOW)
    expect(await call(...bash("gh pr view 1"))).toBeUndefined()
  })

  test("blocks a merge with the gate's reason", async () => {
    const { call } = await load(DENY)
    expect(await call(...bash("gh pr merge 1"))).toEqual({ block: true, reason: "BLOCKED [merge-gate]: gh pr merge." })
  })

  test("sends the shell command as Bash with the session directory", async () => {
    const dir = mkdtempSync(join(tmpdir(), "merge-gate-payload-"))
    roots.push(dir)
    process.env.MERGE_GATE_RECORD = join(dir, "payload.json")
    const { call, root } = await load(
      "import os, sys\nopen(os.environ['MERGE_GATE_RECORD'], 'w').write(sys.stdin.read())\n")
    await call(...bash("git push origin main"))
    expect(JSON.parse(readFileSync(join(dir, "payload.json"), "utf8"))).toEqual({
      tool_name: "Bash",
      tool_input: { command: "git push origin main" },
      cwd: root,
    })
  })

  test("blocks an MCP merge through the real gate", async () => {
    const { call } = await load(readFileSync(GATE, "utf8"))
    expect((await call("mcp__github_merge_pull_request", { pull_number: 1 }))?.reason)
      .toContain("MCP merge_pull_request")
  })

  test("real gate reads its shared policy and fails closed without it", async () => {
    const { call, root } = await load(readFileSync(GATE, "utf8"))
    expect(await call(...bash("git push origin feature"))).toBeUndefined()
    expect((await call(...bash("git push origin dev")))?.reason).toContain("git push to a protected branch")
    rmSync(join(root, "git", "guard", "branch-policy.sh"))
    expect((await call(...bash("git push origin feature")))?.reason).toContain("shared branch policy")
  })

  test("blocks when the interpreter cannot start", async () => {
    const { call } = await load(ALLOW)
    process.env.PATH = "/nonexistent"
    expect((await call(...bash("gh pr view 1")))?.reason).toContain("could not run")
  })

  test("blocks a silent unexpected exit", async () => {
    const { call } = await load("import sys\nsys.exit(7)\n")
    expect((await call(...bash("gh pr view 1")))?.reason).toContain("exited 7")
  })

  test("blocks a gate that never answers", async () => {
    const { call } = await load(HANG)
    expect((await call(...bash("gh pr view 1")))?.reason).toContain("did not answer in time")
  }, 10_000)

  // spawnSync froze OMP for the gate's whole run on every tool call.
  test("keeps the event loop running while the gate runs", async () => {
    const { call } = await load(SLOW)
    let ticks = 0
    const timer = setInterval(() => ticks++, 10)
    await call(...bash("gh pr view 1"))
    clearInterval(timer)
    expect(ticks).toBeGreaterThan(10)
  })
})

describe("prefilter", () => {
  test.each([
    ["bash", { command: "ls -la" }],
    ["bash", { command: "rg -n 'TODO' src/" }],
    ["read", { path: "README.md" }],
    ["edit", { path: "a.ts", edits: [] }],
    ["mcp__github_get_pull_request", { pull_number: 1 }],
  ])("skips the gate for an ordinary call: %s %j", async (tool, input) => {
    const { call } = await load(DENY)
    expect(await call(tool, input)).toBeUndefined()
  })

  test.each(gatedMcpNames())("starts the gate for MCP %s", async (name) => {
    const { call } = await load(DENY)
    expect(await call(`mcp__github_${name}`, {})).toMatchObject({ block: true })
  })

  // The safety property: any corpus command the adapter skips is one the real gate allows, even
  // on a primary checkout on main, where it blocks the most.
  test("skips only commands the real gate allows", async () => {
    const { call, root } = await load(DENY)
    const repo = primaryCheckout(root)
    const commands = corpusCommands(repo)
    expect(commands.length).toBeGreaterThan(300)
    const skipped: string[] = []
    await inBatches(commands, async (command) => {
      if (!(await call(...bash(command)))) skipped.push(command)
    })
    expect(skipped.filter((command) => gateStatus(command, repo) !== 0)).toEqual([])
  }, 120_000)
})
