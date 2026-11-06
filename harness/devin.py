"""Devin CLI: the keys this repo owns in config.json (merge gate, safety guard, retired hooks)."""
from __future__ import annotations

from typing import Any

from harnesslib import (
    GATE,
    MANAGED,
    Context,
    Result,
    command,
    drop_retired,
    find_guard,
    hook_groups,
    merge_json,
    merge_safety,
    replace_group,
    runs_gate,
    worst,
)

SPEC = MANAGED["devin"]


def merge_notify(data: dict[str, Any], notify: str) -> str | None:
    labels = []
    for event, state in SPEC["notify"]["events"].items():
        old = (f'if [ -n "${{ORCA_PANE_KEY:-}}" ]; then ORCA_STATUS_PROVIDER=devin '
               f'{command(notify, state)} >/dev/null 2>&1 || true; fi')
        hook = (f'if [ -n "${{ORCA_PANE_KEY:-}}" ]; then export ORCA_STATUS_PROVIDER=devin; '
                f'exec {command(notify, state)} >/dev/null 2>&1; fi')
        groups = hook_groups(data, event)
        for group in groups:
            if group.get("matcher", "") == "":
                for item in group.get("hooks", []):
                    if item.get("command") == old:
                        item["command"] = hook
                        labels.append("DRIFT")
        if not any(g.get("matcher", "") == "" and h.get("command") == hook
                   for g in groups for h in g.get("hooks", [])):
            groups.append({"matcher": "", "hooks": [{"type": "command", "command": hook,
                                                     "timeout": SPEC["notify"]["timeout"]}]})
            labels.append("MISSING")
    return worst(labels)


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    # Devin runs the gate directly; merge-gate.py is executable with a python3 shebang.
    desired = {"matcher": gate["matcher"],
               "hooks": [{"type": "command", "command": str(GATE), "timeout": gate["timeout"]}]}
    return replace_group(hook_groups(data, "PreToolUse"), desired, runs_gate)


def run(ctx: Context, parts: set[str]) -> list[Result]:
    guard, results = find_guard(ctx, "devin.safety") if "safety" in parts else (None, [])
    owned = [("devin.gate", merge_gate), ("devin.retired", drop_retired)]
    if "notify" in parts:
        if ctx.profile == "mac":
            owned.append(("devin.notify", lambda d: merge_notify(d, ctx.expand(SPEC["notify"]["command"]))))
        else:
            results.append(Result("devin.notify", "skip", "Orca notifications require the local mac profile"))
    if guard:
        owned.append(("devin.safety", lambda d: merge_safety(d, guard, SPEC["safety"])))
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in parts]
    return results + (merge_json(ctx, ctx.root("devin") / "config.json", chosen) if chosen else [])


PARTS = (
    "gate",
    "notify",
    "retired",
    "safety",
)
