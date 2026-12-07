// OMP adapter for lib/tools/edit_check.py: lint findings on the lines an edit changed, as model context.
// All policy lives in the Python hook. This file only translates OMP's tool_result event into the
// hook's PostToolUse payload and its additionalContext back. Link it, do not copy:
//   ln -s ~/dotfiles/skills/hooks/adapters/omp/edit-check.ts ~/.omp/agent/extensions/edit-check.ts
// Contract (checked on OMP 18.12.2): event {toolName, input, isError}, ctx.cwd; a returned
// additionalContext is added for the model. Returning content would replace the tool result.
// Unlike merge-gate.ts this fails open: every failure below returns nothing, so the edit stands.
import { spawn } from "node:child_process";
import { realpathSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import type { ExtensionAPI } from "@oh-my-pi/pi-coding-agent";

const TIMEOUT_MS = 15_000; // the hook's own budget in every harness; OMP waits 30 s per handler
const HOOK = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "..", "lib", "tools", "edit_check.py");
const PYTHON = process.platform === "win32" ? ["py", "-3"] : ["python3"];
const FILE_TOOLS = new Set(["edit", "write", "ast_edit"]);

/** The hook's additionalContext, or undefined on no findings or any failure. */
function context(payload: object, timeoutMs: number): Promise<string | undefined> {
  const [cmd, ...args] = PYTHON;
  return new Promise((resolve) => {
    const hook = spawn(cmd, [...args, HOOK], { stdio: ["pipe", "pipe", "ignore"], timeout: timeoutMs });
    let stdout = "";
    hook.stdout.setEncoding("utf8").on("data", (chunk: string) => { stdout += chunk; });
    hook.on("error", () => resolve(undefined));
    hook.on("close", (status) => {
      if (status !== 0) return resolve(undefined); // a timeout kill closes with status null
      try {
        const text = JSON.parse(stdout)?.hookSpecificOutput?.additionalContext;
        resolve(typeof text === "string" && text ? text : undefined);
      } catch {
        resolve(undefined); // empty or garbled output
      }
    });
    hook.stdin.on("error", () => {}); // a hook that exits unread closes the pipe
    hook.stdin.end(JSON.stringify(payload));
  });
}

// OMP calls the factory with omp alone; timeoutMs lets the tests shorten the hang case.
export default function editCheck(omp: ExtensionAPI, timeoutMs = TIMEOUT_MS) {
  omp.on("tool_result", async (event, ctx) => {
    if (event.isError || !FILE_TOOLS.has(event.toolName)) return;
    const additionalContext = await context({
      hook_event_name: "PostToolUse",
      tool_name: event.toolName,
      tool_input: event.input,
      cwd: ctx.cwd,
    }, timeoutMs);
    if (additionalContext) return { additionalContext };
  });
}
