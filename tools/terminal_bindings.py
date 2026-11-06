#!/usr/bin/env python3
"""Generate the terminal Rosetta stone from native definitions; --check rejects drift."""
import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

from terminal_bindings_orca import INPUTS as ORCA_INPUTS
from terminal_bindings_orca import export as orca_records
from windows_terminal_bindings import refresh

ROOT = Path(__file__).resolve().parents[1]
TARGETS = ("iterm2-mac", "wezterm-mac", "warp-mac", "orca-mac", "wezterm-windows", "windows-terminal")
LABELS = ("iTerm2 (Mac)", "WezTerm (Mac)", "Warp (Mac)", "Orca (Mac)", "WezTerm (Windows)", "Windows Terminal")
STATUSES = {"configured", "default-unverified", "default-reference", "unbound", "unsupported", "unverified", "shell-configured", "disabled", "not-applicable"}
GAPS = ROOT / "tools/terminal-binding-gaps.json"
WINDOWS = ROOT / "tools/windows-terminal-reference.json"


def validate_records(records):
    ids, chords = set(), set()
    for row in records:
        behavior = row.get("id", "")
        if not re.fullmatch(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)+", behavior):
            raise ValueError(f"missing or invalid behavior id: {behavior!r}")
        if behavior in ids:
            raise ValueError(f"duplicate behavior id: {behavior}")
        ids.add(behavior)
        if row.get("status") not in STATUSES:
            raise ValueError(f"invalid status: {behavior}")
        if row["status"] in {"configured", "disabled", "shell-configured"}:
            chord = row.get("chord", "").strip()
            if not chord:
                raise ValueError(f"missing chord: {behavior}")
            native = row.get("bindings")
            normalized = []
            for binding in native or []:
                mods = sorted(binding["mods"].replace("OPT", "ALT").replace("SUPER", "CMD").split("|"))
                key = binding["key"].casefold()
                key = {"phys:leftbracket": "[", "phys:rightbracket": "]", "phys:slash": "/"}.get(key, key)
                normalized.append("|".join(mods) + "+" + key)
            if not normalized:
                parts = chord.casefold().split("+")
                normalized = ["+".join(sorted(parts[:-1]) + parts[-1:])]
            for canonical in normalized:
                if canonical in chords:
                    raise ValueError(f"binding collision: {chord}")
                chords.add(canonical)


def validate_targets(targets, gaps):
    if set(targets) != set(TARGETS):
        raise ValueError("missing or unexpected terminal targets")
    if set(gaps) != set(TARGETS):
        raise ValueError("missing or unexpected gap targets")
    all_ids = {r["id"] for rows in targets.values() for r in rows}
    for target in TARGETS:
        validate_records(targets[target])
        native_ids = {r["id"] for r in targets[target]}
        exceptions = gaps.get(target, {})
        missing = all_ids - native_ids - exceptions.keys()
        stale = exceptions.keys() - (all_ids - native_ids)
        if missing or stale:
            raise ValueError(f"{target}: missing coverage {sorted(missing)}; stale gaps {sorted(stale)}")
        for behavior, row in exceptions.items():
            if row.get("status") not in {"unsupported", "unverified", "not-applicable"} or not row.get("description"):
                raise ValueError(f"gap needs status and reason: {target}/{behavior}")
    return all_ids


