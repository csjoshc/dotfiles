"""OpenCode: the keys this repo owns in opencode.json (skill and secret rules), the gate and safety plugins."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from harnesslib import ADAPTERS, MANAGED, REPO, Conflict, Context, Result, find_guard, link, merge_json

SPEC = MANAGED["opencode"]
SKILLS = REPO / "skills"


def skills_rules(skills: Path = SKILLS) -> list[dict[str, str]]:
    # opencode v2 reads a `permissions` rule array. `*` also matches `/`, so one rule covers the tree.
    resource = str(skills / "*")
    return [{"action": "external_directory", "resource": resource, "effect": "allow"},
            {"action": "read", "resource": resource, "effect": "allow"}]


def deny_rules(ctx: Context) -> list[dict[str, str]]:
    return [{"action": "read", "resource": ctx.expand(r), "effect": "deny"} for r in SPEC["deny_read"]]


def merge_permissions(data: dict[str, Any], wanted: list[dict[str, str]], legacy_home: Path) -> str | None:
    rules = data.get("permissions") or []
    if not isinstance(rules, list):
        raise Conflict("permissions is not a list; left unchanged")
    if not all(isinstance(r, dict) for r in rules):
        raise Conflict("permissions has an entry that is not a rule object; left unchanged")
    legacy = {"~/.skills/*", str(legacy_home / ".skills" / "*")}
    kept = [r for r in rules if not (r.get("action") in {"external_directory", "read"}
                                     and r.get("resource") in legacy and r.get("effect") == "allow")]
    # Appended last, so a later broad rule the user wrote cannot be shadowed by reordering ours.
    kept += [r for r in wanted if r not in kept]
    v1 = (data.get("permission") or {}).get("external_directory")
    stale_v1 = isinstance(v1, dict) and any(p in v1 for p in ("~/.skills/**", str(legacy_home / ".skills" / "**")))
    if isinstance(v1, dict):
        for p in ("~/.skills/**", str(legacy_home / ".skills" / "**")):
            v1.pop(p, None)
    if kept == rules and not stale_v1:
        return None
    data["permissions"] = kept
    return "MISSING" if len(kept) > len(rules) else "DRIFT"


def run(ctx: Context, parts: set[str]) -> list[Result]:
    root = ctx.root("opencode")
    results = []
    if "permissions" in parts:
        wanted = skills_rules() + deny_rules(ctx)
        results += merge_json(ctx, root / "opencode.json",
                              [("opencode.permissions", lambda d: merge_permissions(d, wanted, ctx.home))])
    if "gate" in parts:
        results.append(link(ctx, "opencode.gate", ADAPTERS / "opencode" / "merge-gate.ts",
                            root / "plugins" / "merge-gate.ts", root))
    if "safety" in parts:
        guard, skipped = find_guard(ctx, "opencode.safety")
        results += skipped
        if guard:
            results.append(link(ctx, "opencode.safety", guard.package / SPEC["safety"]["entry"],
                                root / "plugins" / "cc-safety-net.js", root))
    return results


PARTS = ("permissions", "gate", "safety")
