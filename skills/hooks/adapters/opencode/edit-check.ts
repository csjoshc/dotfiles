// OpenCode (v2) adapter for lib/tools/edit_check.py: lint findings on the lines a file edit changed.
// All policy lives in the Python hook. This file only maps OpenCode's execute.after event to the
// hook's PostToolUse payload and appends its additionalContext to the result the model reads.
// Link it, do not copy:
//   ln -s ~/dotfiles/skills/hooks/adapters/opencode/edit-check.ts ~/.config/opencode/plugins/edit-check.ts
//
// Contract (OpenCode 2.2.3): ctx.tool.hook("execute.after", s => void | Promise) gets {tool, input,
// status, result: {output, content, metadata}}; the model reads result.content after the hook.
// Report only, so it fails open: a throw here would fail an edit that already happened.
import { spawn } from "node:child_process"
import { realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const TIMEOUT_MS = 15_000 // the hook's own budget, which it sizes its linter runs to
const HOOK = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "..", "lib", "tools", "edit_check.py")
const PYTHON = process.platform === "win32" ? ["py", "-3"] : ["python3"]
const EDIT_TOOLS = new Set(["edit", "write", "patch"])

/** The hook's additionalContext, or null for a clean edit or any failure to get an answer. */
function findings(payload: object): Promise<string | null> {
  const [cmd, ...args] = PYTHON
  return new Promise((resolve) => {
    const hook = spawn(cmd, [...args, HOOK], { stdio: ["pipe", "pipe", "ignore"], timeout: TIMEOUT_MS })
    let stdout = ""
    hook.stdout.setEncoding("utf8").on("data", (chunk: string) => { stdout += chunk })
    hook.on("error", () => resolve(null))
    hook.on("close", (status) => {
      if (status !== 0 || !stdout.trim()) return resolve(null)
      try {
        const text = JSON.parse(stdout)?.hookSpecificOutput?.additionalContext
        resolve(typeof text === "string" && text ? text : null)
      } catch {
        resolve(null)
      }
    })
    hook.stdin.on("error", () => {}) // a hook that exits unread closes the pipe; its exit decides
    hook.stdin.end(JSON.stringify(payload))
  })
}

export default {
  id: "edit-check",
  async setup(ctx: any) {
    ctx.tool.hook("execute.after", async (event: any) => {
      const tool = event?.tool
      const result = event?.result
      if (event?.status !== "completed" || !EDIT_TOOLS.has(tool) || typeof result !== "object" || !result) return
      const text = await findings({
        hook_event_name: "PostToolUse", tool_name: tool, tool_input: event.input, cwd: ctx.location?.directory,
      })
      if (!text) return
      // result.output is an object for these tools; content is the list the model reads.
      if (!Array.isArray(result.content)) result.content = []
      result.content.push({ type: "text", text })
    })
  },
}
