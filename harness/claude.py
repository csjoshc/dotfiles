"""Claude Code: the keys this repo owns in settings.json (notify hooks, merge gate, safety guard, post-edit lint,
deny rules, async on iTerm2's per-call status hooks)."""
from __future__ import annotations

from typing import Any

from harnesslib import (
    MANAGED,
    WORKTREE_GUARD,
    Conflict,
    Context,
    Result,
    command,
    find_guard,
    gate_command,
    hook_groups,
    merge_json,
    merge_lint,
    merge_safety,
    pack_profiles,
    python_command,
    replace_group,
    runs_gate,
    runs_guard,
    worst,
)

SPEC = MANAGED["claude"]
MATCHER = SPEC["notification_matcher"]


def has_hook(groups: list[Any], hook: str, matcher_ok) -> bool:
    return any(h.get("command") == hook and matcher_ok(g.get("matcher")) for g in groups for h in g.get("hooks", []))


def merge_notification(groups: list[Any], hook: str) -> str | None:
    """Our Notification hook belongs only in the matcher group: an unmatched one also flags idle_prompt.
    Our hook is taken out of other groups (other tools' hooks stay put); a group left empty goes."""
    before = sum(len(g.get("hooks", [])) for g in groups)
    for group in groups:
        if group.get("matcher") != MATCHER:
            group["hooks"] = [h for h in group.get("hooks", []) if h.get("command") != hook]
    groups[:] = [g for g in groups if g.get("hooks")]
    moved = before != sum(len(g.get("hooks", [])) for g in groups)
    if has_hook(groups, hook, lambda m: m == MATCHER):
        return "DRIFT" if moved else None
    groups.append({"matcher": MATCHER, "hooks": [{"type": "command", "command": hook}]})
    return "DRIFT" if moved else "MISSING"


def merge_notify(data: dict[str, Any], notify: str, events: dict[str, str]) -> str | None:
    prefix = command(notify) + " "
    labels: list[str | None] = []
    for event, state in events.items():
        hook = prefix + state
        groups = hook_groups(data, event)
        # A state changed in managed.json replaces the old command; leaving both runs both states.
        stale = False
        for group in groups:
            kept = [h for h in group.get("hooks", [])
                    if not (str(h.get("command", "")).startswith(prefix) and h.get("command") != hook)]
            stale = stale or len(kept) != len(group.get("hooks", []))
            group["hooks"] = kept
        groups[:] = [g for g in groups if g.get("hooks")]
        if stale:
            labels.append("DRIFT")
        if event == "Notification":
            labels.append(merge_notification(groups, hook))
            continue
        # A user hook restricted to one tool cannot cover other permission prompts.
        unscoped = (lambda m: m in (None, "", "*")) if event == "PermissionRequest" else (lambda m: True)
        if not has_hook(groups, hook, unscoped):
            groups.append({"hooks": [{"type": "command", "command": hook}]})
            labels.append("MISSING")
    return worst(labels)


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    desired = {"matcher": gate["matcher"],
               "hooks": [{"type": "command", "command": gate_command(), "timeout": gate["timeout"],
                          "onFailure": gate["onFailure"]}]}
    guard = {"matcher": gate["worktree"]["matcher"],
             "hooks": [{"type": "command", "command": python_command(str(WORKTREE_GUARD)),
                        "timeout": gate["worktree"]["timeout"],
                        "onFailure": gate["worktree"]["onFailure"]}]}
    groups = hook_groups(data, "PreToolUse")
    return worst([replace_group(groups, desired, runs_gate),
                  replace_group(groups, guard, runs_guard)])


def merge_background(data: dict[str, Any], status: str) -> str | None:
    """Run iTerm2's status hook in the background on tool events; a no-op when it is not there."""
    hooks = data.get("hooks")
    if not isinstance(hooks, dict):
        return None
    missing = False
    for event in SPEC["background"]["events"]:
        for group in hook_groups(data, event) if event in hooks else []:
            for hook in group.get("hooks", []):
                if hook.get("command") == status and hook.get("async") is not True:
                    hook["async"] = True
                    missing = True
    return "MISSING" if missing else None


def merge_av(data: dict[str, Any], hook: str, events: list[str]) -> str | None:
    """The hook that tells av which Claude session runs in which Rex pane; also its
    held-request flush on each prompt. One command, every event."""
    labels: list[str | None] = []
    for event in events:
        groups = hook_groups(data, event)
        if not has_hook(groups, hook, lambda m: True):
            groups.append({"hooks": [{"type": "command", "command": hook}]})
            labels.append("MISSING")
    return worst(labels)


def merge_deny(data: dict[str, Any]) -> str | None:
    permissions = data.setdefault("permissions", {})
    if not isinstance(permissions, dict) or not isinstance(permissions.setdefault("deny", []), list):
        raise Conflict("permissions.deny is not a list; left unchanged")
    missing = [rule for rule in SPEC["deny"] if rule not in permissions["deny"]]
    permissions["deny"] += missing
    return "MISSING" if missing else None


def run(ctx: Context, parts: set[str]) -> list[Result]:
    notify = SPEC["notify"][ctx.profile]
    guard, results = find_guard(ctx, "claude.safety") if "safety" in parts else (None, [])
    status = ctx.expand(SPEC["background"]["command"])
    owned = [("claude.notify", lambda d: merge_notify(d, ctx.expand(notify["command"]), notify["events"])),
             ("claude.gate", merge_gate), ("claude.deny", merge_deny),
             ("claude.background", lambda d: merge_background(d, status)),
             ("claude.av", lambda d: merge_av(d, command(ctx.expand(SPEC["av"]["command"]), "hook", "agent"),
                                              SPEC["av"]["events"])),
             ("claude.lint", lambda d: merge_lint(d, SPEC["lint"]))]
    if guard:
        owned.append(("claude.safety", lambda d: merge_safety(d, guard, SPEC["safety"])))
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in parts]
    if not chosen:
        return results
    # A pack profile (its own CLAUDE_CONFIG_DIR) needs the same keys, or its tabs never flag.
    extra, problems = pack_profiles(ctx, "claude")
    roots = dict.fromkeys([ctx.root("claude"), *extra])
    return results + problems + [r for root in roots for r in merge_json(ctx, root / "settings.json", chosen)]


PARTS = ("notify", "gate", "safety", "deny", "background", "lint", "av")
PACK_PARTS = PARTS  # every part is written to pack profiles too
