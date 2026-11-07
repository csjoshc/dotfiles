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
const send = (verb) => execFile(NOTIFY, [verb], { timeout: 3000 }, () => {})

export default function weztermNotify(omp, deps = { send }) {
  if (process.env.HERDR_ENV === "1") return
  // Headless child runners share the pane's env, so only an interactive session may flag it.
  const flag = (verb) => (_event, ctx) => ctx.hasUI && deps.send(verb)
  omp.on("tool_approval_requested", flag("waiting"))
  omp.on("plan_review_requested", flag("waiting"))
  omp.on("tool_execution_start", (e, ctx) => e.toolName === "ask" && flag("waiting")(e, ctx))
  omp.on("agent_end", (e, ctx) => {
    const verb = settledVerb(e)
    if (verb) flag(verb)(e, ctx)
  })
}
