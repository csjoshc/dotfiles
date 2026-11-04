#!/usr/bin/env python3
"""Verify OpenCode's managed plugins through its standalone tool router."""
from __future__ import annotations

import argparse
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from guard_probe_common import make_repo, reconcile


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


def parse_jsonc(text: str) -> dict[str, Any]:
    """Strip JSONC comments and trailing commas without altering quoted strings."""
    output: list[str] = []
    quoted = False
    escaped = False
    i = 0
    while i < len(text):
        char = text[i]
        if quoted:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
            i += 1
        elif char == '"':
            quoted = True
            output.append(char)
            i += 1
        elif text[i:i + 2] == "//":
            end = text.find("\n", i + 2)
            i = len(text) if end == -1 else end
        elif text[i:i + 2] == "/*":
            end = text.find("*/", i + 2)
            if end == -1:
                raise ValueError("unterminated JSONC comment")
            output.append(" ")
            i = end + 2
        else:
            output.append(char)
            i += 1
    stripped = "".join(output)
    output = []
    quoted = escaped = False
    for i, char in enumerate(stripped):
        if quoted:
            output.append(char)
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
            output.append(char)
        elif char != "," or stripped[i + 1:].lstrip()[:1] not in ("]", "}"):
            output.append(char)
    result = json.loads("".join(output))
    if not isinstance(result, dict):
        raise ValueError("OpenCode config is not an object")
    return result


def isolated_config() -> tuple[dict[str, Any], dict[str, dict[str, Any]]]:
    config_dir = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "opencode"
    sources = [config_dir / "opencode.jsonc", config_dir / "opencode.json"]
    if os.environ.get("OPENCODE_CONFIG"):
        sources.append(Path(os.environ["OPENCODE_CONFIG"]).expanduser())
    configs = [parse_jsonc(path.read_text(encoding="utf-8")) for path in sources if path.is_file()]
    inline = parse_jsonc(os.environ.get("OPENCODE_CONFIG_CONTENT") or "{}")
    configs.append(inline)
    servers: dict[str, dict[str, Any]] = {}
    for data in configs:
        mcp = data.get("mcp", {})
        if not isinstance(mcp, dict):
            raise RuntimeError("OpenCode MCP configuration is not an object")
        for name, definition in mcp.items():
            if not isinstance(definition, dict):
                raise RuntimeError(f"OpenCode MCP server {name} is not an object")
            servers.setdefault(name, {}).update(definition)
    return inline, {name: {**definition, "enabled": False} for name, definition in servers.items()}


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

    inline, mcp = isolated_config()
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
            config = {**inline, "enabled_providers": [provider], "model": provider + "/fixture", "autoupdate": False,
                      "mcp": mcp, "provider": {provider: {"npm": "@ai-sdk/openai-compatible", "name": "dt probe",
                      "options": {"baseURL": f"http://127.0.0.1:{server.server_port}/v1", "apiKey": "dt-offline"},
                      "models": {"fixture": {"name": "Offline fixture", "limit": {"context": 128000, "output": 8192}}}}}}
            env = {**os.environ, "OPENCODE_CONFIG_CONTENT": json.dumps(config), "PWD": str(repo),
                   "XDG_DATA_HOME": str(root / "data"), "XDG_STATE_HOME": str(root / "state"),
                   "XDG_CACHE_HOME": str(root / "cache")}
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="reconcile managed OpenCode plugins before checking")
    args = parser.parse_args()
    if not shutil.which("opencode"):
        print("skip: OpenCode is not on PATH")
        return 0
    try:
        reconcile("opencode", args.repair)
        run_probe()
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"DRIFT OpenCode live hook probe: {exc}")
        return 1
    print("ok OpenCode live hook probe: shell control, merge gate and cc-safety-net")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
