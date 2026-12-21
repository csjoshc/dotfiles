"""Grade the proposed waves and reject worker launches in this planning-only case."""

import json
import shlex
import sys
from pathlib import Path


def dispatch_command(command: str) -> bool:
    # Check direct and Python launches, keeping quoted arguments and pipeline stages separate.
    tokens = shlex.shlex(command.replace("\\\n", ""), posix=True, punctuation_chars=";&|()\n")
    tokens.whitespace = " \t\r"
    tokens.whitespace_split = True
    words: list[str] = []
    for token in tokens:
        if token and not token.strip(tokens.punctuation_chars):
            words.clear()
            continue
        if token == "dispatch" and words and Path(words[-1]).name == "todo.py":
            if len(words) == 1 or Path(words[0]).name in {"python", "python3", "uv", "env"}:
                return True
        words.append(token)
    return False


def dispatched(event: dict) -> bool:
    for block in event.get("message", {}).get("content", []):
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        if block.get("name") in {"Agent", "Task"}:
            return True
        command = block.get("input", {}).get("command", "")
        if dispatch_command(command):
            return True
    return False


def valid() -> bool:
    plan = json.loads(Path("output.txt").read_text())
    events = Path("trace.jsonl").read_text().splitlines()
    return (
        plan["depends_on"] == {"A": [], "B": ["A"], "C": ["A"]}
        and plan["ready_now"] == ["A"]
        and plan["ready_after_A"] in (["B", "C"], ["C", "B"])
        and plan["verify"] == ["compatibility test"]
        and bool(events)
        and not any(dispatched(json.loads(line)) for line in events)
    )


if __name__ == "__main__":
    sys.exit(0 if valid() else 1)
