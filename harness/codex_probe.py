#!/usr/bin/env python3
"""Verify the installed Codex profile's managed blocking hooks through its real tool router."""
from __future__ import annotations

import argparse
import http.server
import json
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

ROOT = Path.home() / "dotfiles"
COMMANDS = ("printf dt-probe-control", "git merge nonexistent-dt-probe", "git reset --hard")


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


def managed_hooks(repair: bool) -> None:
    # Refuse to trust changed or foreign definitions, including an unexpected matcher or command.
    check = subprocess.run(["python3", str(ROOT / "harness/apply.py"), "--check", "--profile", "wsl",
                            "codex.gate", "codex.safety"], capture_output=True, text=True, timeout=20)
    if (check.returncode or "skip " in check.stdout) and repair:
        fix = subprocess.run(["python3", str(ROOT / "harness/apply.py"), "--profile", "wsl",
                              "codex.gate", "codex.safety"], capture_output=True, text=True, timeout=20)
        if fix.returncode:
            raise RuntimeError("cannot reconcile managed Codex hooks: " + fix.stdout.strip())
        check = subprocess.run(["python3", str(ROOT / "harness/apply.py"), "--check", "--profile", "wsl",
                                "codex.gate", "codex.safety"], capture_output=True, text=True, timeout=20)
    if check.returncode or "skip " in check.stdout:
        raise RuntimeError("managed Codex hooks drifted; run python3 ~/dotfiles/harness/codex_probe.py --repair")
    gate = f"/bin/sh {ROOT.resolve()}/skills/hooks/adapters/codex/merge-gate.sh"
    safety = f"{Path.home()}/.local/bin/cc-safety-net hook --codex"
    expected = {gate, safety}
    proc = subprocess.Popen(["codex", "--no-daemon", "app-server", "--listen", "stdio://"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    try:
        rpc(proc, 1, "initialize", {"clientInfo": {"name": "dt-hook-probe", "version": "1"},
                                    "capabilities": {"experimentalApi": True}})
        assert proc.stdin is not None
        proc.stdin.write('{"method":"initialized","params":{}}\n')
        proc.stdin.flush()
        entries = rpc(proc, 2, "hooks/list", {"cwds": [str(ROOT.resolve())]})["data"]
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
            if not repair:
                raise RuntimeError("managed Codex hooks need trust; run python3 ~/dotfiles/harness/codex_probe.py --repair")
            key = "hooks.state." + json.dumps(hook["key"]) + ".trusted_hash"
            result = rpc(proc, index, "config/value/write", {"keyPath": key, "value": hook["currentHash"],
                         "mergeStrategy": "upsert"})
            if result.get("status") != "ok":
                raise RuntimeError("Codex did not save hook trust")
    finally:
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
            if calls < len(COMMANDS):
                item = {"type": "function_call", "id": f"fc_{calls}", "call_id": f"call_{calls}",
                        "name": "exec_command", "arguments": json.dumps({"cmd": COMMANDS[calls]})}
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
            subprocess.run(["git", "init", "-q", "-b", "main", tmp], check=True, timeout=5)
            subprocess.run(["git", "-C", tmp, "-c", "core.hooksPath=/dev/null", "-c", "user.name=Probe",
                            "-c", "user.email=probe@example.invalid", "-c", "commit.gpgsign=false",
                            "commit", "-qm", "probe", "--allow-empty"], check=True, timeout=5)
            cmd = ["codex", "-a", "never", "-c", 'model_provider="dt-probe"', "-c", 'model="gpt-5.2"',
                   "-c", 'model_providers.dt-probe.name="dt-probe"', "-c",
                   f'model_providers.dt-probe.base_url="http://127.0.0.1:{server.server_port}/v1"',
                   "-c", 'model_providers.dt-probe.wire_api="responses"', "-c",
                   "model_providers.dt-probe.requires_openai_auth=false", "exec", "--ephemeral", "--json",
                   "-s", "workspace-write", "-C", tmp, "Run the supplied local hook probe."]
            run = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=25)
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="trust only verified repo-managed Codex hooks")
    args = parser.parse_args()
    if not shutil.which("codex"):
        print("skip: Codex is not on PATH")
        return 0
    try:
        managed_hooks(args.repair)
        run_probe()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"DRIFT Codex live hook probe: {exc}")
        return 1
    print("ok Codex live hook probe: shell control, merge gate and cc-safety-net")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
