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
    pending = {}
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
                    pending[item["id"]] = completed
            if item.get("type") == "tool_result" and not item.get("is_error"):
                prior = pending.pop(item.get("tool_use_id"), None)
                if prior is not None:
                    # The greenfield fixture needs four default lenses plus anti-patterns.
                    if prior >= 5:
                        return True
                    completed += 1
    return False


if __name__ == "__main__":
    sys.exit(0 if reviewed() else 1)
