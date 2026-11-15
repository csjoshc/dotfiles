"""OMP: the merge-gate, safety, edit-check, reply-gate, Herdr state and av inbox links in every profile; Mac notify and defaults in the default one.

Pack profiles get the gate, safety, edit-check, reply-gate, Herdr and av links only: their config (provider, model, effort) belongs to the pack.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any

from harnesslib import ADAPTERS, MANAGED, REPO, Context, Result, find_guard, link, pack_profiles

DEFAULTS: dict[str, Any] = MANAGED["omp"]["defaults"]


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
    if "lint" in parts:
        results += [link(ctx, "omp.lint", ADAPTERS / "omp" / "edit-check.ts",
                         profile_root / "extensions" / "edit-check.ts", profile_root)
                    for profile_root in profiles]
    if "reply" in parts:
        results += [link(ctx, "omp.reply", ADAPTERS / "omp" / "reply-gate.js",
                         profile_root / "extensions" / "reply-gate.js", profile_root) for profile_root in profiles]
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
    # Every profile on Mac and WSL: Herdr sees omp but has no screen-detection rules for it.
    if "herdr" in parts and ctx.profile in {"mac", "wsl"}:
        results += [link(ctx, "omp.herdr", REPO / "wezterm/omp/herdr-state.js",
                         profile_root / "extensions" / "herdr-state.js", profile_root) for profile_root in profiles]
    # Every profile: omp has no inbox of its own, so this extension is how av posts to a session.
    if "av" in parts:
        results += [link(ctx, "omp.av", REPO / "av/adapters/omp/av-inbox.js",
                         profile_root / "extensions" / "av-inbox.js", profile_root) for profile_root in profiles]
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


def present(text: str) -> set[tuple[str, ...]]:
    """Mapping key paths in OMP's config.yml; yq returns no scalar values.

    --check must not run omp: its config get prints the built-in default for an unset key,
    and any omp command creates agent.db in a profile that has none.
    """
    output = subprocess.run(
        ["yq", "eval", "--output-format=json", "--no-colors", "--yaml-fix-merge-anchor-to-spec=true",
         '{"kind": tag, "paths": (explode(.) | [.. | path])}', "-"],
        input=text, capture_output=True, text=True, check=True, timeout=5,
    ).stdout
    data = json.loads(output)
    if not isinstance(data, dict) or data.get("kind") not in ("!!map", "!!null"):
        raise ValueError("expected one YAML mapping")
    paths = data.get("paths")
    if not isinstance(paths, list) or not all(
        isinstance(path, list) and all(type(key) in (str, int) for key in path) for path in paths
    ):
        raise ValueError("invalid yq paths")
    return {tuple(path) for path in paths if path and all(isinstance(key, str) for key in path)}


def defaults(ctx: Context, root: Path) -> list[Result]:
    exe = binary(ctx)
    if exe is None:
        return [Result("omp.defaults", "skip", "omp is not installed")]
    # Seeded even before omp first runs.
    return [profile(ctx, exe, root)]


def profile(ctx: Context, exe: str, root: Path) -> Result:
    config = root / "config.yml"
    try:
        have = present(config.read_text(encoding="utf-8") if config.exists() else "")
    except (OSError, ValueError, subprocess.SubprocessError):
        return Result("omp.defaults", "conflict",
                      f"{config}: cannot read YAML; requires one mapping and Mike Farah yq >=4.47.1; left unchanged")
    missing = [k for k in wanted() if tuple(k.split(".")) not in have]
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


PARTS = ("gate", "safety", "lint", "reply", "notify", "herdr", "av", "defaults")
PACK_PARTS = ("gate", "safety", "lint", "reply", "herdr", "av")  # the defaults stay out of pack profiles
