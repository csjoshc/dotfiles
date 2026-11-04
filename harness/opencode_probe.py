#!/usr/bin/env python3
"""Exercise the installed opencode CLI in a disposable managed-only profile."""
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

    class Handler(ProbeHandler):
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
            self.send_events(chat_completion_stream(calls, delta, finish))

    with local_server(Handler) as server, tempfile.TemporaryDirectory(prefix="dt-opencode-probe-") as tmp:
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
        run = run_cli("OpenCode", cmd, env, repo)
        results: dict[str, dict[str, Any]] = {}
        for line in run.stdout.splitlines():
            event = json.loads(line)
            if event.get("type") == "tool_use":
                part = event.get("part", {})
                results[part.get("id", "")] = part.get("state", {})
        failures = assess(results)
        if failures:
            raise RuntimeError("; ".join(failures))


def main() -> int:
    return probe_main("opencode", run_probe)


if __name__ == "__main__":
    raise SystemExit(main())
