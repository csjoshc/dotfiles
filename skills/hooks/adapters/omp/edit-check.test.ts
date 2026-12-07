// The OMP adapter runs edit_check.py after a file edit and returns its findings as additionalContext.
// Run with the runtime OMP itself uses: skills/hooks/adapters/test.sh (BUN_BE_BUN=1 omp test on a compiled omp)
import { spawnSync } from "node:child_process"
import { afterEach, describe, expect, test } from "bun:test"
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { HANG, loadAdapter } from "../test-support"

const ADAPTER = join(import.meta.dir, "edit-check.ts")
const HOOK = join(import.meta.dir, "..", "..", "..", "..", "lib", "tools", "edit_check.py")  // link-ok: base package owns the repository tooling
const originalPath = process.env.PATH
const roots: string[] = []

afterEach(() => {
  process.env.PATH = originalPath
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

type Result = { additionalContext: string } | undefined
type Handler = (event: unknown, ctx: { cwd: string }) => Promise<Result>

function tempDir(prefix: string): string {
  const dir = mkdtempSync(join(tmpdir(), prefix))
  roots.push(dir)
  return dir
}

/** Loads a copy of the adapter whose lib/tools/edit_check.py is `hook`; returns a result runner. */
async function load(hook: string, timeoutMs?: number) {
  const { module: extension, root } = await loadAdapter(ADAPTER, "omp", hook, "edit_check.py", "lib/tools")
  roots.push(root)
  let handler: Handler = async () => undefined
  extension({ on: (_name: string, fn: Handler) => { handler = fn } }, timeoutMs)
  const result = (toolName: string, input: unknown, isError = false, cwd = root) =>
    handler({ type: "tool_result", toolName, toolCallId: "1", input, content: [], details: {}, isError }, { cwd })
  return { result, root }
}

/** A hook stub that saves its stdin to `record`, then prints a PostToolUse context of "X". */
function recordingHook(record: string): string {
  return "import json, sys\n"
    + `open(${JSON.stringify(record)}, 'w').write(sys.stdin.read())\n`
    + "print(json.dumps({'hookSpecificOutput': {'hookEventName': 'PostToolUse', 'additionalContext': 'X'}}))\n"
}

const write = { path: "/repo/a.py", content: "x = 1\n" }

describe("edit check", () => {
  test("returns the hook's context for a file edit", async () => {
    const record = join(tempDir("edit-check-payload-"), "payload.json")
    const { result, root } = await load(recordingHook(record))
    expect(await result("write", write)).toEqual({ additionalContext: "X" })
    expect(JSON.parse(readFileSync(record, "utf8"))).toEqual({
      hook_event_name: "PostToolUse",
      tool_name: "write",
      tool_input: write,
      cwd: root,
    })
  })

  test("covers edit and ast_edit", async () => {
    const record = join(tempDir("edit-check-payload-"), "payload.json")
    const { result } = await load(recordingHook(record))
    expect(await result("edit", { path: "/repo/a.py", edits: [] })).toEqual({ additionalContext: "X" })
    expect(await result("ast_edit", { path: "/repo/a.py" })).toEqual({ additionalContext: "X" })
  })

  test.each([
    ["bash", { command: "ls" }],
    ["read", { path: "/repo/a.py" }],
  ])("ignores other tools without spawning: %s", async (tool, input) => {
    const record = join(tempDir("edit-check-payload-"), "payload.json")
    const { result } = await load(recordingHook(record))
    expect(await result(tool, input)).toBeUndefined()
    expect(existsSync(record)).toBe(false)
  })

  test("skips failed edits", async () => {
    const record = join(tempDir("edit-check-payload-"), "payload.json")
    const { result } = await load(recordingHook(record))
    expect(await result("write", write, true)).toBeUndefined()
    expect(existsSync(record)).toBe(false)
  })
})

describe("fails open", () => {
  test.each([
    ["prints nothing", "import sys\nsys.stdin.read()\n"],
    ["exits 1", "import sys\nsys.stdin.read()\n"
      + "print('{\"hookSpecificOutput\": {\"additionalContext\": \"X\"}}')\nsys.exit(1)\n"],
    ["prints garbage", "import sys\nsys.stdin.read()\nprint('not json')\n"],
    ["prints JSON with no context", "import sys\nsys.stdin.read()\nprint('[1]')\n"],
    ["hangs past the timeout", HANG],
  ])("when the hook %s", async (_case, hook) => {
    const { result } = await load(hook, 300)
    expect(await result("write", write)).toBeUndefined()
  })

  test("when the interpreter cannot start", async () => {
    const { result } = await load("print('unreachable')\n")
    process.env.PATH = "/nonexistent"
    expect(await result("write", write)).toBeUndefined()
  })
})

describe("real hook end to end", () => {
  test("reports an undefined name on the written file", async () => {
    const repo = tempDir("edit-check-repo-")
    const git = spawnSync("git", ["init", "-q", "--template=", repo], { encoding: "utf8" })
    expect(git.status).toBe(0)
    writeFileSync(join(repo, "a.py"), "print(undefined_name)\n")
    const { result } = await load(readFileSync(HOOK, "utf8"))
    const context = (await result("write", { path: "a.py", content: "print(undefined_name)\n" }, false, repo))
      ?.additionalContext
    expect(context).toContain("a.py:1: F821")
  }, 20_000)
})
