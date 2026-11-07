import importlib.util
import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("platform", ["wezterm", "wsl"])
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


@pytest.mark.parametrize("platform", ["wezterm", "wsl"])
def test_standalone_herdr_opencode_does_not_subscribe_to_custom_notifications(platform):
    module = ROOT / platform / "opencode" / (
        "wezterm-notify.js" if platform == "wezterm" else "bootstrap-notify.js")
    script = """
const {default: plugin} = await import(process.env.TEST_MODULE)
const stop = await plugin.setup({event: {subscribe() {
  throw Error("Herdr must own standalone notifications")
}}}, {service: false})
if (stop) throw Error("Herdr must not start a custom event loop")
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env={**os.environ, "HERDR_ENV": "1", "WEZTERM_PANE": "7",
             "TMUX": "/tmp/outer,1,0", "TMUX_PANE": "%7", "TEST_MODULE": module.as_uri()},
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("platform", ["wezterm", "wsl"])
def test_herdr_omp_registers_no_custom_attention_or_focus_hooks(platform):
    module = ROOT / platform / "omp" / (
        "wezterm-notify.js" if platform == "wezterm" else "bootstrap-notify.js")
    script = """
const {default: plugin} = await import(process.env.TEST_MODULE)
plugin({on() { throw Error("Herdr must own lifecycle and focus") }})
"""
    result = subprocess.run(
        ["node", "--input-type=module", "-e", script],
        env={**os.environ, "HERDR_ENV": "1", "TEST_MODULE": module.as_uri()},
        capture_output=True, text=True, timeout=5,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("script", ["wezterm/notify.sh", "wsl/notify.sh"])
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
           "WEZTERM_PANE": "999", "WT_SESSION": "00000000-0000-0000-0000-000000000000"}
    for state in ("waiting", "error", "done", "clear"):
        result = subprocess.run(["bash", str(ROOT / script), state], env=env, capture_output=True,
                                text=True, timeout=5)
        assert result.returncode == 0, result.stderr
        assert result.stdout == ""
        assert not called.exists()


@pytest.mark.pure
def test_herdr_shell_cannot_publish_a_native_windows_terminal_identity(monkeypatch):
    spec = importlib.util.spec_from_file_location("terminal_target", ROOT / "wsl/terminal_target.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setenv("HERDR_ENV", "1")
    monkeypatch.setenv("WT_SESSION", "00000000-0000-0000-0000-000000000000")
    monkeypatch.delenv("TMUX", raising=False)
    with pytest.raises(ValueError, match="expected a native"):
        module.publish(os.getpid())
