// OMP extension: report working, blocked and idle to the Herdr pane OMP runs in.
// Herdr 0.9.5 identifies omp but has no screen manifest or override for it, so without reports
// the pane reads idle forever. Linked by harness/apply.py omp.herdr instead of Herdr's own
// installer, which would be a second writer of agent config. Inert outside Herdr.
import net from "node:net"

const { HERDR_ENV, HERDR_SOCKET_PATH: socketPath, HERDR_PANE_ID: paneId } = process.env
// Each report is its own connection, so Herdr orders them by seq. Time-based, so a later omp in
// the same pane outranks the last one's reports.
let seq = Date.now() * 1000

// A reporter must never break the agent, so errors and timeouts are dropped.
function report(state) {
  const request = { id: `dotfiles:omp:${++seq}`, method: "pane.report_agent",
    params: { pane_id: paneId, source: "dotfiles:omp", agent: "omp", state, seq } }
  try {
    const socket = net.createConnection(socketPath, () => socket.write(`${JSON.stringify(request)}\n`))
    socket.setTimeout(2000, () => socket.destroy())
    socket.on("data", () => socket.destroy())
    socket.on("error", () => {})
    socket.unref()
  } catch {}
}

export default function herdrState(omp) {
  // OMP marks the shells it spawns with OMPCODE=1; an omp started there is not the pane's agent.
  if (HERDR_ENV !== "1" || !socketPath || !paneId || process.env.OMPCODE === "1") return
  const pending = new Set()
  let last
  // Headless child runners share the pane's env, so only an interactive session may report.
  const set = (ctx, state) => {
    if (!ctx.hasUI || state === last) return
    last = state
    report(state)
  }
  const begin = (ctx, key) => { if (ctx.hasUI) { pending.add(key); set(ctx, "blocked") } }
  const end = (ctx, key) => { if (pending.delete(key) && !pending.size) set(ctx, "working") }
  omp.on("session_start", (_e, ctx) => {
    if (ctx.hasUI) pending.clear()
    set(ctx, ctx.isIdle?.() === false ? "working" : "idle")
  })
  omp.on("agent_start", (_e, ctx) => { if (ctx.hasUI) pending.clear(); set(ctx, "working") })
  omp.on("tool_approval_requested", (e, ctx) => begin(ctx, `approval:${e.toolCallId}`))
  omp.on("tool_approval_resolved", (e, ctx) => end(ctx, `approval:${e.toolCallId}`))
  omp.on("plan_review_requested", (e, ctx) => begin(ctx, `plan:${e.reviewId}`))
  omp.on("plan_review_resolved", (e, ctx) => end(ctx, `plan:${e.reviewId}`))
  omp.on("tool_execution_start", (e, ctx) => e.toolName === "ask" && begin(ctx, `ask:${e.toolCallId}`))
  omp.on("tool_execution_end", (e, ctx) => e.toolName === "ask" && end(ctx, `ask:${e.toolCallId}`))
  omp.on("agent_end", (e, ctx) => {
    // 18.12.2 sends willContinue; RPC and newer payloads send isTerminal / yielded.
    if (e.willContinue || e.awaitingAsyncWork || e.isTerminal === false || e.yielded === false) return
    if (ctx.hasUI) pending.clear()
    // Herdr has no failed state: an error or abort settles to idle, which it shows as done if unseen.
    set(ctx, "idle")
  })
}
