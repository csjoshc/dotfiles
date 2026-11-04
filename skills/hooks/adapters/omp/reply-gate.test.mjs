// Run: node skills/hooks/adapters/omp/reply-gate.test.mjs
import assert from "node:assert/strict"
import extension, { replyText, verdict } from "./reply-gate.js"

const reply = (text, stopReason = "stop") => ({ messages: [{ role: "assistant", stopReason, content: [{ type: "text", text }] }] })
assert.equal(replyText(reply("hi there")), "hi there")
assert.equal(replyText({ messages: [{ role: "assistant", stopReason: "stop", content: "plain" }] }), "plain")
assert.equal(replyText(reply("cut off", "aborted")), null)
assert.equal(replyText({ messages: [] }), null)

const words = (n) => Array(n).fill("word").join(" ")
assert.equal(verdict({ last_assistant_message: words(5), stop_hook_active: false }), null)
assert.match(verdict({ last_assistant_message: words(5000), stop_hook_active: false }), /cap is \d+/)

function session(answers) {
  const handlers = {}
  const sent = []
  extension({ on: (name, fn) => (handlers[name] = fn), sendUserMessage: (...a) => sent.push(a) }, { verdict: () => answers.shift() ?? null })
  return { end: (event, ctx = { hasUI: true }) => handlers.agent_end(event, ctx), sent }
}

// A block is sent once as a follow-up; the rewrite turn passes; the next reply is gated again.
let s = session(["too long", "too long again"])
s.end(reply("a"))
s.end(reply("b"))
assert.deepEqual(s.sent, [["too long", { deliverAs: "followUp" }]])
s.end(reply("c"))
assert.equal(s.sent.length, 2)

// Headless runners, unfinished turns and aborted replies are left alone.
s = session(["too long", "too long", "too long"])
s.end(reply("a"), { hasUI: false })
s.end({ ...reply("a"), willContinue: true })
s.end(reply("a", "aborted"))
assert.equal(s.sent.length, 0)

// An aborted rewrite does not leave the flag set for the next real reply.
s = session(["first", "second"])
s.end(reply("a"))
s.end(reply("b", "aborted"))
s.end(reply("c"))
assert.deepEqual(s.sent.map(([r]) => r), ["first", "second"])
console.log("OMP REPLY-GATE TEST: ok")
