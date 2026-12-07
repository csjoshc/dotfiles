// OpenCode (v2) adapter for hooks/merge-gate.py: the plugin equivalent of the OMP extension.
// All policy lives in the Python gate. This file only maps OpenCode's execute.before event to
// the gate's payload and the gate's exit code to a thrown error, which OpenCode reports as a
// Tool.Error and no tool call runs. Link it, do not copy:
//   ln -s ~/dotfiles/skills/hooks/adapters/opencode/merge-gate.ts ~/.config/opencode/plugins/merge-gate.ts
//
// Contract (OpenCode 2.0.32, 2.2.3): ctx.tool.hook("execute.before", ({tool, input}) => void |
// Promise) runs for every tool call, including code-mode and MCP calls; a throw or a rejected
// promise blocks it. There is no fail-open switch here on purpose, so a missing interpreter or
// a broken gate also blocks.
import { spawn } from "node:child_process"
import { realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const TIMEOUT_MS = 5000 // the gate's own budget in every harness
const GATE = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "merge-gate.py")
const GUARD = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "worktree-guard.py")
const PYTHON = process.platform === "win32" ? ["py", "-3"] : ["python3"]
const SHELL = new Set(["shell", "bash"])
// Starting the gate costs 0.1-1 s on a loaded Mac, so only calls it could block start it: the
// gate's own early exit (GATED_WORD, SHELL_QUOTING, MCP_KNOWN), which merge-gate.test.ts pins.
const GATED_WORD = /git|gh|managed[_-]merge/
const SHELL_QUOTING = /\\\n|['"\\]/g
const GATED_MCP = ["create_or_update_file", "delete_file", "enable_auto_merge", "merge_pull_request",
  "pull_request_review_write", "push_files"]
const EDIT_TOOLS = new Set(["edit", "patch", "write"])

// The gate reads a shell command or an MCP name. OpenCode flattens MCP tools to
// <server>_<tool>, so every other tool is presented with the mcp__ prefix the gate expects;
// the gate then matches its known suffixes and ignores unrelated tools.
function gateName(tool: string): string {
  if (SHELL.has(tool)) return "Bash"
  // Code mode and MCP servers have both shown `server.tool` and `server_tool`; the gate
  // matches underscore suffixes, so flatten dots before qualifying the name.
  const flat = tool.replaceAll(".", "_")
  return flat.startsWith("mcp__") ? flat : `mcp__${flat}`
}

function mayBlock(name: string, input: any): boolean {
  if (name !== "Bash") return GATED_MCP.some((tool) => name.endsWith(`_${tool}`))
  const command = input?.command || input?.cmd
  return typeof command === "string" && GATED_WORD.test(command.replace(SHELL_QUOTING, ""))
}

/** Block reason from a hook script, or null to allow. Async, so the host's event loop keeps running. */
function verdict(script: string, label: string, payload: object): Promise<string | null> {
  const [cmd, ...args] = PYTHON
  return new Promise((resolve) => {
    const hook = spawn(cmd, [...args, script], { stdio: ["pipe", "ignore", "pipe"], timeout: TIMEOUT_MS })
    let stderr = ""
    hook.stderr.setEncoding("utf8").on("data", (chunk: string) => { stderr += chunk })
    hook.on("error", (error) => resolve(`BLOCKED [${label}]: the hook could not run (${error.message}).`))
    hook.on("close", (status, signal) => {
      if (status === 0) resolve(null)
      else if (signal) resolve(`BLOCKED [${label}]: the hook did not answer in time; retry the call.`)
      else resolve(stderr.trim() || `BLOCKED [${label}]: the hook exited ${status}.`)
    })
    hook.stdin.on("error", () => {}) // a hook that exits unread closes the pipe; its exit decides
    hook.stdin.end(JSON.stringify(payload))
  })
}

export default {
  id: "merge-gate",
  async setup(ctx: any) {
    ctx.tool.hook("execute.before", async (event: any) => {
      const tool = String(event.tool ?? "")
      const input = event.input ?? {}
      // The worktree guard owns file edits; the merge gate owns shell and MCP calls.
      if (EDIT_TOOLS.has(tool)) {
        const reason = await verdict(GUARD, "worktree-guard", { tool_name: tool, tool_input: input, cwd: ctx.location?.directory })
        if (reason) throw new Error(reason)
        return
      }
      const name = gateName(tool)
      if (!mayBlock(name, input)) return
      const reason = await verdict(GATE, "merge-gate", { tool_name: name, tool_input: input, cwd: ctx.location?.directory })
      if (reason) throw new Error(reason)
    })
  },
}
