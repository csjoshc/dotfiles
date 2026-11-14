// OMP extension: give this session an inbox av can post page requests to. omp has none of its
// own; sendUserMessage starts a turn when the session is idle and steers a running one.
// The socket takes Claude's one-line inbox format, so av posts to both harnesses the same way
// (av/avlib/harness.py). Linked into each profile by harness/apply.py omp.av.
// Checked on OMP 18.12.2: session_start, session_switch, session_shutdown, ctx.sessionManager.
import { spawn } from "node:child_process"
import { mkdirSync, rmSync } from "node:fs"
import net from "node:net"
import { homedir } from "node:os"
import { join } from "node:path"

const AV = process.env.AV_BIN ?? join(homedir(), ".local/bin/av")
const INBOXES = join(process.env.AV_STATE ?? join(homedir(), ".local/state/av"), "inbox")

// The same hook the other harnesses run. A reporter must never break the agent, so errors are
// dropped; detached, so the SessionEnd report outlives an omp that is exiting.
function report(event, session, extra = {}) {
  try {
    const hook = spawn(AV, ["hook", "agent", "--harness", "omp"], { stdio: ["pipe", "ignore", "ignore"], detached: true })
    hook.on("error", () => {})
    hook.stdin.on("error", () => {})
    hook.stdin.end(JSON.stringify({ hook_event_name: event, session_id: session, ...extra }))
    hook.unref()
  } catch {}
}

export default function avInbox(omp) {
  // OMP marks the shells it spawns with OMPCODE=1; an omp started there is not the pane's agent.
  if (process.env.OMPCODE === "1") return
  const path = join(INBOXES, `omp-${process.pid}.sock`)
  let server
  let current

  const listen = () => {
    mkdirSync(INBOXES, { recursive: true, mode: 0o700 })
    rmSync(path, { force: true }) // left by an earlier process with this pid
    server = net.createServer((conn) => {
      let lines = ""
      conn.setEncoding("utf8")
      conn.on("data", (chunk) => { lines += chunk })
      conn.on("error", () => {})
      conn.on("end", () => {
        for (const line of lines.split("\n")) {
          try {
            const text = JSON.parse(line)?.message?.content
            if (typeof text === "string" && text) omp.sendUserMessage(text)
          } catch {}
        }
      })
    })
    server.on("error", () => {})
    server.listen(path)
    server.unref() // an open inbox must not keep omp from exiting
  }

  const start = (_event, ctx) => {
    // Headless child runners share the pane's env; only the interactive session takes requests.
    if (!ctx.hasUI) return
    const session = ctx.sessionManager.getSessionId()
    if (!server) listen()
    if (current && current !== session) report("SessionEnd", current)
    current = session
    report("SessionStart", session, { cwd: ctx.cwd, pid: process.pid, socket: path })
  }
  omp.on("session_start", start)
  omp.on("session_switch", start) // /new, fork and resume change the session, not the process
  omp.on("session_shutdown", () => {
    if (current) report("SessionEnd", current)
    server?.close()
    rmSync(path, { force: true })
  })
}
