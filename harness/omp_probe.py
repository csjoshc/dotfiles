#!/usr/bin/env python3
"""Verify OMP's managed extensions through its installed tool router and active profiles."""
from __future__ import annotations

import argparse
import http.server
import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any

from guard_probe_common import make_repo, profiles, reconcile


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


def copy_settings(source: Path, target: Path) -> None:
    """Mirror profile settings without copying auth or letting OMP write the live database."""
    if not source.exists():
        return
    with sqlite3.connect(source.resolve().as_uri() + "?mode=ro", uri=True) as old:
        columns = [row[1] for row in old.execute("PRAGMA table_info(settings)")]
        if columns != ["key", "value", "updated_at"]:
            raise RuntimeError("OMP settings database schema is unsupported")
        rows = old.execute("SELECT key, value, updated_at FROM settings").fetchall()
    with sqlite3.connect(target) as new:
        new.execute("CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL, updated_at INTEGER NOT NULL)")
        new.executemany("INSERT INTO settings VALUES (?, ?, ?)", rows)


def run_probe(config: Path) -> None:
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
            # OMP opens agent.db even with --no-session; keep probe state out of the live profile.
            shadow = root / "profile"
            shadow.mkdir()
            for name in ("extensions", "hooks"):
                source = config / name
                if source.is_dir():
                    (shadow / name).symlink_to(source.resolve(), target_is_directory=True)
            for name in ("config.yml",):
                source = config / name
                if source.is_file():
                    shutil.copyfile(source, shadow / name)
            copy_settings(config / "agent.db", shadow / "agent.db")
            env = {**os.environ, "PI_CODING_AGENT_DIR": str(shadow), "OMP_SKIP_SETUP": "1", "PWD": str(repo)}
            env.pop("OMP_PROFILE", None)
            env.pop("PI_PROFILE", None)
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
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repair", action="store_true", help="reconcile managed OMP extensions before checking")
    args = parser.parse_args()
    if not shutil.which("omp"):
        print("skip: OMP is not on PATH")
        return 0
    try:
        profile = reconcile("omp", args.repair)
        for root in profiles("omp", profile):
            try:
                run_probe(root)
            except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
                raise RuntimeError(f"{root}: {exc}") from exc
    except (OSError, ValueError, KeyError, RuntimeError, sqlite3.Error, subprocess.SubprocessError) as exc:
        print(f"DRIFT OMP live hook probe: {exc}")
        return 1
    print("ok OMP isolated-profile probe: shell control, merge gate and cc-safety-net in all declared profiles")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
