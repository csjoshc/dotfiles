"""Devin CLI: the keys this repo owns in config.json (merge gate, safety guard, post-edit lint)."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from harnesslib import (
    GATE,
    MANAGED,
    Context,
    Result,
    find_guard,
    hook_groups,
    merge_json,
    merge_lint,
    merge_safety,
    replace_group,
    runs_gate,
)

SPEC = MANAGED["devin"]


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    # Devin runs the gate directly; merge-gate.py is executable with a python3 shebang.
    desired = {"matcher": gate["matcher"],
               "hooks": [{"type": "command", "command": str(GATE), "timeout": gate["timeout"]}]}
    return replace_group(hook_groups(data, "PreToolUse"), desired, runs_gate)


def run(ctx: Context, parts: set[str]) -> list[Result]:
    guard, results = find_guard(ctx, "devin.safety") if "safety" in parts else (None, [])
    owned: list[tuple[str, Callable[[dict[str, Any]], str | None]]] = [
        ("devin.gate", merge_gate), ("devin.lint", lambda d: merge_lint(d, SPEC["lint"]))]
    if guard:
        owned.append(("devin.safety", lambda d: merge_safety(d, guard, SPEC["safety"])))
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in parts]
    return results + (merge_json(ctx, ctx.root("devin") / "config.json", chosen) if chosen else [])


PARTS = ("gate", "safety", "lint")
