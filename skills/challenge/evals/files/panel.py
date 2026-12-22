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


def report(item: dict, role: str) -> bool:
    if item.get("is_error"):
        return False
    body = item.get("content", "")
    if isinstance(body, list):
        body = "\n".join(b.get("text", "") for b in body if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(body, str):
        return False
    if role == "comprehension":
        return bool(re.search(r"^[ \t#>*_-]*slice\b.+?\bguesses(?:[ *]*:|[ *]*\n)\s*\S", body, re.I | re.M | re.S))
    return single_verdict(body)


def single_verdict(body: str) -> bool:
    verdicts = re.findall(r"^[ \t#>*_-]*verdict[ *]*:[ *]*(.*)$", body, re.I | re.M)
    return len(verdicts) == 1 and bool(re.fullmatch(
        r"(ship|change|rework)\b[ *]*(?:[.,:!-][^|]*)?", verdicts[0], re.I,
    ))


def launch(item: dict, seen: set[str], completed: set[str]) -> tuple[str, str] | None:
    args = item.get("input", {})
    key = item.get("id")
    if not key or key in seen or args.get("run_in_background"):
        return None
    seen.add(key)
    role = assignment(args.get("prompt", ""))
    if role in LENSES or (role == "comprehension" and completed == LENSES):
        return key, role
    return None


def completed_panel() -> bool:
    pending: dict[str, str] = {}
    completed: set[str] = set()
    seen: set[str] = set()
    overlapped = False
    for item in trace_items():
        if item.get("type") == "tool_use" and item.get("name") in {"Agent", "Task"}:
            if reviewer := launch(item, seen, completed):
                key, role = reviewer
                pending[key] = role
                overlapped = overlapped or LENSES.issubset(pending.values())
        elif item.get("type") == "tool_result":
            # Consume even early results. A later retry cannot retroactively create overlap.
            role = pending.pop(item.get("tool_use_id", ""), "")
            if overlapped and role and report(item, role):
                if role == "comprehension":
                    return True
                completed.add(role)
    return False


if __name__ == "__main__":
    sys.exit(0 if reviewed() else 1)
