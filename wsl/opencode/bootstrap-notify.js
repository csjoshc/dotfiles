// OpenCode v2 terminal notifications. A shared service must resolve the session's
// own terminal environment for every event; its startup terminal may belong to someone else.
import { execFile } from "node:child_process"
import { promisify } from "node:util"

const run = promisify(execFile)
const NOTIFY = process.env.BOOTSTRAP_NOTIFY_BIN ?? `${process.env.HOME}/.local/bin/bootstrap-notify`

export function stateFor(type) {
  switch (type) {
    case "session.execution.started":
      return "processing"
    case "permission.asked":
    case "form.created":
    case "session.execution.failed":
      return "waiting"
    case "session.execution.succeeded":
      return "done"
    case "session.execution.interrupted":
      return "idle"
    default:
      return null
  }
}

function validTarget(target) {
  if (/^\/[^\x00-\x1f\x7f]+,\d+,\d+$/.test(target?.tmux ?? "") &&
      /^%\d+$/.test(target?.pane ?? "")) return true
  if (target?.tmux || target?.pane) return false
  const native = /^v1:[1-9]\d{0,9}:[1-9]\d{0,19}:\d{1,10}:([A-Za-z0-9{}_-]{1,128})$/.exec(target?.native ?? "")
  return Boolean(native && native[1] === target?.wtSession)
}

function environmentTarget() {
  if (process.env.HERDR_ENV === "1") return null
  return { tmux: process.env.TMUX, pane: process.env.TMUX_PANE,
    native: process.env.BOOTSTRAP_TERMINAL_TARGET, wtSession: process.env.WT_SESSION }
}

async function rootSession(ctx, session) {
  const seen = new Set()
  for (let depth = 0; session && depth < 8; depth++) {
    if (seen.has(session.id)) return null
    seen.add(session.id)
    if (!session.parentID) return session
    session = await ctx.session.get({ sessionID: session.parentID })
  }
  return null
}

export async function handle(ctx, deps, event) {
  const state = stateFor(event.type)
  const sessionID = event.data?.sessionID ?? event.data?.form?.sessionID
  if (!state || !sessionID) return
  const session = await ctx.session.get({ sessionID })
  if (!session || session.location?.directory !== ctx.location.directory) return
  if ((state === "done" || state === "idle") && session.parentID) return
  const root = await rootSession(ctx, session)
  if (!root) return
  const target = deps.service
    ? await deps.sessionTarget(root.id)
    : environmentTarget()
  if (!validTarget(target)) return
  const title = typeof root.title === 'string' ? root.title.replace(/[\x00-\x1f\x7f-\x9f]/g, '') : ''
  await run(NOTIFY, [state], {
    env: { ...process.env, TMUX: target.tmux ?? '', TMUX_PANE: target.pane ?? '',
      BOOTSTRAP_TERMINAL_TARGET: target.tmux ? '' : target.native ?? '',
      WT_SESSION: target.tmux ? '' : target.wtSession ?? '',
      BOOTSTRAP_AGENT_NAME: 'OpenCode',
      BOOTSTRAP_AGENT_TASK: Array.from(title).slice(0, 96).join('') },
    timeout: 3000,
  })
}

// The shell API's session metadata selects the environment supplied by that TUI.
// Query only routing fields; never return or log the whole environment.
async function sessionTarget(ctx, sessionID) {
  const api = async (operation, params = [], body) => {
    const args = ["api", operation, "--param", `location[directory]=${ctx.location.directory}`]
    for (const param of params) args.push("--param", param)
    if (body) args.push("-d", JSON.stringify(body))
    return JSON.parse((await run(process.execPath, args, { timeout: 3000 })).stdout).data
  }
  const shell = await api("shell.create", [], {
    command: 'if [ "${HERDR_ENV-}" = 1 ]; then printf "\\n"; else printf "%s\\n" "$TMUX" "$TMUX_PANE" "$BOOTSTRAP_TERMINAL_TARGET" "$WT_SESSION"; fi',
    metadata: { sessionID },
  })
  for (let attempt = 0; attempt < 20; attempt++) {
    await new Promise(resolve => setTimeout(resolve, 100))
    const { output } = await api("shell.output", [`id=${shell.id}`])
    if (output?.endsWith("\n")) {
      const fields = output.replaceAll("\r\n", "\n").split("\n")
      if (fields.length === 5) return { tmux: fields[0], pane: fields[1], native: fields[2], wtSession: fields[3] }
      return null
    }
  }
  return null
}

export default {
  id: "bootstrap-terminal-notify",
  async setup(ctx, deps = {}) {
    deps = { service: process.argv.includes("--service"),
      sessionTarget: id => sessionTarget(ctx, id), ...deps }
    if (deps.service) {
      delete process.env.TMUX
      delete process.env.TMUX_PANE
      delete process.env.BOOTSTRAP_TERMINAL_TARGET
      delete process.env.WT_SESSION
      for (const name of Object.keys(process.env)) {
        if (name.startsWith("HERDR_")) delete process.env[name]
      }
    } else if (!validTarget(environmentTarget())) return
    const stop = new AbortController()
    const task = (async () => {
      for await (const event of ctx.event.subscribe({ signal: stop.signal })) {
        await handle(ctx, deps, event).catch(() => {})
      }
    })().catch(() => {})
    return async () => { stop.abort(); await task }
  },
}
