// OMP (oh-my-pi) adapter for hooks/reply-gate.py. The policy lives in the Python script; this file
// turns agent_end into its Stop payload and sends a block verdict back as a follow-up message.
// Link it, do not copy:
//   ln -s ~/dotfiles/skills/hooks/adapters/omp/reply-gate.js ~/.omp/agent/extensions/reply-gate.js
// Contract (OMP 18.12.2): agent_end {messages, willContinue}; pi.sendUserMessage(text, {deliverAs:
// "followUp"}) sent after it starts one more turn. OMP has no stop_hook_active, so the flag is kept
// here. Fails open on any error: a reply cap must never break the agent.
import { spawnSync } from "node:child_process"
import { readFileSync, realpathSync } from "node:fs"
import { dirname, join } from "node:path"
import { fileURLToPath } from "node:url"

const ROOT = join(dirname(realpathSync(fileURLToPath(import.meta.url))), "..", "..", "..", "..")
const GATE = join(ROOT, "skills", "hooks", "reply-gate.py")
const PYTHON = process.platform === "win32" ? ["py", "-3"] : ["python3"]
const TIMEOUT_MS = 5000 // the gate's own budget in every harness

// The same cap Claude and Codex get from apply.py, read from the one place it is set (claude.reply).
const maxWords = () => JSON.parse(readFileSync(join(ROOT, "harness", "managed.json"), "utf8")).claude.reply.max_words

/** The gate's reason to send the reply back, or null to let it stand. */
export function verdict(payload) {
  try {
    const [cmd, ...args] = PYTHON
    const run = spawnSync(cmd, [...args, GATE, "--max-words", String(maxWords())], {
      input: JSON.stringify(payload),
      encoding: "utf8",
      timeout: TIMEOUT_MS,
    })
    return run.status === 0 && run.stdout ? (JSON.parse(run.stdout).reason ?? null) : null
  } catch {
    return null
  }
}

/** The final reply's text, or null when it is not a finished answer. */
export function replyText(event) {
  const last = event.messages?.findLast((m) => m.role === "assistant")
  if (!last || last.stopReason !== "stop") return null
  if (typeof last.content === "string") return last.content
  return (last.content ?? []).filter((b) => b.type === "text").map((b) => b.text).join("\n")
}

export default function replyGate(pi, deps = { verdict }) {
  let rewriting = false // the turn after our follow-up is the rewrite, and it always passes
  pi.on("agent_end", (event, ctx) => {
    // Headless child runners share this extension; their reports are not the user's reply.
    // The settle fields are the ones wezterm-notify.js checks: 18.12.2 sends willContinue,
    // RPC and newer payloads send the rest.
    if (!ctx.hasUI || event.willContinue || event.awaitingAsyncWork) return
    if (event.isTerminal === false || event.yielded === false) return
    if (rewriting) {
      rewriting = false
      return
    }
    const text = replyText(event)
    const reason = text === null ? null : deps.verdict({ last_assistant_message: text, stop_hook_active: false })
    if (!reason) return
    // The flag is set only once the follow-up is accepted, and a failure leaves the reply standing:
    // an error here must not reach the agent or leave the next long reply waved through.
    try {
      const sent = pi.sendUserMessage(reason, { deliverAs: "followUp" })
      rewriting = true
      Promise.resolve(sent).catch(() => (rewriting = false))
    } catch {
      rewriting = false
    }
  })
}
