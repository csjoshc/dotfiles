// opencode (v2) plugin: flag this WezTerm pane the way the Claude Code hooks do.
// waiting = permission prompt or question; error = failed run; done = turn finished. Silent outside WezTerm.
//
// The background service is shared by every pane, so its own WEZTERM_PANE is stale. Each TUI hands
// the service its env per session, so we ask the session's own env which pane it lives in.
// A private server (`opencode --standalone`) runs inside the pane, so its own env is right.
import { execFile } from "node:child_process"
import { promisify } from "node:util"

const run = promisify(execFile)
// The override is for tests.
const NOTIFY = process.env.WEZTERM_NOTIFY_BIN ?? `${process.env.HOME}/.local/bin/wezterm-notify`
const MAX_DEPTH = 8

// Maps an opencode event type to a wezterm-notify verb, or null to ignore it.
export function verbFor(type) {
  switch (type) {
    case "session.execution.started":
      return "lifecycle"
    case "permission.asked":
    case "form.created":
      return "waiting"
    case "session.execution.failed":
      return "error"
    case "session.execution.succeeded":
      return "done"
    default:
      return null
  }
}

async function rootID(ctx, session) {
  for (let i = 0; session.parentID && i < MAX_DEPTH; i++) {
    session = await ctx.session.get({ sessionID: session.parentID })
    if (!session) return
  }
  return session.parentID ? undefined : session.id
}

function nativePayload(event, root, verb) {
  return {
    ...event.data, sessionID: root, parentID: "",
    hook_event_name: verb === "lifecycle" ? "SessionBusy" : verb === "waiting"
      ? event.type === "form.created" ? "AskUserQuestion" : "PermissionRequest"
      : "SessionIdle",
    ...(verb === "lifecycle" ? { root_state: "working" } : verb === "waiting" ? {} : { root_state: "done" }),
    ...(verb === "error" ? { root_turn_error_name: event.data?.error?.name || "ExecutionError" } : {}),
  }
}

// Every open directory loads its own copy of this plugin and each copy sees every event, so only
// the copy for the session's directory acts.
export async function handle(ctx, deps, event) {
  const verb = verbFor(event.type)
  const sessionID = event.data?.sessionID ?? event.data?.form?.sessionID
  if (!verb || !sessionID) return
  const session = await ctx.session.get({ sessionID })
  if (!session || session.location?.directory !== ctx.location.directory) return
  // Sub-agents finish mid-task; only the top-level session means done.
  if (verb === "done" && session.parentID) return
  // A sub-agent has no env of its own, so ask its top-level session which pane it is in.
  const root = await rootID(ctx, session)
  if (!root) return
  const pane = deps.service
    ? await deps.sessionPane(root)
    : process.env.ORCA_PANE_KEY ? "orca"
    : process.env.WEZTERM_PANE ?? process.env.ITERM_SESSION_ID
  if (pane === "orca") {
    if ((verb === "error" || verb === "lifecycle") && session.parentID) return
    const payload = nativePayload(event, root, verb)
    if (deps.service) await deps.sessionNotify(root, verb, payload)
    else await deps.notify(verb, undefined, payload)
    return
  }
  if (verb === "lifecycle") return
  if (paneId(pane)) await deps.notify(verb, pane)
}

async function api(ctx, op, params, body) {
  const args = ["api", op, "--param", `location[directory]=${ctx.location.directory}`]
  for (const p of params) args.push("--param", p)
  if (body) args.push("-d", JSON.stringify(body))
  return JSON.parse((await run(process.execPath, args, { timeout: 3000 })).stdout).data
}

const quote = (value) => `'${String(value).replaceAll("'", "'\\''")}'`

export async function sessionNotify(ctx, sessionID, verb, payload, request = api) {
  const command = `printf '%s' ${quote(JSON.stringify(payload))} | ORCA_STATUS_PROVIDER=opencode ${quote(NOTIFY)} ${quote(verb)}`
  await request(ctx, "shell.create", [], { command, metadata: { sessionID } })
}

// Runs `echo $WEZTERM_PANE` as a shell owned by the session, which gets the env its TUI sent.
async function sessionPane(ctx, sessionID) {
  const command = 'if [ -n "$ORCA_PANE_KEY" ]; then echo orca; else echo "${WEZTERM_PANE:-$ITERM_SESSION_ID}"; fi'
  const shell = await api(ctx, "shell.create", [], { command, metadata: { sessionID } })
  for (let i = 0; i < 20; i++) {
    await new Promise((resolve) => setTimeout(resolve, 100))
    const { output } = await api(ctx, "shell.output", [`id=${shell.id}`]).catch(() => ({}))
    if (output?.endsWith("\n")) return output.trim()
  }
}

const paneId = (pane) => /^\d+$/.test(pane ?? "") || (pane ?? "").includes(":")

const notify = (verb, pane, payload) => {
  if (payload) return new Promise((resolve, reject) => {
    const child = execFile(NOTIFY, [verb], {
      timeout: 3000, env: { ...process.env, ORCA_STATUS_PROVIDER: "opencode" },
    }, (error) => error ? reject(error) : resolve())
    child.stdin.on("error", () => {})
    child.stdin.end(JSON.stringify(payload))
  })
  const env = { ...process.env, WEZTERM_PANE: pane }
  delete env.ORCA_PANE_KEY
  if ((pane ?? "").includes(":")) env.ITERM_SESSION_ID = pane
  return run(NOTIFY, [verb], { env })
}

export default {
  id: "wezterm-notify",
  async setup(ctx, deps = {}) {
    const service = process.argv.includes("--service")
    deps = {
      service, notify, sessionPane: (id) => sessionPane(ctx, id),
      sessionNotify: (id, verb, payload) => sessionNotify(ctx, id, verb, payload), ...deps,
    }
    // Left in place, the stale pane would be what a session with no env of its own falls back to.
    if (deps.service) {
      delete process.env.WEZTERM_PANE
      delete process.env.ITERM_SESSION_ID
    } else if (!process.env.WEZTERM_PANE && !process.env.ITERM_SESSION_ID && !process.env.ORCA_PANE_KEY) return
    const stop = new AbortController()
    void (async () => {
      for await (const event of ctx.event.subscribe({ signal: stop.signal })) {
        // A notifier must never break the event loop.
        await handle(ctx, deps, event).catch(() => {})
      }
    })()
    return () => stop.abort()
  },
}
