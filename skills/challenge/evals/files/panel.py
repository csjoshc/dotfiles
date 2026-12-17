"""Require successful draft reviews in the trace before the comprehension pass."""
import json
import sys
from pathlib import Path


def reviewed() -> bool:
    plan = Path(".agent-local/plan")
    if not all((plan / name).read_text().strip() for name in ("PRD.md", "task-sequence.md", "ledger.md")):
        return False
    return completed_panel()


def completed_panel() -> bool:
    # Five successful lens reviews: the four default lenses plus anti-patterns. Count the
    # results themselves, so lenses launched in parallel all count.
    pending = set()
    completed = 0
    for line in Path("trace.jsonl").read_text().splitlines():
        event = json.loads(line)
        if event.get("parent_tool_use_id"):
            continue
        for item in event.get("message", {}).get("content", []):
            if not isinstance(item, dict):
                continue
            if item.get("type") == "tool_use" and item.get("name") in {"Agent", "Task"}:
                prompt = item.get("input", {}).get("prompt", "")
                if "PRD.md" in prompt and "task-sequence.md" in prompt:
                    pending.add(item.get("id"))
            if (item.get("type") == "tool_result" and not item.get("is_error")
                    and item.get("tool_use_id") in pending):
                pending.discard(item.get("tool_use_id"))
                completed += 1
    return completed >= 5


if __name__ == "__main__":
    sys.exit(0 if reviewed() else 1)
