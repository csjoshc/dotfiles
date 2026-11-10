#!/usr/bin/env python3
"""Smoke-test a coding harness and report its first-turn token cost (input + cache read + write).

Runs one trivial prompt in a fresh directory, so ambient context (system prompt, tool schemas,
AGENTS.md, skills) is the cost; compare the numbers before and after a config change.
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROMPT = "Reply with exactly: ok. Do not use any tools."


def parse_omp(out):
    """OMP --mode json: usage on each turn_end message, tool calls as tool_execution events."""
    first, tools, text = None, 0, ""
    for event in _events(out):
        if event.get("type") == "turn_end" and first is None:
            usage = event["message"].get("usage") or {}
            first = usage.get("input", 0) + usage.get("cacheRead", 0) + usage.get("cacheWrite", 0)
            text = json.dumps(event["message"].get("content", ""))
        tools += str(event.get("type", "")).startswith("tool_execution_start")
    return first, tools, text


def parse_opencode(out):
    """opencode run --format json: tokens on each step_finish part, tool_use events per call."""
    first, tools, text = None, 0, ""
    for event in _events(out):
        part = event.get("part", {})
        if event.get("type") == "step_finish" and first is None:
            t = part.get("tokens", {})
            first = t.get("input", 0) + t.get("cache", {}).get("read", 0) + t.get("cache", {}).get("write", 0)
        tools += event.get("type") == "tool_use"
        text += part.get("text", "") if event.get("type") == "text" else ""
    return first, tools, text


def _events(out):
    for line in out.splitlines():
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            continue


def probe(harness, model, prompt, timeout):
    if harness == "omp":
        # The wrapper is a zsh function that loads its own env, so it runs through zsh -ic.
        # Set HARNESS_PROBE_OMP_WRAPPER to your private wrapper; the default is the plain omp binary.
        wrapper = os.environ.get("HARNESS_PROBE_OMP_WRAPPER", "omp")
        flags = f"--model {model} " if model else ""
        cmd = ["zsh", "-ic", f"{wrapper} -p --mode json --no-session {flags}'{prompt}'"]
        parse = parse_omp
    else:
        # --standalone avoids attaching to the shared background service and its session state.
        cmd = ["opencode", "run", "--standalone", "--format", "json"]
        cmd += ["--model", model] if model else []
        cmd.append(prompt)
        parse = parse_opencode
    start = time.monotonic()
    # Under $HOME so OMP loads ~/AGENTS.md like a real session; a system temp dir would skip it.
    cache = Path.home() / ".cache"
    cache.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=cache) as cwd:
        # opencode reads $PWD, not the process cwd; a stale PWD points it at the caller's directory.
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd, env={**os.environ, "PWD": cwd})
    tokens, tools, text = parse(run.stdout)
    return {
        "harness": harness, "model": model, "exit": run.returncode, "first_turn_tokens": tokens,
        "tool_calls": tools, "replied_ok": "ok" in text.lower(),
        "seconds": round(time.monotonic() - start, 1),
    }


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("harness", choices=["omp", "opencode"], nargs="+", help="harnesses to probe")
    ap.add_argument("--model", help="harness-specific model id; default is the harness default")
    ap.add_argument("--prompt", default=PROMPT, help="prompt to send (default: ask for a bare ok)")
    ap.add_argument("--timeout", type=int, default=120, help="seconds to wait for each harness")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    results = [probe(h, args.model, args.prompt, args.timeout) for h in args.harness]
    for r in results:
        print(json.dumps(r))
    return int(any(r["exit"] or r["first_turn_tokens"] is None or not r["replied_ok"] for r in results))


if __name__ == "__main__":
    sys.exit(main())
