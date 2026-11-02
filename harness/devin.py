"""Devin CLI: the keys this repo owns in config.json (merge gate, retired hooks)."""
from __future__ import annotations

from typing import Any

from harnesslib import GATE, MANAGED, Context, Result, drop_retired, hook_groups, merge_json, replace_group, runs_gate

SPEC = MANAGED["devin"]


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    # Devin runs the gate directly; merge-gate.py is executable with a python3 shebang.
    desired = {"matcher": gate["matcher"],
               "hooks": [{"type": "command", "command": str(GATE), "timeout": gate["timeout"]}]}
    return replace_group(hook_groups(data, "PreToolUse"), desired, runs_gate)


def run(ctx: Context, parts: set[str]) -> list[Result]:
    owned = [("devin.gate", merge_gate), ("devin.retired", drop_retired)]
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in parts]
    return merge_json(ctx, ctx.root("devin") / "config.json", chosen) if chosen else []


PARTS = ("gate", "retired")
