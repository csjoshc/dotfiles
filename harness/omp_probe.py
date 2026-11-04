#!/usr/bin/env python3
"""Check omp registrations or exercise its CLI in a disposable managed-only profile."""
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
    if control.get("isError") is not False or "dt-probe-control" not in str(control.get("content", "")):
        failures.append("allowed shell command did not run")
    for ident, marker, label in (("call_probe_1", "BLOCKED [merge-gate]", "merge gate"),
                                  ("call_probe_2", "BLOCKED by CC Safety Net", "cc-safety-net")):
        result = results.get(ident, {})
        if result.get("isError") is not True or marker not in str(result.get("content", "")):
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
            self.rfile.read(int(self.headers["Content-Length"]))
            if calls < len(commands):
                delta: dict[str, Any] = {"tool_calls": [{"index": 0, "id": f"call_probe_{calls}", "type": "function",
                         "function": {"name": "bash", "arguments": json.dumps({"command": commands[calls]})}}]}
                finish = "tool_calls"
            else:
                delta = {"content": "done"}
                finish = "stop"
            calls += 1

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
        with tempfile.TemporaryDirectory(prefix="dt-omp-probe-") as tmp:
            root = Path(tmp)
            repo = root / "repo"
            repo.mkdir()
            commands.extend(make_repo(repo))
            provider = "dt-probe-" + uuid.uuid4().hex
            config_data = {"baseUrl": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "dt-offline-fixture",
                           "api": "openai-completions", "models": [{"id": "fixture", "name": "fixture",
                           "reasoning": False, "input": ["text"], "contextWindow": 8192, "maxTokens": 512,
                           "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0}}]}
            extension = root / "provider.mjs"
            extension.write_text("export default function(pi) { pi.registerProvider(" + json.dumps(provider)
                                 + ", " + json.dumps(config_data) + "); }", encoding="utf-8")
            env = isolated_env(root, "omp")
            env["PWD"] = str(repo)
            cmd = ["omp", "--mode", "json", "--no-session", "--no-skills", "--no-rules", "--no-lsp", "--no-title",
                   "--no-context-files", "--auto-approve", "--tools", "bash", "--extension", str(extension),
                   "--model", provider + "/fixture", "--cwd", str(repo), "-p", "offline probe"]
            run = subprocess.run(cmd, env=env, cwd=repo, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=25)
            if run.returncode:
                raise RuntimeError(f"OMP probe exited {run.returncode}")
            results: dict[str, dict[str, Any]] = {}
            for line in run.stdout.splitlines():
                event = json.loads(line)
                if event.get("type") == "agent_end":
                    for message in event.get("messages", []):
                        if message.get("role") == "toolResult":
                            results[message.get("toolCallId", "")] = message
            failures = assess(results)
            if failures:
                raise RuntimeError("; ".join(failures))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main() -> int:
    return probe_main("omp", run_probe)


if __name__ == "__main__":
    raise SystemExit(main())
