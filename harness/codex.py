"""Codex: the keys this repo owns in hooks.json (merge gate, safety guard, WSL notify hooks) and config.toml."""
from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from harnesslib import (
    ADAPTERS,
    MANAGED,
    REPO,
    WORKTREE_GUARD,
    Conflict,
    Context,
    Result,
    command,
    find_guard,
    hook_groups,
    merge_json,
    merge_safety,
    python_command,
    replace_group,
    runs_gate,
    runs_guard,
    worst,
)

SPEC = MANAGED["codex"]
NOTIFY_CALLBACK = REPO / "wsl/codex_notify.py"


def merge_gate(data: dict[str, Any]) -> str | None:
    gate = SPEC["gate"]
    desired = {"matcher": gate["matcher"], "hooks": [{
        "type": "command",
        "command": command("/bin/sh", str(ADAPTERS / "codex" / "merge-gate.sh")),
        "timeout": gate["timeout"],
        "statusMessage": "merge-gate",
    }]}
    guard = {"matcher": gate["worktree"]["matcher"], "hooks": [{
        "type": "command",
        "command": python_command(str(WORKTREE_GUARD)),
        "timeout": gate["worktree"]["timeout"],
        "statusMessage": "worktree-guard",
    }]}
    groups = hook_groups(data, "PreToolUse")
    return worst([replace_group(groups, desired, runs_gate),
                  replace_group(groups, guard, runs_guard)])


def merge_notify(data: dict[str, Any], events: dict[str, int]) -> str | None:
    hook = python_command(str(NOTIFY_CALLBACK))
    labels = []
    for event, timeout in events.items():
        groups = hook_groups(data, event)
        if any(h.get("command") == hook for group in groups for h in group.get("hooks", [])):
            continue
        groups.append({"hooks": [{"type": "command", "command": hook, "timeout": timeout}]})
        labels.append("MISSING")
    return worst(labels)


def read_toml(path: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise Conflict(f"{path}: invalid TOML ({exc}); left unchanged") from exc


def inline_hooks(ctx: Context) -> bool:
    """Codex also reads hooks from config.toml; a separate JSON source would run them twice."""
    config = ctx.root("codex") / "config.toml"
    hooks = ctx.root("codex") / "hooks.json"
    return not hooks.exists() and config.is_file() and "hooks" in read_toml(config)


def config_notify(ctx: Context) -> Result:
    """Check only: `notify` holds one command and another client may own it (BOM.md)."""
    config = ctx.root("codex") / "config.toml"
    if not config.is_file():
        return Result("codex.config_notify", "skip", f"{config} does not exist")
    want = ctx.expand(SPEC["config_notify"]["mac"])
    current = read_toml(config).get("notify") or []
    if current[:1] == [want]:
        return Result("codex.config_notify", "ok", str(config))
    # Apply only reports it: replacing another client's notify needs the user's decision.
    label = "note" if not ctx.check else "MISSING" if not current else "DRIFT"
    return Result("codex.config_notify", label,
                  f"{config}: notify should start with {want}; chain another client after --then (BOM.md)")


def run(ctx: Context, parts: set[str]) -> list[Result]:
    try:
        return apply(ctx, parts)
    except Conflict as exc:
        # An unreadable config.toml must not stop the harnesses that run after this one.
        return [Result(f"codex.{p}", "conflict", str(exc)) for p in sorted(parts)]


def apply(ctx: Context, parts: set[str]) -> list[Result]:
    path = ctx.root("codex") / "hooks.json"
    results = []
    json_parts = [p for p in ("gate", "safety", "notify")
                  if p in parts and (p != "notify" or ctx.profile == "wsl")]
    if json_parts and ctx.root("codex").is_dir() and inline_hooks(ctx):
        results += [Result(f"codex.{p}", "skip", "existing inline hooks in config.toml preserved") for p in json_parts]
        json_parts = []
    guard = None
    if "safety" in json_parts:
        guard, skipped = find_guard(ctx, "codex.safety")
        results += skipped
    owned = [("codex.gate", merge_gate), ("codex.notify", lambda d: merge_notify(d, SPEC["notify_hooks"]["wsl"]))]
    if guard:
        owned.append(("codex.safety", lambda d: merge_safety(d, guard, SPEC["safety"])))
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in json_parts]
    if chosen:
        results += merge_json(ctx, path, chosen)
    if "notify" in parts and ctx.profile == "mac":
        results.append(config_notify(ctx))
    return results


PARTS = ("gate", "safety", "notify")
