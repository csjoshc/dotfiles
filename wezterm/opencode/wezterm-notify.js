// opencode (v2) plugin: flag this WezTerm pane the way the Claude Code hooks do.
// waiting = permission prompt or question; error = failed run; done = turn finished. Silent outside
// WezTerm, iTerm2 and a Rex pane.
//
// The background service is shared by every pane, so its own WEZTERM_PANE is stale. Each TUI hands
// the service its env per session, so we ask the session's own env which pane it lives in.
// A private server (`opencode --standalone`) runs inside the pane, so its own env is right.
// A Rex pane has no number to hand over: wezterm-notify writes to a tty. A private server runs inside
// the pane and finds it above itself; the shared service gets REX_BLOCK from the session's env, asks
// Rex for the block's shell and reads that process's tty. TERM_PROGRAM names Rex where a launcher that
// passes only approved variables has dropped REX_BLOCK, which only a private server can use.
import { execFile } from "node:child_process"
import { promisify } from "node:util"

const run = promisify(execFile)
// The override is for tests.
const NOTIFY = process.env.WEZTERM_NOTIFY_BIN ?? `${process.env.HOME}/.local/bin/wezterm-notify`
const MAX_DEPTH = 8

// Maps an opencode event type to a wezterm-notify verb, or null to ignore it.
export function verbFor(type) {
  switch (type) {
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
  }
  return session.id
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
  const pane = deps.service
    ? await deps.sessionPane(await rootID(ctx, session))
    : inRex() ? undefined : process.env.WEZTERM_PANE ?? process.env.ITERM_SESSION_ID
  if (paneId(pane) || rexBlock(pane)) await deps.notify(verb, pane)
  else if (!deps.service && inRex()) await deps.notify(verb)
}

// Resolve routing in the TUI's environment, not the shared service's startup terminal.
async function sessionPane(ctx, sessionID) {
  const api = async (op, params, body) => {
    const args = ["api", op, "--param", `location[directory]=${ctx.location.directory}`]
    for (const p of params) args.push("--param", p)
    if (body) args.push("-d", JSON.stringify(body))
    return JSON.parse((await run(process.execPath, args)).stdout).data
  }
  // A Rex pane answers with its block and the rex CLI's path, tab-separated: the path has spaces in it.
  const command = 'if [ "${HERDR_ENV-}" = 1 ]; then printf "\\n"; elif [ -n "${REX_BLOCK-}" ]; then printf "rex\\t%s\\t%s\\n" "$REX_BLOCK" "$(command -v rex)"; else printf "%s\\n" "${WEZTERM_PANE:-$ITERM_SESSION_ID}"; fi'
  const shell = await api("shell.create", [], { command, metadata: { sessionID } })
  for (let i = 0; i < 20; i++) {
    await new Promise((resolve) => setTimeout(resolve, 100))
    const { output } = await api("shell.output", [`id=${shell.id}`]).catch(() => ({}))
    if (output?.endsWith("\n")) return output.trim()
  }
}

const inRex = () => Boolean(process.env.REX_BLOCK) || process.env.TERM_PROGRAM === "rex"
const paneId = (pane) => /^\d+$/.test(pane ?? "") || (pane ?? "").includes(":")
const rexBlock = (pane) => (pane ?? "").startsWith("rex\t")

// The block's shell is the pane's own process, so its tty is the terminal the record has to reach.
async function rexTty(block, bin) {
  const { child } = JSON.parse((await run(bin || "rex", ["block", "call", "-b", block, "process"])).stdout)
  const tty = child?.pid && (await run("ps", ["-o", "tty=", "-p", String(child.pid)])).stdout.trim()
  // ps prints ?? for a process with no terminal.
  return tty && tty !== "??" ? `/dev/${tty}` : undefined
}

const notify = async (verb, pane) => {
  if (!pane) return run(NOTIFY, [verb])
  if (rexBlock(pane)) {
    const [, block, bin] = pane.split("\t")
    const tty = await rexTty(block, bin)
    return tty && run(NOTIFY, [verb], { env: { ...process.env, REX_BLOCK: block, REX_NOTIFY_TTY: tty } })
  }
  const env = { ...process.env, WEZTERM_PANE: pane }
  if ((pane ?? "").includes(":")) env.ITERM_SESSION_ID = pane
  return run(NOTIFY, [verb], { env })
}

export default {
  id: "wezterm-notify",
  async setup(ctx, deps = {}) {
    const service = process.argv.includes("--service")
    deps = { service, notify, sessionPane: (id) => sessionPane(ctx, id), ...deps }
    // Left in place, the stale pane would be what a session with no env of its own falls back to.
    if (deps.service) {
      delete process.env.WEZTERM_PANE
      delete process.env.ITERM_SESSION_ID
      delete process.env.REX_BLOCK
      for (const name of Object.keys(process.env)) {
        if (name.startsWith("HERDR_")) delete process.env[name]
      }
    } else if (process.env.HERDR_ENV === "1" ||
      (!process.env.WEZTERM_PANE && !process.env.ITERM_SESSION_ID && !inRex())) return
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
