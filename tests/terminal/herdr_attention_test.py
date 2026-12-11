import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("platform", ["wezterm"])
def test_shared_service_uses_session_herdr_identity_not_startup_environment(platform):
    script = r"""
import assert from "node:assert/strict"
import child from "node:child_process"
import { syncBuiltinESMExports } from "node:module"
import { promisify } from "node:util"
const execute = child.execFile
const calls = []
let output
let sessionEnv
let herdrNotifications
child.execFile = (file, args, options, callback) => {
  if (typeof options === "function") { callback = options; options = {} }
  if (args[0] !== "api") {
    calls.push(options.env)
    callback(null, "", "")
    return
  }
  if (args[1] === "shell.create") {
    const body = JSON.parse(args[args.indexOf("-d") + 1])
    assert.equal(body.metadata.sessionID, "top")
    execute("/bin/sh", ["-c", body.command], { env: sessionEnv }, (error, stdout) => {
      output = stdout
      callback(error, JSON.stringify({data: {id: "shell"}}), "")
    })
  } else callback(null, JSON.stringify({data: {output}}), "")
}
child.execFile[promisify.custom] = (...args) => new Promise((resolve, reject) =>
  child.execFile(...args, (error, stdout, stderr) =>
    error ? reject(error) : resolve({stdout, stderr})))
syncBuiltinESMExports()
const {default: plugin} = await import(process.env.TEST_MODULE)
const inherited = { WEZTERM_PANE: "7", ITERM_SESSION_ID: "w0:abc",
  TMUX: "/tmp/outer,1,0", TMUX_PANE: "%7", HERDR_ENV: "1",
  HERDR_SOCKET_PATH: "/tmp/stale", HERDR_PANE_ID: "w1:p1",
  HERDR_ACTIVE_PANE_ID: "w1:p2", HERDR_CLIENT_SOCKET_PATH: "/tmp/stale-client" }
Object.assign(process.env, inherited)
let finished
const done = new Promise(resolve => { finished = resolve })
const ctx = {
  location: {directory: "/work"},
  session: {get: async ({sessionID}) => ({id: sessionID,
    ...(sessionID === "child" ? {parentID: "top"} : {}),
    location: {directory: "/work"}})},
  event: {subscribe: async function* () {
    sessionEnv = inherited
    yield {type: "permission.asked", data: {sessionID: "child"}}
    herdrNotifications = calls.length
    sessionEnv = {...inherited, HERDR_ENV: ""}
    yield {type: "permission.asked", data: {sessionID: "child"}}
    finished()
  }},
}
const cleanup = await plugin.setup(ctx, {service: true})
await Promise.race([done, new Promise((_, reject) =>
  setTimeout(() => reject(Error("event loop did not finish")), 2000).unref())])
assert.equal(herdrNotifications, 0, "Herdr must not notify an inherited outer pane")
assert.equal(calls.length, 1, "native/tmux session must still notify")
for (const key of Object.keys(inherited).filter(name => name.startsWith("HERDR_")))
  assert.equal(calls[0][key], undefined, `stale ${key} must not suppress native notifications`)
await cleanup?.()
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env={**os.environ, "TEST_MODULE": (ROOT / platform / "opencode" /
             ("wezterm-notify.js" if platform == "wezterm" else "bootstrap-notify.js")).as_uri()},
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr


def test_standalone_herdr_leaves_attention_to_the_host():
    script = """
const reject = () => { throw Error("Herdr must own lifecycle and attention") }
const modules = process.argv.slice(1)
for (let i = 0; i < modules.length; i += 2) {
  const {default: opencode} = await import(modules[i])
  const stop = await opencode.setup({event: {subscribe: reject}}, {service: false})
  if (stop) throw Error("Herdr must not start a custom event loop")
  const {default: omp} = await import(modules[i + 1])
  omp({on: reject})
}
"""
    modules = [
        (ROOT / path).as_uri()
        for path in ("wezterm/opencode/wezterm-notify.js", "wezterm/omp/wezterm-notify.js",
                     "wsl/opencode/bootstrap-notify.js", "wsl/omp/bootstrap-notify.js")
    ]
    # boundary reason: these are the JavaScript extensions loaded by the two host runtimes
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script, *modules],
        env={"PATH": os.environ["PATH"], "HERDR_ENV": "1", "WEZTERM_PANE": "7",
             "TMUX": "/tmp/outer,1,0", "TMUX_PANE": "%7"},
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr


def test_omp_reports_its_lifecycle_to_herdr_in_seq_order():
    # Herdr 0.9.5 identifies omp but ships no screen manifest for it; without reports it stays idle.
    script = r"""