def iterm_records():
    lib = ROOT / "iterm2/lib"
    sys.path.insert(0, str(lib))
    try:
        spec = importlib.util.spec_from_file_location("binding_profile", lib / "iterm_profile.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.binding_records()
    finally:
        sys.path.pop(0)


def warp_records():
    spec = importlib.util.spec_from_file_location("warp_config", ROOT / "warp/lib/warp_config.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.binding_records()


def wezterm_records(executable=None):
    executable = executable or os.environ.get("WEZTERM_TEST_BIN") or shutil.which("wezterm")
    wsl = sys.platform == "linux" and bool(os.environ.get("WSL_DISTRO_NAME"))
    if not executable and wsl:
        executable = shutil.which("wezterm.exe")
    mac = Path("/Applications/WezTerm.app/Contents/MacOS/wezterm")
    if not executable and mac.is_file():
        executable = str(mac)
    if not executable:
        raise ValueError("WezTerm is required for native inspection; install it or use --wezterm PATH")
    config = str(ROOT / "wezterm/export_bindings.lua")
    if wsl and str(executable).lower().endswith(".exe"):
        config = subprocess.check_output(["wslpath", "-w", config], text=True, encoding="utf-8").strip()
    run = subprocess.run([executable, "--config-file", config, "show-keys"],
                         capture_output=True, text=True, encoding="utf-8", timeout=45, check=True)
    payloads = [line.split("BINDINGS_JSON:", 1)[1] for line in (run.stdout + run.stderr).splitlines()
                if "BINDINGS_JSON:" in line]
    if len(payloads) != 1:
        raise ValueError("WezTerm did not export bindings: " + run.stderr[-2000:])
    return json.loads(payloads[0])


def build_matrix(executable=None):
    targets = {"iterm2-mac": iterm_records(), "warp-mac": warp_records(), **wezterm_records(executable)}
    targets["orca-mac"], orca_source = orca_records(ROOT)
    for records in targets.values():
        for record in records:
            record["requires"] = record.get("requires") or []
            if "bindings" in record:
                record["bindings"] = record["bindings"] or []
    reference = json.loads(WINDOWS.read_text(encoding="utf-8"))
    targets["windows-terminal"] = reference["records"]
    gaps = json.loads(GAPS.read_text(encoding="utf-8"))
    gaps.setdefault("orca-mac", {})
    all_ids = validate_targets(targets, gaps)
    indexed = {target: {r["id"]: r for r in rows} for target, rows in targets.items()}
    rows = []
    for behavior in sorted(all_ids):
        cells = {}
        for target in TARGETS:
            cells[target] = indexed[target].get(behavior) or {"id": behavior, "chord": "", **gaps[target][behavior]}
        rows.append({"id": behavior, "targets": cells})
    # Hash normalized text so CRLF checkouts do not create platform-dependent artifacts.
    definitions = ("iterm2/lib/iterm_profile.py", "warp/lib/warp_config.py", "wezterm/lib/shortcuts.lua",
                   "wezterm/lib/platform.lua", "wezterm/export_bindings.lua", *ORCA_INPUTS)
    fingerprints = {path: hashlib.sha256((ROOT / path).read_text(encoding="utf-8").encode("utf-8")).hexdigest()
                    for path in definitions}
    return {
        "definition_sha256": fingerprints,
        "schema_version": 1,
        "scope": "Every repo-defined shortcut plus defaults explicitly surfaced by the shortcut helpers; Windows Terminal is a versioned reference, not local effective settings. Modal key tables and mouse bindings are outside this table.",
        "verification": "Configuration inspection only; no live GUI behavior verified.",
        "sources": {
            "iterm2-mac": {"path": "iterm2/lib/iterm_profile.py", "version": "not inspected"},
            "warp-mac": {"path": "warp/lib/warp_config.py", "version": "not inspected"},
            "orca-mac": orca_source,
            "wezterm-mac": {"path": "wezterm/lib/shortcuts.lua", "platform": "aarch64-apple-darwin"},
            "wezterm-windows": {"path": "wezterm/lib/shortcuts.lua", "platform": "x86_64-pc-windows-msvc"},
            "windows-terminal": {k: v for k, v in reference.items() if k != "records"},
        },
        "behaviors": rows,
    }


def render_markdown(data):
    lines = ["# Terminal keybindings", "", "Generated by `python tools/terminal_bindings.py`; do not edit this file.", "",
             data["scope"], "", data["verification"], "",
             "`configured` = authored native or plugin binding; `default-unverified` = inherited key declared by the helper, not inspected; "
             "`default-reference` = extracted from the pinned upstream defaults; `unbound` = action exists without a default key; "
             "`shell-configured` = provided by the WSL shell hook; `disabled` = native default explicitly disabled; "
             "`not-applicable` = platform-only override; `unsupported` = known gap; `unverified` = no verified mapping. None of these statuses proves GUI functionality.", "",
             "## Rosetta stone", "", "| Behavior | " + " | ".join(LABELS) + " |", "|---" * (len(LABELS) + 1) + "|"]
    details = []
    for row in data["behaviors"]:
        cells = []
        for target in TARGETS:
            cell = row["targets"][target]
            chord = cell.get("chord", "").replace("|", "&#124;")
            cells.append((f"{chord}<br>" if chord else "") + cell["status"])
            desc = cell.get("description", "")
            requires = cell.get("requires", [])
            if requires:
                desc += " Requires: " + "; ".join(requires) + "."
            details.append(f"| `{row['id']}` | {LABELS[TARGETS.index(target)]} | {desc.replace('|', '&#124;')} |")
        lines.append(f"| `{row['id']}` | " + " | ".join(cells) + " |")
    overrides = data["sources"]["orca-mac"]["native_overrides"]
    lines += ["", "## Orca native preset", "",
              "Authored Darwin overrides only, not live effective shortcuts.",
              "An empty list disables the native action's binding; digit-index chords represent 1-9.",
              "UI zoom overrides below are separate from the plugin's terminal font controls.", "",
              "| Native action | Authored keys |", "|---|---|",
              *[f"| `{command}` | {' / '.join(keys) if keys else 'disabled'} |"
                for command, keys in sorted(overrides.items())]]
    lines += ["", "## Behavior differences and prerequisites", "", "| Behavior | Target | Details |", "|---|---|---|", *details,
              "", "## Sources and checks", "",
              "- iTerm2: [native definitions](../iterm2/lib/iterm_profile.py). Inherited helper entries remain unverified.",
              "- Warp: [native definitions](../warp/lib/warp_config.py), written into `~/.warp/keybindings.yaml` by `warp/install.sh`. Warp defaults were read from Warp's open-source client, not from the installed app.",
              "- Orca: authored `orca/settings.json`, `orca/keybindings.json` and `orca/plugin/orca-plugin.json`; only configured mappings, never live runtime verification. Inherited shortcuts remain `default-unverified`. Native overrides, settings and unbound commands are retained in the JSON source record.",
              "- Orca uses the custom native controls and the enabled dotfiles plugin. Clone/fan-out/jump/export wrapper runtime acceptance is ongoing. Panes share one tab worktree; new agent leases use separate workspaces. Native Cmd+W is not replaced by the limited graceful-close command. Idle cleanup remains unsupported.",
              "- WezTerm: [native definitions](../wezterm/lib/shortcuts.lua), evaluated for both platforms with custom callbacks replaced by no-ops during inspection. The native suites test callback behavior separately.",
              f"- Windows Terminal {data['sources']['windows-terminal']['version']}: [upstream defaults]({data['sources']['windows-terminal']['source']}). The JSON reference retains the source digest. User overrides are not inspected.",
              "- Gap reasons: [coverage exceptions](../tools/terminal-binding-gaps.json) and `tools/terminal_bindings_orca.py`. New behaviors require a record or explicit gap in every target.",
              "- Machine-readable records: [terminal-bindings.json](terminal-bindings.json). Stable behavior IDs can select records for tests and lookups; expected behavior still needs independent assertions.",
              "", "Regenerate: `python tools/terminal_bindings.py`. Check without writing: `python tools/terminal_bindings.py --check`.",
              "Pass `--wezterm PATH` or set `WEZTERM_TEST_BIN` if WezTerm is not on PATH (the standard Mac app bundle is also detected). Missing native inspection fails rather than silently using stale records. Source fingerprints also detect action-only definition changes; behavioral tests establish their meaning.",
              "Refresh the Windows Terminal reference intentionally: `python tools/terminal_bindings.py --refresh-windows-terminal v1.24.12741.0` (replace the tag when upgrading), then review the diff.",
              "Run contract checks: `python -X utf8 -B -I tests/terminal_bindings_test.py`. Existing behavioral suites remain under `iterm2/tests/` and `wezterm/tests/`.", ""]
    return "\n".join(lines)


def artifacts_current(outputs):
    return all(path.is_file() and path.read_text(encoding="utf-8") == content for path, content in outputs.items())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--wezterm")
    parser.add_argument("--refresh-windows-terminal", metavar="VERSION")
    args = parser.parse_args()
    if args.check and args.refresh_windows_terminal:
        parser.error("--check cannot refresh a reference")
    try:
        if args.refresh_windows_terminal:
            reference = refresh(args.refresh_windows_terminal)
            WINDOWS.write_text(json.dumps(reference, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
        data = build_matrix(args.wezterm)
        outputs = {
            ROOT / "docs/terminal-bindings.json": json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            ROOT / "docs/terminal-bindings.md": render_markdown(data),
        }
        if args.check:
            if not artifacts_current(outputs):
                print("Stale terminal binding reference; run python tools/terminal_bindings.py", file=sys.stderr)
                return 1
            print(f"Terminal binding reference is current ({len(TARGETS)} targets).")
        else:
            for path, content in outputs.items():
                path.write_text(content, encoding="utf-8", newline="\n")
            print(f"Generated {len(data['behaviors'])} behaviors across {len(TARGETS)} targets.")
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Terminal binding check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
