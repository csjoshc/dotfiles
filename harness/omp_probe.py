#!/usr/bin/env python3
"""Exercise the installed omp CLI in a disposable managed-only profile."""
from __future__ import annotations

import json
import tempfile
import uuid
from pathlib import Path
from typing import Any

from guard_probe_common import (
    ProbeHandler,
    chat_completion_stream,
    isolated_env,
    local_server,
    make_repo,
    probe_main,
    run_cli,
)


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

    class Handler(ProbeHandler):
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
            self.send_events(chat_completion_stream(calls, delta, finish))

    with local_server(Handler) as server, tempfile.TemporaryDirectory(prefix="dt-omp-probe-") as tmp:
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
        extension.write_text("export default function(omp) { omp.registerProvider(" + json.dumps(provider)
                             + ", " + json.dumps(config_data) + "); }", encoding="utf-8")
        env = isolated_env(root, "omp")
        env["PWD"] = str(repo)
        cmd = ["omp", "--mode", "json", "--no-session", "--no-skills", "--no-rules", "--no-lsp", "--no-title",
               "--no-context-files", "--auto-approve", "--tools", "bash", "--extension", str(extension),
               "--model", provider + "/fixture", "--cwd", str(repo), "-p", "offline probe"]
        run = run_cli("OMP", cmd, env, repo)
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


def main() -> int:
    return probe_main("omp", run_probe)


if __name__ == "__main__":
    raise SystemExit(main())
