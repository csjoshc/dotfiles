// OMP extension: flag this pane through wezterm-notify, like the Claude hooks and the opencode plugin.
// waiting = an approval, ask or plan review is open; error = the run failed; done = the turn finished.
// OMP runs inside the pane, so wezterm-notify finds it through the inherited env. Mac only; WSL
// uses wsl/omp/bootstrap-notify.js.
import { execFile } from "node:child_process"

const NOTIFY = process.env.WEZTERM_NOTIFY_BIN ?? `${process.env.HOME}/.local/bin/wezterm-notify`

// The verb for an agent_end event, or null when the turn is not over or was aborted.
export function settledVerb(event) {
  // 18.12.2 sends willContinue; RPC and newer payloads send isTerminal / yielded.
  if (event.willContinue || event.awaitingAsyncWork || event.isTerminal === false || event.yielded === false) return null
  const last = event.messages?.findLast((m) => m.role === "assistant")
  if (!last || last.stopReason === "aborted") return null
  return last.stopReason === "error" ? "error" : "done"
}

// A notifier must never break the agent, so errors and timeouts are dropped.
const send = (verb, payload) => {
  const child = execFile(NOTIFY, [verb], {
    timeout: 3000, env: { ...process.env, ORCA_STATUS_PROVIDER: "omp" },
  }, () => {})
  child.stdin.on("error", () => {})
  child.stdin.end(JSON.stringify(payload))
}

export default function weztermNotify(pi, deps = { send }) {
  // Headless child runners share the pane's env, so only an interactive session may flag it.
  const flag = (verb, name) => (event, ctx) => ctx.hasUI && deps.send(verb, {
    ...event, hook_event_name: name, session_id: ctx.sessionManager?.getSessionId?.(),
    hasUI: ctx.hasUI, ...(event.toolName ? { tool_name: event.toolName } : {}),
  })
  pi.on("before_agent_start", flag("lifecycle", "before_agent_start"))
  pi.on("tool_approval_requested", flag("waiting", "tool_approval_requested"))
  pi.on("plan_review_requested", flag("waiting", "plan_review_requested"))
  pi.on("tool_execution_start", (e, ctx) => e.toolName === "ask" && flag("waiting", "tool_execution_start")(e, ctx))
  pi.on("agent_end", (e, ctx) => {
    const verb = settledVerb(e)
    if (verb) flag(verb, "agent_end")(e, ctx)
  })
}
