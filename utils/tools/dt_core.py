"""Pure core of dt: manifest validation, ledger parsing and the plan.

No os, subprocess or pathlib here on purpose: everything the plan needs arrives as plain data, so the
rules stay testable without a machine and the adapters in dt.py cannot leak into them.
"""
from __future__ import annotations

import json
import math
import re
from typing import Any

SCHEMA = 1
TIMEOUT_LIMIT = 600  # the largest apply_timeout declared in the repo (av); above it a timeout cannot fire usefully
ACTIVATE_KINDS = ("none", "reload", "rerun", "restart", "newshell")
RISKS = ("safe", "ask")
OUTPUT_LIMIT = 2048  # bytes of non-problem check output kept in the plan
# Keep Homebrew bundle diagnostics and nested WSL planner problems visible.
PROBLEM_LINE = re.compile(r"(FAIL|WARN|ERROR|DRIFT|MISSING|BROKEN|WRONG|conflict|SHADOW|REPLACED|BUILD|LONG|→|"
                          r"unknown|changed|drift|pending-activation)(\s|$)")
PROBLEM_CAP = 200  # problem lines kept per component
MORE_LINE = re.compile(r"\.\.\. (\d+) more")


class ManifestError(ValueError):
    """The manifest is malformed; the message names the offending entry."""


def _argv(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and all(isinstance(a, str) for a in value)


def _shared_script(shared_scripts: tuple[str, ...]) -> str:
    """The dispatcher path the adapter supplied; the pure core names no folder itself."""
    if not shared_scripts:
        raise ManifestError("a check.sh dispatch string needs a shared script")
    return shared_scripts[0]


def _check_timeout(raw: dict[str, Any], field: str, name: str) -> None:
    timeout = raw.get(field)
    if timeout is None:
        return
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) \
            or not math.isfinite(timeout) or timeout <= 0:
        raise ManifestError(f"{name}: {field} must be a positive number of seconds")
    if timeout > TIMEOUT_LIMIT:
        raise ManifestError(f"{name}: {field} must be at most {TIMEOUT_LIMIT} seconds")


def _validate_entry(raw: Any, where: str, shared_scripts: tuple[str, ...]) -> dict[str, Any]:
    if not isinstance(raw, dict):
        raise ManifestError(f"{where}: entry must be an object")
    cid = raw.get("id")
    if not isinstance(cid, str) or not cid:
        raise ManifestError(f"{where}: missing id")
    name = f"component '{cid}'"
    owns = raw.get("owns", [])
    if not isinstance(owns, list) or not all(isinstance(g, str) for g in owns):
        raise ManifestError(f"{name}: owns must be a list of globs")
    platforms = raw.get("platforms", ["mac"])
    if not isinstance(platforms, list) or not all(isinstance(p, str) for p in platforms):
        raise ManifestError(f"{name}: platforms must be a list of strings")
    # A string installed or check runs the shared dispatcher the adapter supplied: "check": "base-links" is
    # ["utils/lib/check.sh", "base-links"] spelled by the adapter, so a folder's fragment spells no path for it.
    probes = {}
    for key in ("installed", "check", "apply", "emit"):
        value = raw.get(key)
        if isinstance(value, str) and key in ("installed", "check"):
            if not value.split():
                raise ManifestError(f"{name}: {key} names no check.sh action")
            value = [_shared_script(shared_scripts), *value.split()]
        if value is not None and not _argv(value):
            what = "an argv list or a check.sh dispatch string" if key in ("installed", "check") else "an argv list, not a string"
            raise ManifestError(f"{name}: {key} must be {what}")
        probes[key] = value
    installed, check, apply, emit = probes["installed"], probes["check"], probes["apply"], probes["emit"]
    if not owns and check is None:
        raise ManifestError(f"{name}: a check-only component (owns empty) needs a check")
    activate = raw.get("activate") or {"kind": "none", "safe": True}
    if not isinstance(activate, dict) or activate.get("kind") not in ACTIVATE_KINDS:
        raise ManifestError(f"{name}: activate.kind must be one of {', '.join(ACTIVATE_KINDS)}")
    if not isinstance(activate.get("safe", True), bool):
        raise ManifestError(f"{name}: activate.safe must be true or false")
    if activate.get("command") is not None and not _argv(activate["command"]):
        raise ManifestError(f"{name}: activate.command must be an argv list, not a string")
    for field in ("apply_timeout", "check_timeout"):
        _check_timeout(raw, field, name)
    risk = raw.get("risk", "safe")
    if risk not in RISKS:
        raise ManifestError(f"{name}: risk must be one of {', '.join(RISKS)}")
    return {"id": cid, "title": raw.get("title", cid), "platforms": platforms, "installed": installed,
            "owns": owns, "check": check, "apply": apply, "emit": emit,
            "activate": {"safe": True, **activate}, "risk": risk, "apply_timeout": raw.get("apply_timeout"),
            "check_timeout": raw.get("check_timeout")}


