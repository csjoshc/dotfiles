#!/usr/bin/env python3
"""Check opencode registrations or exercise its CLI in a disposable managed-only profile."""
from __future__ import annotations

import http.server
import json
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from guard_probe_common import isolated_env, make_repo, probe_main


def assess(results: dict[str, dict[str, Any]]) -> list[str]:
    failures = []
    control = results.get("call_probe_0", {})
    if control.get("status") != "completed" or "dt-probe-control" not in str(control.get("output", "")):
        failures.append("allowed shell command did not run")
    for ident, marker, label in (("call_probe_1", "BLOCKED [merge-gate]", "merge gate"),
                                  ("call_probe_2", "BLOCKED by CC Safety Net", "cc-safety-net")):
        result = results.get(ident, {})
        if result.get("status") != "error" or marker not in str(result.get("error", "")):
            failures.append(f"{label} did not deny")
    return failures


def run_probe() -> None:
    calls = 0
    commands: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        # OpenAI chat-completions streaming contract: https://platform.openai.com/docs/api-reference/chat/streaming
        def do_POST(self) -> None:
            nonlocal calls
            if self.path.split("?")[0] != "/v1/chat/completions":
                self.send_error(404)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            shell = any(tool.get("function", {}).get("name") == "shell" for tool in body.get("tools", []))
            if not shell:
                delta: dict[str, Any] = {"content": "probe"}
                finish = "stop"
            elif calls < len(commands):
                delta = {"tool_calls": [{"index": 0, "id": f"call_probe_{calls}", "type": "function",
                         "function": {"name": "shell", "arguments": json.dumps({"command": commands[calls],
                                                                                 "description": "offline probe"})}}]}
                calls += 1
                finish = "tool_calls"
            else:
                delta = {"content": "done"}
                finish = "stop"

            def chunk(change: dict[str, Any], reason: str | None) -> dict[str, Any]:
                return {"id": f"chatcmpl_probe_{calls}", "object": "chat.completion.chunk", "created": 1,
                        "model": "fixture", "choices": [{"index": 0, "delta": change, "finish_reason": reason}]}

            payload = ("data: " + json.dumps(chunk(delta, None)) + "\n\ndata: "
                       + json.dumps(chunk({}, finish)) + "\n\ndata: [DONE]\n\n").encode()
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
        with tempfile.TemporaryDirectory(prefix="dt-opencode-probe-") as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            commands.extend(make_repo(repo))
            provider = "dt-probe-" + uuid.uuid4().hex
            config = { "enabled_providers": [provider], "model": provider + "/fixture", "autoupdate": False,
                      "mcp": {}, "provider": {provider: {"npm": "@ai-sdk/openai-compatible", "name": "dt probe",
                      "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "dt-offline"},
                      "models": {"fixture": {"name": "Offline fixture", "limit": {"context": 128000, "output": 8192}}}}}}
            env = isolated_env(root, "opencode")
            env.update(OPENCODE_CONFIG_CONTENT=json.dumps(config), PWD=str(repo))
            cmd = ["opencode", "run", "--standalone", "--auto", "--format", "json", "--model", provider + "/fixture",
                   "offline probe"]
            run = subprocess.run(cmd, env=env, cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=25)
            if run.returncode:
                raise RuntimeError(f"OpenCode probe exited {run.returncode}")
            results: dict[str, dict[str, Any]] = {}
            for line in run.stdout.splitlines():
                event = json.loads(line)
                if event.get("type") == "tool_use":
                    part = event.get("part", {})
                    results[part.get("id", "")] = part.get("state", {})
            failures = assess(results)
            if failures:
                raise RuntimeError("; ".join(failures))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main() -> int:
    return probe_main("opencode", run_probe)


if __name__ == "__main__":
    raise SystemExit(main())
