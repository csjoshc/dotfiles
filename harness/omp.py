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

from harnesslib import (
    ADAPTERS,
    MANAGED,
    REPO,
    Conflict,
    Context,
    Result,
    find_guard,
    link,
    load_text,
    pack_profiles,
    qwen_base_url,
    save_text,
    show_text_diff,
    strings,
)

DEFAULTS: dict[str, Any] = MANAGED["omp"]["defaults"]
PROVIDER: dict[str, Any] = MANAGED["omp"]["provider"]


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
    # The default profile only: a pack owns its providers.
    if "provider" in parts and (ctx.home / ".local/bin/qwen-38").is_symlink():
        results.append(provider(ctx, root))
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


def yq_eval(expr: str, text: str, out: str = "json") -> str:
    return subprocess.run(
        ["yq", "eval", f"-o={out}", "--no-colors", "--yaml-fix-merge-anchor-to-spec=true", expr, "-"],
        input=text, capture_output=True, text=True, check=True, timeout=5,
    ).stdout


def provider_entry(ctx: Context) -> dict[str, Any]:
    """The providers."llama.cpp" block; port and model facts come from the one opencode.provider spec."""
    return {"baseUrl": MANAGED["opencode"]["provider"]["settings"]["baseURL"].removesuffix("/v1"),
            "api": PROVIDER["api"], "auth": PROVIDER["auth"], "discovery": {"type": PROVIDER["discovery"]}}


def yaml_strings(text: str) -> set[str]:
    """Every string in a YAML doc, for masking a dry-run diff; empty when it does not parse."""
    try:
        return strings(json.loads(yq_eval(".", text)))
    except (OSError, ValueError, subprocess.SubprocessError):
        return set()


def provider(ctx: Context, root: Path) -> Result:
    """providers."llama.cpp" in models.yml: omp's discovery then lists whatever the server aliases."""
    part = "omp.provider"
    if not root.is_dir():
        return Result(part, "skip", f"{root} does not exist")
    path = root / "models.yml"
    if not path.exists() and (root / "models.yaml").exists():
        path = path.with_suffix(".yaml")
    wanted = provider_entry(ctx)
    expr = f".providers[{json.dumps(PROVIDER['id'])}]"
    remote_expr = f".providers[{json.dumps(PROVIDER['id'] + '-remote')}]"
    try:
        remote_url = qwen_base_url(ctx, api=False)
        remote_wanted = {**wanted, "baseUrl": remote_url} if remote_url != wanted["baseUrl"] else None
        text, before = load_text(path)
        current = json.loads(yq_eval(expr, text))
        remote_current = json.loads(yq_eval(remote_expr, text))
    except Conflict as exc:
        return Result(part, "conflict", str(exc))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        return Result(part, "conflict",
                      f"{path}: cannot read YAML; requires Mike Farah yq; left unchanged ({exc})")
    if current is None and text.strip():
        try:
            providers = json.loads(yq_eval(".providers", text))
        except (OSError, ValueError, subprocess.SubprocessError):
            providers = "unreadable"
        if providers is not None and not isinstance(providers, dict):
            return Result(part, "conflict", f"{path}: providers is not a mapping; left unchanged")
    label = None if current == wanted and remote_current == remote_wanted else "MISSING" if current is None else "DRIFT"
    if label is None:
        return Result(part, "ok", str(path))
    if ctx.check:
        return Result(part, label, f"{path} ({'not set' if label == 'MISSING' else 'differs'})")
    try:
        change = f"{expr} = {json.dumps(wanted)}"
        change += f" | {remote_expr} = {json.dumps(remote_wanted)}" if remote_wanted else f" | del({remote_expr})"
        new = yq_eval(change, text, out="yaml")
    except (OSError, subprocess.SubprocessError) as exc:
        return Result(part, "conflict", f"{path}: cannot write YAML; left unchanged ({exc})")
    if ctx.dry:
        show_text_diff(path, text, new, yaml_strings(text) & yaml_strings(new))
        return Result(part, "would", f"update {path}")
    try:
        save_text(path, new, before, ctx.stamp)
    except Conflict as exc:
        return Result(part, "conflict", str(exc))
    detail = f"updated {path}" + (f" (backup: {path.name}.pre-bootstrap.{ctx.stamp})" if before is not None else "")
    return Result(part, "changed", detail)


PARTS = ("gate", "safety", "lint", "reply", "notify", "herdr", "av", "provider", "defaults")
PACK_PARTS = ("gate", "safety", "lint", "reply", "herdr", "av")  # the defaults stay out of pack profiles
