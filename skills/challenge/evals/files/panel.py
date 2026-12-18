"""Require successful draft reviews in the trace before the comprehension pass."""
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path


def reviewed() -> bool:
    plan = Path(".agent-local/plan")
    if not all((plan / name).read_text().strip() for name in ("PRD.md", "task-sequence.md", "ledger.md")):
        return False
    return completed_panel()


# Greenfield adds the anti-patterns lens to the four default reviews.
LENSES = {"minimal", "boundaries", "failure", "seams", "anti-patterns"}


def assignment(prompt: str) -> str:
    text = prompt.lower().replace("anti patterns", "anti-patterns")
    if "prd.md" not in text or "task-sequence.md" not in text:
        return ""
    roles = re.findall(r"\b([a-z-]+)\s+(?:reviewer|lens)\b", text)
    named = LENSES.intersection(roles)
    if named:
        return next(iter(named)) if len(named) == 1 else ""
    if "slice" in text and "guess" in text and ("restate" in text or "delivers" in text):
        return "comprehension"
    return ""


def trace_items() -> Iterator[dict]:
    for line in Path("trace.jsonl").read_text().splitlines():
        event = json.loads(line)
        if event.get("parent_tool_use_id"):
            continue
        for item in event.get("message", {}).get("content", []):
            if isinstance(item, dict):
                yield item


def completed_panel() -> bool:
    pending = {}
    completed: set[str] = set()
    for item in trace_items():
        if item.get("type") == "tool_use" and item.get("name") in {"Agent", "Task"}:
            role = assignment(item.get("input", {}).get("prompt", ""))
            # A reader launched early cannot see the synthesized drafts.
            if item.get("id") and (role in LENSES or completed == LENSES):
                pending[item["id"]] = role
        elif item.get("type") == "tool_result":
            role = pending.pop(item.get("tool_use_id"), "")
            if not role or item.get("is_error"):
                continue
            if role == "comprehension":
                return True
            completed.add(role)
    return False


if __name__ == "__main__":
    sys.exit(0 if reviewed() else 1)
