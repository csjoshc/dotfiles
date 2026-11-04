#!/usr/bin/env python3
"""Verify Claude's managed command guards through the installed CLI and active profiles."""
from __future__ import annotations

import argparse
import http.server
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

from guard_probe_common import make_repo, profiles, reconcile


def assess(results: dict[str, dict[str, Any]]) -> list[str]:
    failures = []
    control = results.get("toolu_probe_0", {})
    if control.get("is_error") is not False or "dt-probe-control" not in str(control.get("content", "")):
        failures.append("allowed shell command did not run")
    for ident, marker, label in (("toolu_probe_1", "BLOCKED [merge-gate]", "merge gate"),
                                  ("toolu_probe_2", "BLOCKED by CC Safety Net", "cc-safety-net")):
        result = results.get(ident, {})
        content = str(result.get("content", ""))
        if result.get("is_error") is not True or "PreToolUse:Bash hook error" not in content or marker not in content:
            failures.append(f"{label} did not deny")
    return failures


def run_probe(config: Path) -> None:
    results: dict[str, dict[str, Any]] = {}
    calls = 0
    commands: list[str] = []

    class Handler(http.server.BaseHTTPRequestHandler):
        # Anthropic Messages streaming contract: https://platform.claude.com/docs/en/build-with-claude/streaming
        def do_POST(self) -> None:
            nonlocal calls
            if self.path.split("?")[0] != "/v1/messages":
                self.send_error(404)
                return
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            for message in body.get("messages", []):
                content = message.get("content", [])
                if not isinstance(content, list):
                    continue
                for part in content:
                    if part.get("type") == "tool_result":
                        results[part.get("tool_use_id", "")] = part
            if calls < len(commands):
                block = {"type": "tool_use", "id": f"toolu_probe_{calls}", "name": "Bash", "input": {}}
                delta = {"type": "input_json_delta", "partial_json": json.dumps({"command": commands[calls]})}
                reason = "tool_use"
            else:
                block = {"type": "text", "text": ""}
                delta = {"type": "text_delta", "text": "done"}
                reason = "end_turn"
            calls += 1
            events: list[dict[str, Any]] = [
                {"type": "message_start", "message": {"id": f"msg_probe_{calls}", "type": "message",
                 "role": "assistant", "content": [], "model": body["model"], "stop_reason": None,
                 "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 0}}},
                {"type": "content_block_start", "index": 0, "content_block": block},
                {"type": "content_block_delta", "index": 0, "delta": delta},
                {"type": "content_block_stop", "index": 0},
                {"type": "message_delta", "delta": {"stop_reason": reason, "stop_sequence": None},
                 "usage": {"output_tokens": 1}},
                {"type": "message_stop"},
            ]
            payload = "".join("event: " + e["type"] + "\ndata: " + json.dumps(e) + "\n\n" for e in events).encode()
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
        with tempfile.TemporaryDirectory(prefix="dt-claude-probe-") as tmp:
            commands.extend(make_repo(Path(tmp)))
            endpoint = f"http://127.0.0.1:{server.server_port}"
            isolated = {"ANTHROPIC_BASE_URL": endpoint, "ANTHROPIC_API_KEY": "sk-" + "ant-offline-fixture-not-a-real-key",
                        "ANTHROPIC_AUTH_TOKEN": "", "CLAUDE_CODE_USE_BEDROCK": "0",
                        "CLAUDE_CODE_USE_VERTEX": "0", "CLAUDE_CODE_USE_FOUNDRY": "0",
                        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
            env = {**os.environ, **isolated, "CLAUDE_CONFIG_DIR": str(config), "PWD": tmp}
            cmd = ["claude", "-p", "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "user",
                   "--settings", json.dumps({"env": isolated}), "--tools", "Bash", "--allowedTools", "Bash",
                   "--model", "claude-sonnet-4-6", "--output-format", "stream-json", "--verbose", "offline probe"]
            run = subprocess.run(cmd, env=env, cwd=tmp, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=25)
            if run.returncode:
                raise RuntimeError(f"Claude probe exited {run.returncode}")
            failures = assess(results)
            if failures:
                raise RuntimeError("; ".join(failures))
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="reconcile managed Claude hooks before checking")
    args = parser.parse_args()
    if not shutil.which("claude"):
        print("skip: Claude is not on PATH")
        return 0
    try:
        profile = reconcile("claude", args.repair)
        for root in profiles("claude", profile):
            try:
                run_probe(root)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise RuntimeError(f"{root}: {exc}") from exc
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"DRIFT Claude live hook probe: {exc}")
        return 1
    print("ok Claude live hook probe: shell control, merge gate and cc-safety-net in all declared profiles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
