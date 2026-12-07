// OMP adapter for hooks/merge-gate.py: the reference for other harnesses.
// All policy lives in the Python gate. This file only translates OMP's tool_call event into
// the gate's payload and the gate's exit code back into a block. Link it, do not copy:
//   ln -s ~/dotfiles/skills/hooks/adapters/omp/merge-gate.ts ~/.omp/agent/extensions/merge-gate.ts
// Contract (checked on OMP 18.12.2 and 18.15.0): event {toolName, toolCallId, input}, ctx.cwd; return {block, reason};
// a throw or a timeout also blocks the call, so every failure below fails closed.
import { spawn } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

const TIMEOUT_MS = 5000; // the gate's own budget in every harness
const GATE = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "merge-gate.py");
const GUARD = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "worktree-guard.py");
const PYTHON = process.platform === "win32" ? ["py", "-3"] : ["python3"];
// Starting the gate costs 0.1-1 s on a loaded Mac, so only calls it could block start it: the
// gate's own early exit (GATED_WORD, SHELL_QUOTING, MCP_KNOWN), which merge-gate.test.ts pins.
const GATED_WORD = /git|gh|managed[_-]merge/;
const SHELL_QUOTING = /\\\n|['"\\]/g;
const GATED_MCP = ["create_or_update_file", "delete_file", "enable_auto_merge", "merge_pull_request",
  "pull_request_review_write", "push_files"];
const EDIT_TOOLS = new Set(["ast_edit", "edit", "write"]);

function mayBlock(shell: boolean, toolName: string, input: any): boolean {
  if (!shell) return GATED_MCP.some((tool) => toolName.endsWith(`_${tool}`));
  const command = input?.command || input?.cmd;
  return typeof command === "string" && GATED_WORD.test(command.replace(SHELL_QUOTING, ""));
}

/** Block reason from a hook script, or null to allow. Async, so the host's event loop keeps running. */
function verdict(script: string, label: string, payload: object): Promise<string | null> {
  const [cmd, ...args] = PYTHON;
  return new Promise((resolve) => {
    const hook = spawn(cmd, [...args, script], { stdio: ["pipe", "ignore", "pipe"], timeout: TIMEOUT_MS });
    let stderr = "";
    hook.stderr.setEncoding("utf8").on("data", (chunk: string) => { stderr += chunk; });
    hook.on("error", (error) => resolve(`${label} could not run: ${error.message}`));
    hook.on("close", (status, signal) => {
      if (status === 0) resolve(null);
      else if (signal) resolve(`${label} did not answer in time; retry the call`);
      else resolve(stderr.trim() || `${label} exited ${status}`);
    });
    hook.stdin.on("error", () => {}); // a hook that exits unread closes the pipe; its exit decides
    hook.stdin.end(JSON.stringify(payload));
  });
}

export default function mergeGate(omp: ExtensionAPI) {
  omp.on("tool_call", async (event, ctx) => {
    // The worktree guard owns file edits; the merge gate owns shell and MCP calls.
    const payload = { tool_name: event.toolName, tool_input: event.input, cwd: ctx.cwd };
    if (EDIT_TOOLS.has(event.toolName)) {
      const reason = await verdict(GUARD, "worktree-guard", payload);
      if (reason) return { block: true, reason };
      return;
    }
    const shell = event.toolName === "bash";
    if (!shell && !event.toolName.startsWith("mcp__")) return; // MCP tools are mcp__<server>_<tool>
    if (!mayBlock(shell, event.toolName, event.input)) return;
    const reason = await verdict(GATE, "merge-gate", {
      tool_name: shell ? "Bash" : event.toolName,
      tool_input: event.input,
      cwd: ctx.cwd,
    });
    if (reason) return { block: true, reason };
  });
}
