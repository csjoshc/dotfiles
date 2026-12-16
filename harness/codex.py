"""Codex: the keys this repo owns in hooks.json (merge gate, safety guard, reply gate, edit check, notify hooks) and config.toml."""
from __future__ import annotations

import copy
import json
import re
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
    load_text,
    merge_json,
    merge_lint,
    merge_reply,
    merge_safety,
    python_command,
    qwen_base_url,
    replace_group,
    runs_gate,
    runs_guard,
    save_text,
    show_text_diff,
    strings,
    worst,
)

SPEC = MANAGED["codex"]
NOTIFY_CALLBACK = {"wsl": REPO / "herdr/codex_notify.py", "mac": REPO / "wezterm/codex_hook.py"}  # link-ok: the WSL notify callback lives in herdr beside program_clone_lease, which it imports
# The wsl callback lived in wsl/ before the folder-cycle exit; installs that still name it
# there hold a dead hook once the file moves, so merge_notify treats it as ours to replace.
# Derived from the live path so the old location is spelled once, and only here.
LEGACY_NOTIFY_CALLBACK = {"wsl": Path(str(NOTIFY_CALLBACK["wsl"]).replace("/herdr/", "/wsl/"))}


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


def _callback_on_other_interpreter(entry: dict[str, Any], scripts: set[str], legacy: set[str]) -> bool:
    """An earlier apply wrote this callback on whatever `python3` meant then; the current form
    pins the tooling interpreter, and the old entry would run the same hook a second time.
    A legacy script path is ours on any interpreter: only an earlier apply of ours wrote a
    command naming that repo file, pinned tooling interpreter included."""
    words = str(entry.get("command", "")).split()
    return (
        len(words) == 2
        and words[1] in scripts
        and (words[1] in legacy or words[0].split("/")[-1] in ("python", "python3"))
    )


def merge_notify(data: dict[str, Any], profile: str) -> str | None:
    events: dict[str, int] = SPEC["notify_hooks"][profile]
    hook = python_command(str(NOTIFY_CALLBACK[profile]))
    script = str(NOTIFY_CALLBACK[profile])
    legacy = {str(LEGACY_NOTIFY_CALLBACK[profile])} if profile in LEGACY_NOTIFY_CALLBACK else set()
    scripts = {script} | legacy
    labels = []
    for event, timeout in events.items():
        groups = hook_groups(data, event)
        stale = [group for group in groups
                 if group.get("hooks") and all(h.get("command") != hook and _callback_on_other_interpreter(h, scripts, legacy)
                                               for h in group["hooks"])]
        for group in stale:
            groups.remove(group)
        if any(h.get("command") == hook for group in groups for h in group.get("hooks", [])):
            if stale:
                labels.append("DRIFT")
            continue
        groups.append({"hooks": [{"type": "command", "command": hook, "timeout": timeout}]})
        labels.append("DRIFT" if stale else "MISSING")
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


_ABSENT = object()
_HEADER = re.compile(r"^\s*\[+\s*(.*?)\s*\]+[ \t]*(?:#.*)?$")
_BARE = re.compile(r"[A-Za-z0-9_-]+")


def provider_tables(ctx: Context) -> dict[str, dict[str, Any] | None]:
    """Owned config.toml tables: the provider, plus the legacy in-file profile that must be absent."""
    src = MANAGED["opencode"]["provider"]
    local = src["settings"]["baseURL"]
    remote = qwen_base_url(ctx)
    table = {"name": SPEC["provider"]["table"]["name"], "base_url": local}
    table.update({k: v for k, v in SPEC["provider"]["table"].items() if k != "name"})
    remote_table = {**table, "name": "Qwen Tailscale endpoint", "base_url": remote} if remote != local else None
    return {f"model_providers.{src['id']}": table, f"model_providers.{src['id']}-remote": remote_table,
            f"profiles.{SPEC['provider']['profile']}": None}


def profile_table() -> dict[str, Any]:
    """The layered <profile>.config.toml that `codex --profile <name>` reads."""
    src = MANAGED["opencode"]["provider"]
    return {"model": next(iter(src["models"])), "model_provider": src["id"]}


