// OMP interactive lifecycle notifications. Headless child runners share the
// terminal environment, so they must not overwrite the owning pane's state.
import { execFile } from "node:child_process"
import { promisify } from "node:util"
import { openSync, writeSync, closeSync, constants } from "node:fs"
import { randomBytes } from "node:crypto"

const run = promisify(execFile)
const NOTIFY = process.env.BOOTSTRAP_NOTIFY_BIN ?? `${process.env.HOME}/.local/bin/bootstrap-notify`

async function deliver(state, ctx, agentName, task, focus, observation) {
  if (!ctx.hasUI) return
  // Notification failure must never interrupt agent execution.
  try {
    await run(NOTIFY, [state], {
      timeout: 3000, env: { ...process.env, BOOTSTRAP_AGENT_NAME: agentName, BOOTSTRAP_AGENT_TASK: task,
        BOOTSTRAP_TERMINAL_FOCUS: focus, BOOTSTRAP_AGENT_OBSERVATION: observation },
    })
  } catch {} // execFile can throw before returning a promise as well as reject it.
}

export default function bootstrapTerminalNotify(omp) {
  if (process.env.HERDR_ENV === "1") return
  const pending = new Set()
  let lastState, observation, unsubscribe, focusEnabled = false
  let terminalFocus = 'unknown'
  let delivery = Promise.resolve()
  function notify(state, ctx, agentName = 'OMP') {
    if (!ctx.hasUI) return Promise.resolve()
    if (state !== lastState) {
      observation = `v1:${state}:${Date.now()}:${randomBytes(8).toString('hex')}`
    }
    lastState = state
    let task = ''
    if (agentName) {
      try {
        const name = omp.getSessionName?.()
        if (typeof name === 'string') {
          task = Array.from(name.replace(/^OMP \| /, '').replace(/[\x00-\x1f\x7f-\x9f]/g, '')).slice(0, 96).join('')
        }
      } catch {} // Optional title metadata cannot interrupt a lifecycle hook.
    }
    // Focus input and lifecycle callbacks can overlap. Preserve event order.
    const focus = focusEnabled ? terminalFocus : 'unknown'
    const eventObservation = observation
    delivery = delivery.then(() => deliver(state, ctx, agentName, task, focus, eventObservation))
    return delivery
  }
  function focusMode(enabled) {
    let fd
    try {
      fd = openSync('/dev/tty', constants.O_WRONLY | constants.O_NOCTTY)
      writeSync(fd, enabled ? '\x1b[?1004h' : '\x1b[?1004l')
      return true
    } catch { return false }
    finally { if (fd !== undefined) closeSync(fd) }
  }
  function stopFocus() {
    unsubscribe?.()
    unsubscribe = undefined
    if (focusEnabled) focusMode(false)
    focusEnabled = false
    terminalFocus = 'unknown'
    process.removeListener('exit', stopFocus)
  }
  function resetSession(ctx) {
    if (!ctx.hasUI) return
    lastState = undefined
    pending.clear()
    const review = ctx.getPendingPlanReview?.()
    if (typeof review?.reviewId === 'string') pending.add(`plan:${review.reviewId}`)
    const state = pending.size ? 'waiting' : ctx.isIdle?.() === false ? 'processing' : 'idle'
    return notify(state, ctx)
  }
  omp.on('session_switch', (_event, ctx) => resetSession(ctx))
  omp.on('session_branch', (_event, ctx) => resetSession(ctx))
  omp.on('session_tree', (_event, ctx) => resetSession(ctx))
  omp.on('session_start', (_event, ctx) => {
    if (!ctx.hasUI) return
    stopFocus()
    const startup = resetSession(ctx)
    if (!process.env.WT_SESSION || process.env.TMUX ||
        typeof ctx.ui?.onTerminalInput !== 'function') return startup
    if (!focusMode(true)) return startup
    focusEnabled = true
    unsubscribe = ctx.ui.onTerminalInput(data => {
      if (data !== '\x1b[I' && data !== '\x1b[O') return
      terminalFocus = data === '\x1b[I' ? 'focused' : 'unfocused'
      if (data === '\x1b[I' && ['waiting', 'done', 'error'].includes(lastState)) {
        void notify('clear', ctx)
      }
      return { consume: true }
    })
    process.once('exit', stopFocus)
    return startup
  })
  omp.on('session_shutdown', async (_event, ctx) => {
    stopFocus()
    if (ctx?.hasUI) await notify('clear', ctx, '')
  })
  async function begin(key, ctx) {
    if (!ctx.hasUI) return
    pending.add(key)
    await notify("waiting", ctx)
  }
  async function end(key, ctx) {
    if (!ctx.hasUI || !pending.delete(key) || pending.size) return
    await notify("processing", ctx)
  }
  omp.on("agent_start", async (_event, ctx) => {
    if (!ctx.hasUI) return
    pending.clear()
    await notify("processing", ctx)
  })
  omp.on("tool_approval_requested", async (event, ctx) => {
    await begin(`approval:${event.toolCallId}`, ctx)
  })
  omp.on("tool_approval_resolved", async (event, ctx) => {
    await end(`approval:${event.toolCallId}`, ctx)
  })
  omp.on("tool_execution_start", async (event, ctx) => {
    if (event.toolName === "ask") await begin(`ask:${event.toolCallId}`, ctx)
  })
  omp.on("tool_execution_end", async (event, ctx) => {
    if (event.toolName === "ask") await end(`ask:${event.toolCallId}`, ctx)
  })
  omp.on("plan_review_requested", async (event, ctx) => {
    await begin(`plan:${event.reviewId}`, ctx)
  })
  omp.on("plan_review_resolved", async (event, ctx) => {
    await end(`plan:${event.reviewId}`, ctx)
  })
  omp.on("agent_end", async (event, ctx) => {
    // Extension events in 18.12.2 use willContinue; RPC/newer payloads can
    // describe the same unfinished settle with isTerminal/yielded instead.
    if (event.willContinue || event.awaitingAsyncWork ||
        event.isTerminal === false || event.yielded === false) return
    if (ctx.hasUI) pending.clear()
    const last = event.messages?.findLast(message => message.role === "assistant")
    if (!last) return
    if (last.stopReason === "aborted") { await notify("idle", ctx); return }
    if (last.stopReason === "error") { await notify("error", ctx); return }
    await notify("done", ctx)
  })
}
