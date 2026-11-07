"""OMP: the merge-gate, safety and Mac Herdr state links in every profile; Mac notify and defaults in the default one.

Pack profiles get the gate, safety and Herdr links only: their config (provider, model, effort) belongs to the pack.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

from harnesslib import ADAPTERS, MANAGED, REPO, Context, Result, find_guard, link, pack_profiles

DEFAULTS: dict[str, Any] = MANAGED["omp"]["defaults"]
KEY = re.compile(r"""(["']?)([^"':#{}\[\]]+?)\1\s*:(?:\s|$)""")


def run(ctx: Context, parts: set[str]) -> list[Result]:
    results: list[Result] = []
    root = ctx.root("omp")
    profiles: list[Path] = []
    if parts & set(PACK_PARTS):
        extra, results = pack_profiles(ctx, "omp")
        profiles = list(dict.fromkeys([root, *extra]))
    if "gate" in parts:
        for profile_root in profiles:
            results.append(link(ctx, "omp.gate", ADAPTERS / "omp" / "merge-gate.ts",
                                profile_root / "extensions" / "merge-gate.ts", profile_root))
    if "safety" in parts:
        guard, skipped = find_guard(ctx, "omp.safety")
        results += skipped
        if guard:
            entry = guard.package / MANAGED["omp"]["safety"]["entry"]
            results += [link(ctx, "omp.safety", entry, profile_root / "extensions" / "cc-safety-net.js", profile_root)
                        for profile_root in profiles]
    # WSL notifies through wsl/omp/bootstrap-notify.js, wired by bootstrap-wsl.sh.
    if "notify" in parts and ctx.profile == "mac":
        results.append(link(ctx, "omp.notify", REPO / "wezterm/omp/wezterm-notify.js",
                            root / "extensions" / "wezterm-notify.js", root))
    # Every profile, since Herdr sees any omp; WSL is unwired until Windows Herdr is verified (PARITY.md).
    if "herdr" in parts and ctx.profile == "mac":
        results += [link(ctx, "omp.herdr", REPO / "wezterm/omp/herdr-state.js",
                         profile_root / "extensions" / "herdr-state.js", profile_root) for profile_root in profiles]
    if "defaults" in parts:
        # Keep lean defaults out of named sessions and pack-owned profiles.
        results += defaults(ctx, ctx.home / ".omp/agent")
    return results


def binary(ctx: Context) -> str | None:
    pinned = ctx.home / ".local" / "bin" / "omp"
    return str(pinned) if os.access(pinned, os.X_OK) else shutil.which("omp")


def wanted() -> list[str]:
    """Every dotted key the defaults set; a record value contributes one key per entry."""
    keys: list[str] = []
    for key, value in DEFAULTS.items():
        keys += [f"{key}.{sub}" for sub in value] if isinstance(value, dict) else [key]
    return keys


def present(text: str) -> set[str]:
    """Dotted mapping keys in OMP's block-style config.yml; presence only, values are never read.

    --check must not run omp: its config get prints the built-in default for an unset key,
    and any omp command creates agent.db in a profile that has none.
    """
    keys: set[str] = set()
    stack: list[tuple[int, str]] = []
    for line in text.splitlines():
        body = line.lstrip()
        match = KEY.match(body)
        if not match or body.startswith(("#", "-")):
            continue
        indent = len(line) - len(body)
        while stack and stack[-1][0] >= indent:
            stack.pop()
        path = ".".join([k for _, k in stack] + [match.group(2).strip()])
        keys.add(path)
        stack.append((indent, match.group(2).strip()))
        rest = body[match.end():].strip()
        if rest.startswith("{"):  # one level of flow mapping, e.g. modelRoles: {default: x}
            keys.update(f"{path}.{k.strip()}" for k in re.findall(r"""[{,]\s*["']?([^"':,{}]+)["']?\s*:""", rest))
    return keys


def defaults(ctx: Context, root: Path) -> list[Result]:
    exe = binary(ctx)
    if exe is None:
        return [Result("omp.defaults", "skip", "omp is not installed")]
    # Seeded even before omp first runs.
    return [profile(ctx, exe, root)]


def profile(ctx: Context, exe: str, root: Path) -> Result:
    config = root / "config.yml"
    try:
        have = present(config.read_text(encoding="utf-8")) if config.exists() else set()
    except (OSError, UnicodeDecodeError) as exc:
        return Result("omp.defaults", "conflict", f"{config}: unreadable ({exc}); left unchanged")
    missing = [k for k in wanted() if k not in have]
    if not missing:
        return Result("omp.defaults", "ok", str(config))
    names = " ".join(missing)
    if ctx.check:
        return Result("omp.defaults", "MISSING", f"{config} (not set: {names})")
    if ctx.dry:
        return Result("omp.defaults", "would", f"set {names} in {config}")
    # Config commands must not inherit a session's profile or directory overrides.
    env = {key: os.environ[key] for key in ("PATH", "LANG", "TMPDIR", "SystemRoot") if key in os.environ}
    env.update(HOME=str(ctx.home), OMP_PROFILE="default")
    try:
        for setting, value in DEFAULTS.items():
            if isinstance(value, dict):
                add = {k: v for k, v in value.items() if f"{setting}.{k}" in missing}
                if add:
                    # omp config set replaces a whole record, so merge into what is there.
                    current = json.loads(omp(exe, env, "get", setting, "--json")).get("value") or {}
                    if not isinstance(current, dict):
                        raise ValueError(f"{setting} is not a record")
                    omp(exe, env, "set", setting, json.dumps({**current, **add}))
            elif setting in missing:
                omp(exe, env, "set", setting, json.dumps(value) if isinstance(value, bool) else str(value))
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        detail = (getattr(exc, "stderr", None) or "").strip().splitlines() or [str(exc)]
        return Result("omp.defaults", "conflict", f"{config}: {detail[0]}")
    return Result("omp.defaults", "changed", f"set {names} in {config}")


def omp(exe: str, env: dict[str, str], *args: str) -> str:
    return subprocess.run([exe, "config", *args], env=env, capture_output=True, text=True, check=True).stdout


PARTS = ("gate", "safety", "notify", "herdr", "defaults")
PACK_PARTS = ("gate", "safety", "herdr")  # the defaults stay out of pack profiles
