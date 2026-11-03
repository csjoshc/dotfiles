// Run: node wezterm/omp/notify_test.mjs
import assert from "node:assert/strict"
import extension, { settledVerb } from "./wezterm-notify.js"

const msg = (stopReason) => ({ messages: [{ role: "assistant", stopReason }] })
assert.equal(settledVerb(msg("stop")), "done")
assert.equal(settledVerb(msg("error")), "error")
assert.equal(settledVerb(msg("aborted")), null)
assert.equal(settledVerb({ ...msg("stop"), willContinue: true }), null)
assert.equal(settledVerb({ ...msg("stop"), isTerminal: false }), null)
assert.equal(settledVerb({ messages: [] }), null)

const handlers = {}
const sent = []
extension({ on: (name, fn) => (handlers[name] = fn) }, { send: (v) => sent.push(v) })
const ui = { hasUI: true }
handlers.tool_approval_requested({ toolCallId: "1" }, ui)
handlers.tool_execution_start({ toolName: "bash" }, ui)
handlers.tool_execution_start({ toolName: "ask" }, ui)
handlers.plan_review_requested({ reviewId: "p" }, { hasUI: false })
handlers.agent_end(msg("stop"), ui)
handlers.agent_end(msg("error"), ui)
handlers.agent_end(msg("stop"), { hasUI: false })
assert.deepEqual(sent, ["waiting", "waiting", "done", "error"])
console.log("OMP NOTIFY TEST: ok")
