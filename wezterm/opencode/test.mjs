// Run: node wezterm/opencode/test.mjs
import assert from "node:assert/strict"
import plugin, { verbFor } from "./wezterm-notify.js"

assert.equal(verbFor("permission.asked"), "waiting")
assert.equal(verbFor("form.created"), "waiting")
assert.equal(verbFor("session.execution.failed"), "error")
assert.equal(verbFor("session.execution.succeeded"), "done")
assert.equal(verbFor("session.execution.interrupted"), null)
assert.equal(verbFor("session.idle"), null)
assert.equal(verbFor("session.step.ended"), null)
assert.equal(plugin.id, "wezterm-notify")
// The terminal this runs in must not pick the route.
for (const name of ["TERM_PROGRAM", "REX_BLOCK", "ITERM_SESSION_ID", "HERDR_ENV"]) delete process.env[name]

const DIR = "/work/a"
const sessions = {
  top: { id: "top", location: { directory: DIR } },
  child: { id: "child", parentID: "top", location: { directory: DIR } },
  grandchild: { id: "grandchild", parentID: "child", location: { directory: DIR } },
  elsewhere: { id: "elsewhere", location: { directory: "/work/b" } },
}
const settle = () => new Promise((r) => setTimeout(r, 20))

// Runs the plugin over `events` and returns what it flagged and which sessions it looked up.
async function drive(events, { env, ...deps }) {
  if (env === undefined) delete process.env.WEZTERM_PANE
  else process.env.WEZTERM_PANE = env
  const ctx = {
    location: { directory: DIR },
    session: { get: async ({ sessionID }) => sessions[sessionID] },
    event: { subscribe: async function* () { yield* events } },
  }
  const flagged = []
  const lookups = []
  await plugin.setup(ctx, {
    notify: (verb, pane) => flagged.push([verb, pane]),
    sessionPane: (id) => (lookups.push(id), deps.panes?.[id]),
    ...deps,
  })
  await settle()
  return { flagged, lookups }
}
const ev = (type, sessionID) => ({ type, data: { sessionID } })

// Service mode: the pane comes from the session's env; its own WEZTERM_PANE is stale and dropped.
let r = await drive(
  [
    ev("session.execution.succeeded", "top"),
    ev("session.execution.succeeded", "child"),
    ev("permission.asked", "grandchild"),
    { type: "form.created", data: { form: { sessionID: "child" } } },
    ev("session.execution.failed", "top"),
    ev("session.step.ended", "top"),
    ev("permission.asked", "elsewhere"),
  ],
  { service: true, env: "99", panes: { top: "7" } },
)
assert.deepEqual(r.flagged, [["done", "7"], ["waiting", "7"], ["waiting", "7"], ["error", "7"]])
assert.deepEqual([...new Set(r.lookups)], ["top"], "sub-agents resolve through the top-level session")
assert.equal(process.env.WEZTERM_PANE, undefined, "stale service pane must not stay in process.env")

// Never flag a guess: no env, a non-numeric value, an unknown session or a lookup error do nothing.
for (const panes of [{}, { top: "" }, { top: "abc" }, { top: "7; rm -rf /" }]) {
  r = await drive([ev("session.execution.succeeded", "top")], { service: true, panes })
  assert.deepEqual(r.flagged, [], JSON.stringify(panes))
}
r = await drive([ev("session.execution.succeeded", "nope")], { service: true, panes: { nope: "7" } })
assert.deepEqual(r.flagged, [])
r = await drive([ev("session.execution.succeeded", "top"), ev("permission.asked", "top")], {
  service: true,
  sessionPane: async () => { throw new Error("api down") },
})
assert.deepEqual(r.flagged, [], "a failing lookup must not break the loop")

// The pane is looked up per event, so a session resumed in another pane is flagged there.
const moved = { top: "7" }
r = await drive([ev("permission.asked", "top")], { service: true, panes: moved })
moved.top = "8"
const again = await drive([ev("permission.asked", "top")], { service: true, panes: moved })
assert.deepEqual([r.flagged, again.flagged], [[["waiting", "7"]], [["waiting", "8"]]])

// Standalone: numeric WezTerm pane or an iTerm session id both flag.
r = await drive([ev("session.execution.succeeded", "top"), ev("session.execution.succeeded", "child")], {
  service: false,
  env: "5",
})
assert.deepEqual(r.flagged, [["done", "5"]])
assert.deepEqual(r.lookups, [], "standalone never asks the session env")
assert.equal(process.env.WEZTERM_PANE, "5")
r = await drive([ev("session.execution.succeeded", "top")], { service: false, env: "w0t1p0:ABC" })
assert.deepEqual(r.flagged, [["done", "w0t1p0:ABC"]], "iTerm session ids are accepted")

// Outside a terminal nothing subscribes.
r = await drive([ev("session.execution.succeeded", "top")], { service: false })
assert.deepEqual(r.flagged, [])

// A Rex pane has no id to pass; only a private server, which runs inside the pane, flags it.
process.env.REX_BLOCK = "block:1"
r = await drive([ev("permission.asked", "top"), ev("session.execution.succeeded", "child")], { service: false })
assert.deepEqual(r.flagged, [["waiting", undefined]])
r = await drive([ev("permission.asked", "top")], { service: true, panes: {} })
assert.deepEqual(r.flagged, [], "a session with no env of its own flags nothing")
// The shared service learns the block from the session's env, so a sub-agent flags its top-level pane.
const rexPane = "rex\tblock:7\t/opt/rex bin/rex"
r = await drive([ev("session.execution.succeeded", "top"), ev("permission.asked", "grandchild")], { service: true, panes: { top: rexPane } })
assert.deepEqual(r.flagged, [["done", rexPane], ["waiting", rexPane]])
assert.equal(process.env.REX_BLOCK, undefined, "the service drops the REX_BLOCK it started with")
// A WezTerm pane id inherited from wherever Rex was started does not outrank the Rex pane.
process.env.REX_BLOCK = "block:1"
r = await drive([ev("session.execution.succeeded", "top")], { service: false, env: "99" })
assert.deepEqual(r.flagged, [["done", undefined]])
delete process.env.REX_BLOCK
process.env.TERM_PROGRAM = "rex"
r = await drive([ev("session.execution.failed", "top")], { service: false })
assert.deepEqual(r.flagged, [["error", undefined]], "TERM_PROGRAM names Rex when REX_BLOCK was dropped")
console.log("OPENCODE PLUGIN TEST: ok")