def header_path(line: str) -> list[str] | None:
    """The key path of a `[a.b]`/`[[a.b]]` header line, or None; quoted segments cover keys like "x@y"."""
    match = _HEADER.match(line)
    if not match:
        return None
    path = []
    seg = ""
    quote = None
    quoted = False
    for ch in match.group(1):
        if quote is not None:
            if ch == quote:
                quote = None
            else:
                seg += ch
        elif ch in "\"'":
            if seg.strip():
                return None
            quote, quoted = ch, True
        elif ch == ".":
            path.append((seg if quoted else seg.strip(), quoted))
            seg, quoted = "", False
        else:
            seg += ch
    if quote is not None:
        return None
    path.append((seg if quoted else seg.strip(), quoted))
    names = []
    for seg, was_quoted in path:
        if not was_quoted and _BARE.fullmatch(seg) is None:
            return None
        names.append(seg)
    return names


def owned(path: list[str], names: set[str]) -> bool:
    """An owned table owns its subtables too, so a foreign one under it counts as drift."""
    return any(path == name.split(".") or path[: len(name.split("."))] == name.split(".") for name in names)


def drop_tables(text: str, names: set[str]) -> str:
    out = []
    lines = text.splitlines(keepends=True)
    i = 0
    while i < len(lines):
        path = header_path(lines[i])
        if path is None or not owned(path, names):
            out.append(lines[i])
            i += 1
            continue
        i += 1
        while i < len(lines):
            path = header_path(lines[i])
            if path is not None and not owned(path, names):
                break
            i += 1
    return "".join(out)


def get_path(data: dict[str, Any], name: str) -> Any:
    node = data
    for segment in name.split("."):
        if not isinstance(node, dict) or segment not in node:
            return _ABSENT
        node = node[segment]
    return node


def set_path(data: dict[str, Any], name: str, table: dict[str, Any]) -> None:
    node = data
    segments = name.split(".")
    for segment in segments[:-1]:
        node = node.setdefault(segment, {})
        if not isinstance(node, dict):
            raise Conflict(f"{name}: a scalar sits where a table belongs; left unchanged")
    node[segments[-1]] = table


def del_path(data: dict[str, Any], name: str) -> None:
    node, stack = data, []
    for segment in name.split("."):
        if not isinstance(node, dict) or segment not in node:
            return
        stack.append(node)
        node = node[segment]
    for segment in reversed(name.split(".")):
        parent = stack.pop()
        del parent[segment]
        if parent:
            break


def toml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, int):
        return str(value)
    raise Conflict(f"unsupported TOML value {value!r}; left unchanged")


def remote_profile_state(
    config: Path, tables: dict[str, dict[str, Any] | None],
) -> tuple[Path, str, bytes | None, bool, str, str | None]:
    path = config.with_name("remote-qwen.config.toml")
    text, before = load_text(path)
    remote_id = MANAGED["opencode"]["provider"]["id"] + "-remote"
    enabled = tables[f"model_providers.{remote_id}"] is not None
    wanted = "".join(f"{key} = {toml_value(value)}\n" for key, value in
                     {**profile_table(), "model_provider": remote_id}.items())
    if before is not None and text != wanted:
        raise Conflict(f"{path}: not a managed remote profile; left unchanged")
    label = (None if text == wanted else "MISSING") if enabled else ("DRIFT" if before is not None else None)
    return path, text, before, enabled, wanted, label


def update_remote_profile(ctx: Context, path: Path, text: str, before: bytes | None,
                          enabled: bool, wanted: str, label: str | None) -> None:
    if label is None:
        return
    if ctx.dry:
        show_text_diff(path, text, wanted if enabled else "", set())
    if not ctx.check and not ctx.dry:
        if enabled:
            save_text(path, wanted, before, ctx.stamp)
        else:
            path.unlink(missing_ok=True)


