"""av's omp extension, loaded by a real node the way omp loads it: it registers the session
through `av hook agent`, and a post from av's own socket writer becomes a user message."""

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import pytest
from avlib import claude

EXTENSION = Path(__file__).resolve().parents[2] / "av/adapters/omp/av-inbox.js"
NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="Node.js not installed")

# Stands in for omp: fires the lifecycle events a line on stdin names, prints what the
# extension sends into the session.
DRIVER = """
import extension from %s
import readline from "node:readline"
const handlers = {}
const omp = {
  on: (name, fn) => (handlers[name] = fn),
  sendUserMessage: (text) => console.log(JSON.stringify({ sent: text })),
}
extension(omp)
const ctx = (id, hasUI = true) => ({ hasUI, cwd: "/repo", sessionManager: { getSessionId: () => id } })
readline.createInterface({ input: process.stdin }).on("line", (line) => {
  const [event, id, ui] = line.split(" ")
  handlers[event]?.({}, ctx(id, ui !== "headless"))
})
"""


def wait_for(read, what):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        found = read()
        if found:
            return found
        time.sleep(0.01)
    raise AssertionError(f"timed out waiting for {what}")


@pytest.fixture()
def omp(tmp_path):
    """(send an event line, hook payloads recorded so far, the driver process)."""
    assert NODE
    record = tmp_path / "hooks.jsonl"
    fake_av = tmp_path / "av"
    # Records the arguments and the payload each `av hook agent` call gets, one write per call.
    fake_av.write_text(f'#!/bin/sh\npayload=$(cat)\nprintf \'%s\\t%s\\n\' "$*" "$payload" >> "{record}"\n')
    fake_av.chmod(0o755)
    driver = tmp_path / "driver.mjs"
    driver.write_text(DRIVER % json.dumps(str(EXTENSION)))
    # A unix socket path caps at 104 bytes on macOS; pytest's tmp_path is longer than that.
    state = tempfile.TemporaryDirectory(prefix="av-", dir="/tmp")
    env = {**os.environ, "AV_BIN": str(fake_av), "AV_STATE": state.name}
    env.pop("OMPCODE", None)
    proc = subprocess.Popen([NODE, str(driver)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env=env)

    def fire(line):
        assert proc.stdin
        proc.stdin.write(line + "\n")
        proc.stdin.flush()

    def hooks():
        calls = [line.split("\t") for line in record.read_text().splitlines()] if record.exists() else []
        return [(argv, json.loads(payload)) for argv, payload in calls]

    yield fire, hooks, proc
    proc.kill()
    proc.wait()
    state.cleanup()


def test_session_registers_an_inbox_and_a_post_becomes_a_user_message(omp):
    fire, hooks, proc = omp
    fire("session_start omp-1")
    [(argv, start)] = wait_for(hooks, "the SessionStart hook")
    assert argv == "hook agent --harness omp"
    assert start["hook_event_name"] == "SessionStart"
    assert (start["session_id"], start["cwd"], start["pid"]) == ("omp-1", "/repo", proc.pid)
    wait_for(lambda: os.path.exists(start["socket"]), "the inbox socket")
    claude.post(start["socket"], "Doc requests for /repo/plan.md:\nRequest a1: tighten")
    assert proc.stdout
    assert json.loads(proc.stdout.readline()) == {"sent": "Doc requests for /repo/plan.md:\nRequest a1: tighten"}


@pytest.mark.slow
def test_new_session_in_the_same_process_replaces_the_old_registration(omp):
    fire, hooks, _ = omp
    fire("session_start omp-1")
    fire("session_switch omp-2")
    seen = wait_for(lambda: hooks() if len(hooks()) == 3 else None, "three hook calls")
    events = sorted((p["hook_event_name"], p["session_id"]) for _, p in seen)
    assert events == [("SessionEnd", "omp-1"), ("SessionStart", "omp-1"), ("SessionStart", "omp-2")]
    # one inbox per process: /new keeps the socket av already knows
    sockets = {p["socket"] for _, p in seen if p["hook_event_name"] == "SessionStart"}
    assert len(sockets) == 1


@pytest.mark.slow
def test_headless_runner_sharing_the_pane_takes_no_requests(omp):
    fire, hooks, _ = omp
    fire("session_start child headless")
    fire("session_start omp-1")
    [(_, start)] = wait_for(hooks, "the interactive session's hook")
    assert start["session_id"] == "omp-1"


@pytest.mark.slow
def test_shutdown_ends_the_registration_and_removes_the_inbox(omp):
    fire, hooks, _ = omp
    fire("session_start omp-1")
    [(_, start)] = wait_for(hooks, "the SessionStart hook")
    wait_for(lambda: os.path.exists(start["socket"]), "the inbox socket")
    fire("session_shutdown omp-1")
    seen = wait_for(lambda: hooks() if len(hooks()) == 2 else None, "the SessionEnd hook")
    assert (seen[1][1]["hook_event_name"], seen[1][1]["session_id"]) == ("SessionEnd", "omp-1")
    wait_for(lambda: not os.path.exists(start["socket"]), "the socket to go")
