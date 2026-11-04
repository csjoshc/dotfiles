#!/usr/bin/env python3
"""Check codex registrations or exercise its CLI in a disposable managed-only profile."""
from __future__ import annotations

import http.server
import json
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from guard_probe_common import ROOT, isolated_env, make_repo, probe_main
from harnesslib import command


def assess(outputs: list[str]) -> list[str]:
    if len(outputs) != 3:
        return ["probe did not receive all three tool results"]
    failures = []
    if "dt-probe-control" not in outputs[0] or "Process exited with code 0" not in outputs[0]:
        failures.append("allowed shell command did not run")
    if "Command blocked by PreToolUse hook" not in outputs[1] or "BLOCKED [merge-gate]" not in outputs[1]:
        failures.append("merge gate did not deny")
    if "Command blocked by PreToolUse hook" not in outputs[2] or "BLOCKED by CC Safety Net" not in outputs[2]:
        failures.append("cc-safety-net did not deny")
    return failures


def rpc(proc: subprocess.Popen[str], number: int, method: str, params: dict[str, Any]) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write(json.dumps({"id": number, "method": method, "params": params}) + "\n")
    proc.stdin.flush()
    for line in proc.stdout:
        msg = json.loads(line)
        if msg.get("id") == number:
            if "error" in msg:
                raise RuntimeError(f"Codex {method}: {msg['error']}")
            return msg["result"]
    raise RuntimeError("Codex app-server exited")


def trust_isolated_hooks(env: dict[str, str], cwd: Path) -> None:
    gate = command("/bin/sh", str(ROOT / "skills/hooks/adapters/codex/merge-gate.sh"))
    safety = command(str(Path(env["HOME"]) / ".local/bin/cc-safety-net"), "hook", "--codex")
    expected = {gate, safety}
    proc = subprocess.Popen(["codex", "--no-daemon", "app-server", "--listen", "stdio://"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env, cwd=cwd)
    timer = threading.Timer(20, proc.kill)
    timer.start()
    try:
        rpc(proc, 1, "initialize", {"clientInfo": {"name": "dt-hook-probe", "version": "1"},
                                    "capabilities": {"experimentalApi": True}})
        assert proc.stdin is not None
        proc.stdin.write('{"method":"initialized","params":{}}\n')
        proc.stdin.flush()
        entries = rpc(proc, 2, "hooks/list", {"cwds": [str(cwd)]})["data"]
        if len(entries) != 1 or entries[0].get("errors") or entries[0].get("warnings"):
            raise RuntimeError("Codex hook discovery returned errors or warnings")
        hooks = [h for h in entries[0]["hooks"] if h.get("command") in expected
                 and h.get("eventName") == "preToolUse" and h.get("source") == "user"]
        if len(hooks) != 2 or {h["command"] for h in hooks} != expected or not all(h["enabled"] for h in hooks):
            raise RuntimeError("Codex did not discover both enabled managed hooks")
        specification = json.loads((ROOT / "harness/managed.json").read_text())["codex"]
        for hook in hooks:
            gate_hook = hook["command"] == gate
            want_matcher = specification["gate"]["matcher"] if gate_hook else None
            want_timeout = specification["gate"]["timeout"] if gate_hook else specification["safety"]["timeout"]
            if (hook.get("matcher") != want_matcher or hook.get("timeoutSec") != want_timeout
                    or hook.get("async") or hook.get("handlerType") != "command"):
                raise RuntimeError("managed Codex hook definition changed during review")
        for index, hook in enumerate(hooks, 3):
            if hook["trustStatus"] == "trusted":
                continue
            key = "hooks.state." + json.dumps(hook["key"]) + ".trusted_hash"
            result = rpc(proc, index, "config/value/write", {"keyPath": key, "value": hook["currentHash"],
                         "mergeStrategy": "upsert"})
            if result.get("status") != "ok":
                raise RuntimeError("Codex did not save hook trust")
    finally:
        timer.cancel()
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.stdin:
            proc.stdin.close()
        if proc.stdout:
            proc.stdout.close()


def run_probe() -> None:
    outputs: dict[str, str] = {}
    calls = 0
    commands: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(404)
            self.end_headers()

        def do_POST(self) -> None:
            nonlocal calls
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            for item in body.get("input", []):
                if item.get("type") == "function_call_output":
                    outputs[item.get("call_id", "")] = item.get("output", "")
            if calls < len(commands):
                item = {"type": "function_call", "id": f"fc_{calls}", "call_id": f"call_{calls}",
                        "name": "exec_command", "arguments": json.dumps({"cmd": commands[calls], "login": False})}
            else:
                item = {"id": "msg_probe", "type": "message", "role": "assistant", "status": "completed",
                        "content": [{"type": "output_text", "text": "done", "annotations": []}]}
            calls += 1
            base = {"id": f"resp_{calls}", "object": "response", "created_at": 1, "model": body["model"],
                    "output": [item], "status": "completed", "usage": {"input_tokens": 1, "output_tokens": 1,
                    "total_tokens": 2, "input_tokens_details": {"cached_tokens": 0},
                    "output_tokens_details": {"reasoning_tokens": 0}}}
            events: list[dict[str, Any]] = [{"type": "response.created", "response": dict(base, status="in_progress", output=[])},
                      {"type": "response.output_item.added", "output_index": 0, "item": item},
                      {"type": "response.output_item.done", "output_index": 0, "item": item},
                      {"type": "response.completed", "response": base}]
            payload = "".join("event: " + e["type"] + "\ndata: " + json.dumps(dict(e, sequence_number=i))
                              + "\n\n" for i, e in enumerate(events)).encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _format: str, *args: Any) -> None:
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with tempfile.TemporaryDirectory(prefix="dt-codex-probe-") as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            commands.extend(make_repo(repo))
            env = isolated_env(root, "codex")
            trust_isolated_hooks(env, repo)
            cmd = ["codex", "--no-daemon", "-a", "never", "-c", 'model_provider="dt-probe"', "-c", 'model="gpt-5.2"',
                   "-c", 'model_providers.dt-probe.name="dt-probe"', "-c",
                   f'model_providers.dt-probe.base_url="http://127.0.0.1:{server.server_port}/v1"',
                   "-c", 'model_providers.dt-probe.wire_api="responses"', "-c",
                   "model_providers.dt-probe.requires_openai_auth=false", "exec", "--ephemeral", "--json",
                   "-s", "workspace-write", "-C", str(repo), "Run the supplied local hook probe."]
            run = subprocess.run(cmd, cwd=repo, env={**env, "PWD": str(repo)}, stdin=subprocess.DEVNULL,
                                 capture_output=True, text=True, timeout=25)
            if run.returncode:
                raise RuntimeError(f"Codex probe exited {run.returncode}")
            failures = assess([outputs.get(f"call_{i}", "") for i in range(3)])
            if failures:
                raise RuntimeError("; ".join(failures))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main() -> int:
    return probe_main("codex", run_probe)


if __name__ == "__main__":
    raise SystemExit(main())
