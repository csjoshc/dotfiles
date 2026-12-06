// The OpenCode edit-check plugin hands edit_check.py's findings to the model on file edit results.
// Run with the runtime OpenCode itself uses: skills/hooks/adapters/test.sh (BUN_BE_BUN=1 opencode test on a compiled OpenCode)
import { afterEach, describe, expect, test } from "bun:test"
import { spawnSync } from "node:child_process"
import { existsSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs"
import { tmpdir } from "node:os"
import { join } from "node:path"
import { HANG, loadAdapter } from "../test-support"

const ADAPTER = join(import.meta.dir, "edit-check.ts")
const HOOK = join(import.meta.dir, "..", "..", "..", "..", "lib", "tools", "edit_check.py")  // link-ok: base package owns the repository tooling
const roots: string[] = []

afterEach(() => {
  delete process.env.EDIT_CHECK_RECORD
  for (const root of roots.splice(0)) rmSync(root, { recursive: true, force: true })
})

type Hook = (event: any) => Promise<void>

function tempDir(prefix: string) {
  const dir = mkdtempSync(join(tmpdir(), prefix))
  roots.push(dir)
  return dir
}

/** Loads a copy of `adapter` whose lib/tools/edit_check.py is `script`, and returns its hook. */
async function load(script: string, adapter = ADAPTER) {
  const { module: plugin, root } = await loadAdapter(adapter, "opencode", script, "edit_check.py", "lib/tools")
  roots.push(root)
  let hook: Hook = async () => {}
  await plugin.setup({
    location: { directory: root },
    tool: { hook: (name: string, fn: Hook) => { if (name === "execute.after") hook = fn } },
  })
  return { hook, root }
}

/** Points the stub at a fresh payload file; it stays absent unless the stub runs. */
function recorder() {
  const path = join(tempDir("edit-check-payload-"), "payload.json")
  process.env.EDIT_CHECK_RECORD = path
  return path
}

const context = (text: string) =>
  JSON.stringify({ hookSpecificOutput: { hookEventName: "PostToolUse", additionalContext: text } })
// Records its payload, then answers like edit_check.py does when it has findings.
const STUB = "import os, sys\nopen(os.environ['EDIT_CHECK_RECORD'], 'w').write(sys.stdin.read())\n"
  + `print(${JSON.stringify(context("X"))})\n`

const OUTPUT = { title: "a.py", diagnostics: {} } // these tools return an object, not a string

function completed(tool: string, input: object, content?: object[]) {
  return {
    tool, sessionID: "s", agent: "build", messageID: "m", id: "c", input, status: "completed",
    result: { output: { ...OUTPUT }, metadata: {}, ...(content ? { content } : {}) },
  }
}

describe("edit check", () => {
  test("appends the hook's context to a file edit", async () => {
    const record = recorder()
    const { hook, root } = await load(STUB)
    const input = { path: "/repo/a.py", content: "print(x)\n" }
    const event = completed("write", input, [{ type: "text", text: "Wrote file successfully." }])
    await hook(event)
    expect(event.result.content).toEqual([
      { type: "text", text: "Wrote file successfully." },
      { type: "text", text: "X" },
    ])
    expect(event.result.output).toEqual(OUTPUT)
    expect(JSON.parse(readFileSync(record, "utf8"))).toEqual({
      hook_event_name: "PostToolUse", tool_name: "write", tool_input: input, cwd: root,
    })
  })

  test("covers edit and patch", async () => {
    recorder()
    const { hook } = await load(STUB)
    const edit = completed("edit", { path: "/repo/a.py", oldString: "a", newString: "b" }, [])
    await hook(edit)
    expect(edit.result.content).toEqual([{ type: "text", text: "X" }])
    // A result with no content array gets one.
    const patch: any = completed("patch", { patchText: "*** Begin Patch\n*** Update File: a.py\n" })
    await hook(patch)
    expect(patch.result.content).toEqual([{ type: "text", text: "X" }])
  })

  test.each([
    completed("bash", { command: "ls" }, []),
    completed("read", { path: "/repo/a.py" }, []),
    { ...completed("edit", { path: "/repo/a.py", oldString: "a", newString: "b" }, []), status: "error" },
  ])("ignores other tools and failed edits: %j", async (event) => {
    const record = recorder()
    const { hook } = await load(STUB)
    const before = structuredClone(event)
    await hook(event)
    expect(existsSync(record)).toBe(false)
    expect(event).toEqual(before)
  })
})

describe("fails open", () => {
  // The real budget is 15 s; a copy with a short one keeps the hang case quick.
  async function loadShortTimeout(script: string) {
    const source = readFileSync(ADAPTER, "utf8")
    const short = source.replace(/const TIMEOUT_MS = [\d_]+/, "const TIMEOUT_MS = 300")
    expect(short).not.toBe(source)
    const adapter = join(tempDir("edit-check-short-"), "edit-check.ts")
    writeFileSync(adapter, short)
    return load(script, adapter)
  }

  test.each([
    ["prints nothing", "import sys\nsys.stdin.read()\n"],
    ["exits 1", `import sys\nsys.stdin.read()\nprint(${JSON.stringify(context("X"))})\nsys.exit(1)\n`],
    ["prints garbage", "import sys\nsys.stdin.read()\nprint('not json {')\n"],
    ["prints JSON without context", "import sys\nsys.stdin.read()\nprint('[1, 2]')\n"],
    ["hangs past the timeout", HANG],
  ])("leaves the event unchanged when the hook %s", async (_name, script) => {
    const { hook } = await loadShortTimeout(script)
    const event = completed("write", { path: "/repo/a.py", content: "x\n" }, [])
    const before = structuredClone(event)
    await expect(hook(event)).resolves.toBeUndefined()
    expect(event).toEqual(before)
  }, 5_000)

  test("leaves the event unchanged when the interpreter cannot start", async () => {
    const { hook } = await load(STUB)
    const path = process.env.PATH
    process.env.PATH = "/nonexistent"
    try {
      const event = completed("write", { path: "/repo/a.py", content: "x\n" }, [])
      const before = structuredClone(event)
      await expect(hook(event)).resolves.toBeUndefined()
      expect(event).toEqual(before)
    } finally {
      process.env.PATH = path
    }
  })
})

describe("real hook end to end", () => {
  test("reports an undefined name on the written file", async () => {
    const { hook } = await load(readFileSync(HOOK, "utf8"))
    const repo = tempDir("edit-check-repo-")
    const init = spawnSync("git", ["init", "-q", "--template=", repo], { encoding: "utf8" })
    expect(init.status).toBe(0)
    const file = join(repo, "a.py")
    writeFileSync(file, "print(undefined_name)\n")
    const event = completed("write", { path: file, content: "print(undefined_name)\n" }, [])
    await hook(event)
    expect(event.result.content).toHaveLength(1)
    expect((event.result.content as any)[0].text).toContain("F821")
  }, 20_000)
})
