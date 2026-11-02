"""Claude Code: the keys this repo owns in settings.json (notify hooks, merge gate, deny rules)."""
from __future__ import annotations

from typing import Any

from common import (
    GATE,
    MANAGED,
    Conflict,
    Context,
    Result,
    command,
    hook_groups,
    merge_json,
    replace_group,
    runs_gate,
    worst,
)

SPEC = MANAGED["claude"]
MATCHER = SPEC["notification_matcher"]


def merge_notify(data: dict[str, Any], notify: str, events: dict[str, str]) -> str | None:
    labels = []
    for event, state in events.items():
        hook = command(notify) + " " + state
        groups = hook_groups(data, event)
        managed: dict[str, Any] = {"hooks": [{"type": "command", "command": hook}]}
        if event == "Notification":
            # An unmatched group would still flag idle_prompt. Take only our own hook out of it
            # (other tools' hooks stay put); a group left empty is dropped.
            before = len([h for g in groups for h in g.get("hooks", [])])
            for group in groups:
                if group.get("matcher") != MATCHER:
                    group["hooks"] = [h for h in group.get("hooks", []) if h.get("command") != hook]
            groups[:] = [g for g in groups if g.get("hooks")]
            moved = before != len([h for g in groups for h in g.get("hooks", [])])
            managed["matcher"] = MATCHER
            if not any(g.get("matcher") == MATCHER and any(h.get("command") == hook for h in g.get("hooks", []))
                       for g in groups):
                groups.append(managed)
                labels.append("DRIFT" if moved else "MISSING")
            elif moved:
                labels.append("DRIFT")
        # A user hook restricted to one tool cannot cover other permission prompts.
        elif not any(h.get("command") == hook
                     and (event != "PermissionRequest" or group.get("matcher") in (None, "", "*"))
                     for group in groups for h in group.get("hooks", [])):
            groups.append(managed)
            labels.append("MISSING")
    return worst(labels)


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    desired = {"matcher": gate["matcher"],
               "hooks": [{"type": "command", "command": command("python3", str(GATE)), "timeout": gate["timeout"]}]}
    return replace_group(hook_groups(data, "PreToolUse"), desired, runs_gate)


def merge_deny(data: dict[str, Any]) -> str | None:
    permissions = data.setdefault("permissions", {})
    if not isinstance(permissions, dict) or not isinstance(permissions.setdefault("deny", []), list):
        raise Conflict("permissions.deny is not a list; left unchanged")
    missing = [rule for rule in SPEC["deny"] if rule not in permissions["deny"]]
    permissions["deny"] += missing
    return "MISSING" if missing else None


def run(ctx: Context, parts: set[str]) -> list[Result]:
    path = ctx.root("claude") / "settings.json"
    results = []
    if "notify" in parts:
        notify = SPEC["notify"][ctx.profile]
        results.append(merge_json(ctx, "claude.notify", path,
                                  lambda d: merge_notify(d, ctx.expand(notify["command"]), notify["events"])))
    if "gate" in parts:
        results.append(merge_json(ctx, "claude.gate", path, merge_gate))
    if "deny" in parts:
        results.append(merge_json(ctx, "claude.deny", path, merge_deny))
    return results


PARTS = ("notify", "gate", "deny")