def validate_manifest(data: Any, shared_scripts: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    if not isinstance(data, dict) or not isinstance(data.get("components"), list):
        raise ManifestError("manifest must be an object with a components list")
    seen: set[str] = set()
    entries = []
    for i, raw in enumerate(data["components"]):
        entry = _validate_entry(raw, f"components[{i}]", shared_scripts)
        if entry["id"] in seen:
            raise ManifestError(f"duplicate id '{entry['id']}'")
        seen.add(entry["id"])
        entries.append(entry)
    return entries


def validate_unowned(data: Any) -> list[str]:
    """Globs for tracked files no component owns on purpose (docs, tests); absent means none."""
    unowned = data.get("unowned", []) if isinstance(data, dict) else []
    if not isinstance(unowned, list) or not all(isinstance(g, str) for g in unowned):
        raise ManifestError("unowned must be a list of globs")
    return unowned


def lint(manifest: list[dict[str, Any]], unowned: list[str], files: list[str],
         sourced: dict[str, list[str]] | None = None, shared_scripts: tuple[str, ...] = ()) -> list[str]:
    """Problems that would let dt go silently stale: unowned files, dead globs, scripts outside owns.

    sourced maps a repo script to the repo files it sources (the adapter scans the text); a file an
    argv script sources must be owned by some component or listed unowned on purpose.
    """
    problems = []
    tracked = set(files)
    covered: set[str] = set()
    for glob in [g for e in manifest for g in e["owns"]] + unowned:
        hits = owned_files(files, [glob])
        covered.update(hits)
        if not hits:
            problems.append(f"glob matches no file: {glob}")
    problems += [f"owned by no component and not in unowned: {p}" for p in sorted(tracked - covered)]
    for entry in manifest:
        if not entry["owns"]:
            continue
        for key in ("check", "apply", "emit"):
            for arg in entry.get(key) or []:
                script = arg.removeprefix("./")
                if script in tracked and script not in shared_scripts and not owned_files([script], entry["owns"]):
                    problems.append(f"component '{entry['id']}' {key} runs {script}, outside its owns")
    accounted = [g for e in manifest for g in e["owns"]] + unowned
    sourced = sourced or {}
    for entry in manifest:
        for key in ("check", "apply", "emit"):
            for script in sorted({a.removeprefix("./") for a in entry.get(key) or []} & set(sourced)):
                problems += [f"component '{entry['id']}' {key} runs {script}, which sources {dep}: "
                             "owned by no component and not in unowned"
                             for dep in sourced[script] if dep in tracked and not owned_files([dep], accounted)]
    return problems


def parse_ledger(raw: bytes | None) -> dict[str, Any]:
    """Turn the ledger file bytes (None when absent) into a view; never raises, never guesses."""
    view: dict[str, Any] = {"status": "ok", "detail": "", "repo": None, "components": {}}
    if raw is None:
        return {**view, "status": "missing", "detail": "no ledger on this machine"}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        return {**view, "status": "corrupt", "detail": f"ledger corrupt: {exc}"}
    if not isinstance(data, dict) or not isinstance(data.get("schema"), int):
        return {**view, "status": "corrupt", "detail": "ledger corrupt: no schema number"}
    if data["schema"] != SCHEMA:
        return {**view, "status": "schema",
                "detail": f"ledger schema {data['schema']} is not supported (expected {SCHEMA})"}
    if not isinstance(data.get("repo"), str) or not isinstance(data.get("components"), dict):
        return {**view, "status": "corrupt", "detail": "ledger corrupt: repo or components missing"}
    return {**view, "repo": data["repo"], "components": data["components"]}


def _glob_regex(pattern: str) -> re.Pattern[str]:
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def owned_files(paths: list[str], owns: list[str]) -> list[str]:
    regexes = [_glob_regex(g) for g in owns]
    return sorted(p for p in paths if any(r.match(p) for r in regexes))


def link_check(entry: dict[str, Any], result: dict[str, Any], repairs: list[dict[str, Any]]) -> dict[str, Any]:
    """Keep each owner's rows and route every row to one available shared repair.

    A standalone post-apply check sees only its own entry. A repair must then verify the
    whole batch, while a passive consumer still verifies only the links it owns.
    """
    if result["ok"]:
        return result
    fields = result["output"].split("\0")
    if result["timed_out"] or fields[0] or len(fields) < 4 or len(fields) % 3 != 1 or any(fields[3::3]):
        # Loader errors and incomplete records must never turn into a clean check.
        return {**result, "output": result["output"].replace("\0", " ")}
    problems = []
    for src, line in zip(fields[1::3], fields[2::3], strict=True):
        if entry["apply"] and repairs:
            owner = next((e for e in repairs if owned_files([src], e["owns"])), repairs[0])
            if owner["id"] != entry["id"]:
                continue
        elif not entry["apply"] and entry["owns"] and not owned_files([src], entry["owns"]):
            continue
        problems.append(line)
    return {**result, "ok": not problems, "output": "".join(problems)}


def _digest_output(text: str) -> str:
    """Every problem line (capped, with a count of the rest), then the 2 KB tail of the other output.

    A plain tail loses the leading lines a check prints first, and those are the ones that name the drift.
    """
    lines = text.splitlines()
    problems = [ln for ln in lines if PROBLEM_LINE.match(ln)]
    others = "\n".join(ln for ln in lines if not PROBLEM_LINE.match(ln))
    kept = problems[:PROBLEM_CAP]
    if len(problems) > PROBLEM_CAP:
        kept.append(f"... {len(problems) - PROBLEM_CAP} more")
    tail = others.encode()[-OUTPUT_LIMIT:].decode(errors="ignore")
    return "\n".join([*kept, tail]) if kept else tail


def problem_lines(check_output: str, limit: int) -> tuple[list[str], int]:
    """The first `limit` problem lines of a plan's check output and how many more exist."""
    found = [ln for ln in check_output.splitlines() if PROBLEM_LINE.match(ln)]
    markers = [m for ln in check_output.splitlines() if (m := MORE_LINE.fullmatch(ln))]
    hidden = int(markers[0].group(1)) if markers else 0
    return found[:limit], max(len(found) - limit, 0) + hidden


def _classify(entry: dict[str, Any], ledger: dict[str, Any], repo: str, obs: dict[str, Any]) -> tuple[str, str]:
    check = obs.get("check")
    if obs.get("skip"):
        return "skip", obs["skip"]
    if obs.get("error") or (entry["owns"] and obs.get("hash") is None):
        return "unknown", obs.get("error") or "owned files could not be hashed"
    if not entry["owns"]:
        if check is None:
            return "ok", "check not run"
        if check["timed_out"]:
            return "drift", "check timed out"
        return ("ok", "check passed") if check["ok"] else ("drift", "check failed")
    if ledger["status"] != "ok":
        return "unknown", ledger["detail"]
    if ledger["repo"] != repo:
        return "unknown", f"repo mismatch: ledger is for {ledger['repo']}, running from {repo}"
    stamp = ledger["components"].get(entry["id"])
    applied = stamp.get("applied") if isinstance(stamp, dict) else None
    if not isinstance(applied, dict) or not isinstance(applied.get("hash"), str):
        return "unknown", "never applied on this machine"
    if applied["hash"] != obs["hash"]:
        return "changed", "owned files changed since last apply"
    if check is not None and check["timed_out"]:
        return "drift", "check timed out"
    if check is not None and not check["ok"]:
        return "drift", "check failed"
    kind = entry["activate"]["kind"]
    activated = stamp.get("activated")
    if kind != "none" and not (isinstance(activated, dict) and activated.get("hash") == obs["hash"]):
        return "pending-activation", f"applied, {kind} not yet done"
    return "ok", "owned files match the last apply" + ("" if check is not None else " (checks not run)")


def plan(manifest: list[dict[str, Any]], ledger: dict[str, Any], observations: dict[str, dict[str, Any]],
         repo: str) -> dict[str, Any]:
    components = []
    for entry in manifest:
        obs = observations.get(entry["id"], {})
        state, reason = _classify(entry, ledger, repo, obs)
        stamp = ledger["components"].get(entry["id"]) if ledger["status"] == "ok" else None
        applied = stamp.get("applied") if isinstance(stamp, dict) else None
        components.append({
            "id": entry["id"], "title": entry["title"], "state": state, "reason": reason,
            "apply": entry["apply"], "emit": entry.get("emit"), "activate": entry["activate"], "risk": entry["risk"],
            "stored_hash": applied.get("hash") if isinstance(applied, dict) else None,
            "current_hash": obs.get("hash"),
            "check_output": _digest_output((obs.get("check") or {}).get("output", "")),
            "hint": entry["activate"].get("hint"),
        })
    problem = None if ledger["status"] in ("ok", "missing") else ledger["detail"]
    return {"schema": SCHEMA, "repo": repo, "ledger": {"status": ledger["status"], "problem": problem},
            "components": components}


def exit_code(result: dict[str, Any]) -> int:
    return 0 if all(c["state"] in ("ok", "skip") for c in result["components"]) else 1


def hook_line(result: dict[str, Any]) -> str:
    """One line for the git hook. Unknown counts too, so a fresh machine never reads silence as clean."""
    states: dict[str, list[str]] = {"changed": [], "unknown": []}
    for c in result["components"]:
        if c["state"] in states:
            states[c["state"]].append(c["id"])
    parts = []
    if states["changed"]:
        parts.append(f"{', '.join(states['changed'])} changed since last apply")
    if states["unknown"]:
        n = len(states["unknown"])
        parts.append(f"not applied yet ({n} component{'s' if n != 1 else ''})")
    return f"dt: {'; '.join(parts)}; run dt" if parts else ""


def activation_mode(activate: dict[str, Any], requested: bool) -> str:
    """What `up` does about an activation: none, run (a safe one, or one asked for), record (newshell) or defer.

    A newshell has nothing to run, so only an explicit request may record it; recording it unasked
    would claim a shell the user never opened.
    """
    if activate["kind"] == "none":
        return "none"
    if activate["kind"] == "newshell":
        return "record" if requested else "defer"
    return "run" if activate["safe"] or requested else "defer"


def with_applied(components: dict[str, Any], cid: str, digest: str, commit: str, at: str) -> dict[str, Any]:
    """New components map with cid stamped applied; a fresh apply drops the old activation record."""
    return {**components, cid: {"applied": {"hash": digest, "commit": commit, "at": at}}}


def with_activated(components: dict[str, Any], cid: str, digest: str, at: str) -> dict[str, Any]:
    return {**components, cid: {**components[cid], "activated": {"hash": digest, "at": at}}}


def ledger_document(repo: str, components: dict[str, Any]) -> dict[str, Any]:
    return {"schema": SCHEMA, "repo": repo, "components": components}


def bad_stamp(at: str) -> str:
    """Compact form of an ISO timestamp (2026-11-03T10:20:30Z -> 20261103T102030) for file names."""
    return re.sub(r"[-:]|Z$", "", at)