def merge_provider(ctx: Context) -> Result:
    """model_providers.<id> in config.toml and the <profile>.config.toml codex --profile layers on top."""
    part = "codex.provider"
    config = ctx.root("codex") / "config.toml"
    if not config.parent.is_dir():
        return Result(part, "skip", f"{config.parent} does not exist")
    profile = config.with_name(f"{SPEC['provider']['profile']}.config.toml")

    def label(name: str, table: dict[str, Any] | None) -> str | None:
        current = get_path(data, name)
        if current is _ABSENT:
            return "MISSING" if table is not None else None
        return None if table is not None and current == table else "DRIFT"

    try:
        text, before = load_text(config)
        data = tomllib.loads(text)
        tables = provider_tables(ctx)
        labels = {config: worst([label(name, table) for name, table in tables.items()])}
        # Whole-file owned; an in-file [profiles.<name>] table would make `codex -p` error out.
        wanted = "".join(f"{key} = {toml_value(value)}\n" for key, value in profile_table().items())
        ptext, pbefore = load_text(profile)
        labels[profile] = None if ptext == wanted else "DRIFT" if pbefore is not None else "MISSING"
        remote_profile, rtext, rbefore, remote_enabled, rwanted, labels_remote = remote_profile_state(config, tables)
        labels[remote_profile] = labels_remote
        drift = worst(list(labels.values()))
        if drift is None:
            return Result(part, "ok", f"{config}, {profile}")
        touched = [path for path, mark in labels.items() if mark]
        if labels[config]:
            body = drop_tables(text, set(tables)).rstrip("\n")
            blocks = "".join(f"[{name}]\n" + "\n".join(
                f"{key} = {toml_value(value)}" for key, value in table.items()) + "\n"
                             for name, table in tables.items() if table is not None)
            new = f"{body}\n\n{blocks}" if body else blocks
            expected = copy.deepcopy(data)
            for name, table in tables.items():
                del_path(expected, name) if table is None else set_path(expected, name, table)
            # A form the scan cannot rewrite (inline table, dotted keys, a fake header inside
            # a string) fails here instead of writing a file codex cannot read.
            if tomllib.loads(new) != expected:
                raise Conflict(f"{config}: merged TOML did not match the expected keys; left unchanged")
            if ctx.dry:
                show_text_diff(config, text, new, strings(data) & strings(expected))
            if not ctx.check and not ctx.dry:
                save_text(config, new, before, ctx.stamp)
        if labels[profile]:
            if ctx.dry:
                show_text_diff(profile, ptext, wanted, set())
            if not ctx.check and not ctx.dry:
                save_text(profile, wanted, pbefore, ctx.stamp)
        update_remote_profile(ctx, remote_profile, rtext, rbefore, remote_enabled, rwanted, labels_remote)
        paths = ", ".join(str(path) for path in touched)
        if ctx.check:
            return Result(part, drift, f"{paths} ({'not set' if drift == 'MISSING' else 'differs'})")
        if ctx.dry:
            return Result(part, "would", f"update {paths}")
        return Result(part, "changed", f"updated {paths} (backup: *.pre-bootstrap.{ctx.stamp})")
    except tomllib.TOMLDecodeError as exc:
        return Result(part, "conflict", f"{config}: invalid TOML ({exc}); left unchanged")
    except Conflict as exc:
        return Result(part, "conflict", str(exc))


def run(ctx: Context, parts: set[str]) -> list[Result]:
    try:
        return apply(ctx, parts)
    except Conflict as exc:
        # An unreadable config.toml must not stop the harnesses that run after this one.
        return [Result(f"codex.{p}", "conflict", str(exc)) for p in sorted(parts)]


def apply(ctx: Context, parts: set[str]) -> list[Result]:
    path = ctx.root("codex") / "hooks.json"
    results = []
    json_parts = [p for p in HOOK_PARTS
                  if p in parts and (p != "notify" or ctx.profile in SPEC["notify_hooks"])]
    if json_parts and ctx.root("codex").is_dir() and inline_hooks(ctx):
        results += [Result(f"codex.{p}", "skip", "existing inline hooks in config.toml preserved") for p in json_parts]
        json_parts = []
    guard = None
    if "safety" in json_parts:
        guard, skipped = find_guard(ctx, "codex.safety")
        results += skipped
    owned = [("codex.gate", merge_gate), ("codex.lint", lambda d: merge_lint(d, SPEC["lint"])),
             ("codex.reply", lambda d: merge_reply(d, SPEC["reply"])),
             ("codex.notify", lambda d: merge_notify(d, ctx.profile))]
    if guard:
        owned.append(("codex.safety", lambda d: merge_safety(d, guard, SPEC["safety"])))
    chosen = [(name, mutate) for name, mutate in owned if name.split(".")[1] in json_parts]
    if chosen:
        results += merge_json(ctx, path, chosen)
    if "notify" in parts and ctx.profile == "mac":
        results.append(config_notify(ctx))
    # Bootstrap installs the client profile independently of model weights (BOM.md, Qwen inference endpoint).
    if "provider" in parts and (ctx.home / ".local/bin/qwen-38").is_symlink():
        results.append(merge_provider(ctx))
    return results


PARTS = ("gate", "lint", "reply", "safety", "notify", "provider")
# The parts that write hooks.json: a changed one needs one /hooks approval in a Codex session,
# which probe_setup prints from this declaration rather than naming the parts itself.
HOOK_PARTS = ("gate", "lint", "reply", "safety", "notify")
