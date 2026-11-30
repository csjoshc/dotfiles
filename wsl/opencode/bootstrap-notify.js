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

// A session's pane is a tmux pane or, outside tmux, a native WezTerm WSL pane that notifies
// through the bridge the frontend exports (bin/agent-notify.sh routes both the same way).
const ROUTING = ["TMUX", "TMUX_PANE", "WEZTERM_PANE", "WEZTERM_WSL_BRIDGE", "WEZTERM_AGENT_STATUS_DIR"]
const ABSOLUTE = /^\/[^\x00-\x1f\x7f]+$/

function targetFrom([tmux, tmuxPane, pane, bridge, statusDir]) {
  if (tmux) return { tmux, pane: tmuxPane }
  if (pane) return { pane, bridge, statusDir }
  return null
}

function validTarget(target) {
  if (target?.tmux !== undefined) {
    return /^\/[^\x00-\x1f\x7f]+,\d+,\d+$/.test(target.tmux) && /^%\d+$/.test(target.pane ?? "")
  }
  return /^\d+$/.test(target?.pane ?? "") && ABSOLUTE.test(target.bridge ?? "") &&
    ABSOLUTE.test(target.statusDir ?? "")
}

function targetEnv(target, service) {
  const env = { ...process.env }
  for (const name of ROUTING) delete env[name]
  // A shared service may have started in a Rex pane; bin/agent-notify.sh routes Rex ahead of the session's WezTerm pane.
  if (service) for (const name of ["REX_BLOCK", "TERM_PROGRAM"]) delete env[name]
  if (target.tmux) return { ...env, TMUX: target.tmux, TMUX_PANE: target.pane }
  return { ...env, WEZTERM_PANE: target.pane, WEZTERM_WSL_BRIDGE: target.bridge,
    WEZTERM_AGENT_STATUS_DIR: target.statusDir }
}

function environmentTarget() {
  if (process.env.HERDR_ENV === "1") return null
  return targetFrom(ROUTING.map(name => process.env[name]))
}

// The service's shell prints the routing fields of the TUI that owns the session, one per line;
// a Herdr pane prints one empty line, since Herdr owns attention there.
export const TARGET_QUERY = 'if [ "${HERDR_ENV-}" = 1 ]; then printf "\\n"; else printf "%s\\n"' +
  ROUTING.map(name => ` "\${${name}-}"`).join("") + "; fi"

export function parseTarget(output) {
  const fields = output.replaceAll("\r\n", "\n").split("\n")
  if (fields.length !== ROUTING.length + 1) return null
  const target = targetFrom(fields)
  return validTarget(target) ? target : null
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
    env: { ...targetEnv(target, deps.service), BOOTSTRAP_AGENT_NAME: 'OpenCode',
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
    command: TARGET_QUERY,
    metadata: { sessionID },
  })
  for (let attempt = 0; attempt < 20; attempt++) {
    await new Promise(resolve => setTimeout(resolve, 100))
    const { output } = await api("shell.output", [`id=${shell.id}`])
    if (output?.endsWith("\n")) return parseTarget(output)
  }
  return null
}

export default {
  id: "bootstrap-terminal-notify",
  async setup(ctx, deps = {}) {
    deps = { service: process.argv.includes("--service"),
      sessionTarget: id => sessionTarget(ctx, id), ...deps }
    if (deps.service) {
      for (const name of ROUTING) delete process.env[name]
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