import assert from "node:assert/strict"
import net from "node:net"
const requests = []
net.createConnection = (address, connected) => {
  assert.equal(address, process.env.HERDR_SOCKET_PATH)
  queueMicrotask(connected)
  return {
    write: data => requests.push(JSON.parse(data)),
    setTimeout() {}, on() {}, destroy() {}, unref() {},
  }
}
const {default: plugin} = await import(process.env.TEST_MODULE)
const handlers = {}
plugin({on: (name, fn) => { handlers[name] = fn }})
const ui = {hasUI: true, isIdle: () => true}
const end = stopReason => ({messages: [{role: "assistant", stopReason}]})
handlers.session_start({}, ui)
handlers.agent_start({}, ui)
handlers.tool_approval_requested({toolCallId: "a"}, ui)
handlers.tool_execution_start({toolName: "ask", toolCallId: "q"}, ui)
handlers.tool_approval_resolved({toolCallId: "a"}, ui)
handlers.tool_execution_end({toolName: "ask", toolCallId: "q"}, ui)
handlers.plan_review_requested({reviewId: "p"}, ui)
handlers.plan_review_resolved({reviewId: "p"}, ui)
handlers.agent_start({}, {hasUI: false})
handlers.agent_end({...end("stop"), willContinue: true}, ui)
handlers.agent_end(end("error"), ui)
await Promise.resolve()
assert.deepEqual(requests.map(r => r.params.state),
  ["idle", "working", "blocked", "working", "blocked", "working", "idle"])
for (const r of requests) {
  assert.equal(r.method, "pane.report_agent")
  assert.deepEqual({...r.params, state: 0, seq: 0},
    {pane_id: "w1:p1", source: "dotfiles:omp", agent: "omp", state: 0, seq: 0})
}
assert.ok(requests[0].params.seq > Date.now(), "seq must outrank an earlier omp in the same pane")

const reject = () => { throw Error("unexpected lifecycle hooks") }
process.env.OMPCODE = "1"
plugin({on: reject})
delete process.env.OMPCODE
delete process.env.HERDR_ENV
const {default: outside} = await import(process.env.TEST_MODULE + "?outside")
outside({on: reject})
"""
    env = {"PATH": os.environ["PATH"], "HERDR_ENV": "1", "HERDR_SOCKET_PATH": "/fixture/herdr.sock",
           "HERDR_PANE_ID": "w1:p1", "TEST_MODULE": (ROOT / "wezterm/omp/herdr-state.js").as_uri()}
    # boundary reason: run the production JavaScript reporter through the host runtime
    result = subprocess.run(["node", "--input-type=module", "-e", script], env=env,
                            capture_output=True, text=True, timeout=5)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("script", ["lib/notify-wezterm.sh", "lib/notify-tmux.sh"])
def test_herdr_attention_never_tints_or_notifies_an_inherited_outer_terminal(tmp_path, script):
    tools = tmp_path / "bin"
    tools.mkdir()
    called = tmp_path / "unexpected"
    for name in ("tmux", "wezterm", "osascript", "pbcopy", "powershell.exe"):
        command = tools / name
        command.write_text('#!/bin/sh\nprintf called > "$UNEXPECTED_CALLS"\nexit 97\n')
        command.chmod(0o700)
    env = {"HOME": str(tmp_path), "PATH": f"{tools}:/usr/bin:/bin", "UNEXPECTED_CALLS": str(called),
           "HERDR_ENV": "1", "HERDR_SOCKET_PATH": str(tmp_path / "herdr.sock"), "HERDR_PANE_ID": "w1:p1",
           "TMUX": "/not-a-real-tmux-server,1,0", "TMUX_PANE": "%999",
           "WEZTERM_PANE": "999"}
    for state in ("waiting", "error", "done", "clear"):
        # boundary reason: verify the actual shell entry point cannot dispatch a notification
        result = subprocess.run(["bash", str(ROOT / script), state], env=env, capture_output=True,
                                text=True, timeout=5)
        assert result.returncode == 0, result.stderr
        assert result.stdout == ""
        assert not called.exists()

