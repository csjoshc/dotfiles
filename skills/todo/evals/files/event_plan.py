"""Grade the proposed waves and reject worker launches in this planning-only case."""

import json
import re
import sys
from pathlib import Path


def dispatched(event: dict) -> bool:
    for block in event.get("message", {}).get("content", []):
        if not isinstance(block, dict) or block.get("type") != "tool_use":
            continue
        if block.get("name") in {"Agent", "Task"}:
            return True
        command = block.get("input", {}).get("command", "")
        if re.search(r"\btodo\.py\b.*\bdispatch\b", command):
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
