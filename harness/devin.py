"""Devin CLI: the keys this repo owns in config.json (attribution, imports, merge gate, safety guard, post-edit lint,
the unattended-prompt hook, secret-store deny rules, av's lifecycle hooks)."""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from harnesslib import (
    MANAGED,
    WORKTREE_GUARD,
    Conflict,
    Context,
    Result,
    find_guard,
    gate_command,
    hook_groups,
    merge_av,
    merge_deny,
    merge_json,
    merge_lint,
    merge_safety,
    merge_unattended,
    python_command,
    replace_group,
    runs_gate,
    runs_guard,
    worst,
)

SPEC = MANAGED["devin"]


def merge_attribution(data: dict[str, Any]) -> str | None:
    # `is` keeps 0 and "" from passing as false.
    if data.get("attribution") is SPEC["attribution"]:
        return None
    label = "DRIFT" if "attribution" in data else "MISSING"
    data["attribution"] = SPEC["attribution"]
    return label


def merge_imports(data: dict[str, Any]) -> str | None:
    """The other tools' configs Devin must not import; providers this repo does not list stay as set."""
    current = data.setdefault("read_config_from", {})
    if not isinstance(current, dict):
        raise Conflict("read_config_from is not an object; left unchanged")
    labels: list[str | None] = []
    for provider, wanted in SPEC["imports"]["read_config_from"].items():
        if current.get(provider) is not wanted:
            labels.append("DRIFT" if provider in current else "MISSING")
            current[provider] = wanted
    return worst(labels)


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    # Devin blocks only on exit 2: merge-gate.sh passes the gate's through and uses it for its own failures.
    desired = {"matcher": gate["matcher"],
               "hooks": [{"type": "command", "command": gate_command(), "timeout": gate["timeout"]}]}
    guard = {"matcher": gate["worktree"]["matcher"],
             "hooks": [{"type": "command", "command": str(WORKTREE_GUARD),
                        "timeout": gate["worktree"]["timeout"]}]}
    groups = hook_groups(data, "PreToolUse")
    return worst([replace_group(groups, desired, runs_gate),
                  replace_group(groups, guard, runs_guard)])


def run(ctx: Context, parts: set[str]) -> list[Result]:
    guard, results = find_guard(ctx, "devin.safety") if "safety" in parts else (None, [])
    owned: list[tuple[str, Callable[[dict[str, Any]], str | None]]] = [
        ("devin.attribution", merge_attribution), ("devin.imports", merge_imports), ("devin.gate", merge_gate),
        ("devin.lint", lambda d: merge_lint(d, SPEC["lint"])),
        ("devin.unattended", lambda d: merge_unattended(d, SPEC["unattended"])),
        ("devin.deny", lambda d: merge_deny(d, SPEC["deny"])),
        ("devin.av", lambda d: merge_av(
            d, python_command(ctx.expand(SPEC["av"]["command"]), "hook", "agent", "--harness", "devin"),
            SPEC["av"]["events"]))]
    if guard:
        owned.append(("devin.safety", lambda d: merge_safety(d, guard, SPEC["safety"])))
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in parts]
    return results + (merge_json(ctx, ctx.root("devin") / "config.json", chosen) if chosen else [])


PARTS = ("attribution", "imports", "gate", "safety", "lint", "unattended", "deny", "av")
