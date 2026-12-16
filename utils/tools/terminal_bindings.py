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
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "lib"))  # link-ok: lib/ owns the host runtime classifier
from host_platform import current_host  # noqa: E402

TARGETS = ("iterm2-mac", "wezterm-mac", "wezterm-windows")
LABELS = ("iTerm2 (Mac)", "WezTerm (Mac)", "WezTerm (Windows)")
STATUSES = {"configured", "default-unverified", "unsupported", "unverified", "shell-configured", "disabled", "not-applicable"}
GAPS = ROOT / "utils/tools/terminal-binding-gaps.json"
REFERENCE = ROOT / "utils/tools/generated/terminal-bindings.json"
# The build's own record: the definitions' fingerprints name paths in the folders that own them, so they
# live beside this tool instead of in the published records.
DEFINITIONS = ROOT / "utils/tools/terminal-binding-definitions.json"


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
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module.binding_records()
    finally:
        sys.path.pop(0)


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
    # A one-shot run starts no config watcher: that blocks for seconds when fseventsd is busy.
    argv = [executable, "--config-file", config, "--config", "automatically_reload_config=false", "show-keys"]
    run = subprocess.run(argv, capture_output=True, text=True, encoding="utf-8", timeout=45, check=True)
    payloads = [line.split("BINDINGS_JSON:", 1)[1] for line in (run.stdout + run.stderr).splitlines()
                if "BINDINGS_JSON:" in line]
    if len(payloads) != 1:
        raise ValueError("WezTerm did not export bindings: " + run.stderr[-2000:])
    return json.loads(payloads[0])


def build_matrix(executable=None):
    targets = {"iterm2-mac": iterm_records(), **wezterm_records(executable)}
    for records in targets.values():
        for record in records:
            record["requires"] = record.get("requires") or []
            if "bindings" in record:
                record["bindings"] = record["bindings"] or []
    gaps = json.loads(GAPS.read_text(encoding="utf-8"))
    all_ids = validate_targets(targets, gaps)
    indexed = {target: {r["id"]: r for r in rows} for target, rows in targets.items()}
    rows = []
    for behavior in sorted(all_ids):
        cells = {}
        for target in TARGETS:
            cells[target] = indexed[target].get(behavior) or {"id": behavior, "chord": "", **gaps[target][behavior]}
        rows.append({"id": behavior, "targets": cells})
    return {
        "schema_version": 1,
        "scope": "Every repo-defined shortcut plus defaults explicitly surfaced by the shortcut helpers; WezTerm describes the Herdr default, not the tmux/native backups. Modal key tables and mouse bindings are outside this table.",
        "verification": "Configuration inspection only; no live GUI behavior verified.",
        "sources": {
            "iterm2-mac": {"source": "iTerm2 dynamic profile", "version": "not inspected"},
            "wezterm-mac": {"source": "WezTerm binding export", "platform": "aarch64-apple-darwin"},
            "wezterm-windows": {"source": "WezTerm binding export", "platform": "x86_64-pc-windows-msvc"},
        },
        "behaviors": rows,
    }


def definition_fingerprints() -> dict[str, str]:
    # Normalize CRLF so independent checkouts agree on the source fingerprints.
    definitions = ("iterm2/lib/iterm_profile.py", "wezterm/lib/shortcuts.lua", "wezterm/lib/platform.lua",
                   "wezterm/export_bindings.lua", "wezterm/lib/herdr_frontend.lua", "herdr/bindings.json",
                   "utils/tools/terminal-binding-gaps.json")
    return {path: hashlib.sha256((ROOT / path).read_text(encoding="utf-8").encode("utf-8")).hexdigest()
            for path in definitions}


def headless_check(executable: str | None = None) -> bool:
    return current_host()["runtime"] == "linux" and not (executable or os.environ.get("WEZTERM_TEST_BIN"))


def checked_reference() -> dict[str, Any]:
    """The published records, once the build's fingerprint record matches the definitions on disk."""
    data: dict[str, Any] = json.loads(REFERENCE.read_text(encoding="utf-8"))
    recorded = json.loads(DEFINITIONS.read_text(encoding="utf-8"))
    if recorded.get("definition_sha256") != definition_fingerprints():
        raise ValueError("Stale terminal binding definitions; regenerate on macOS, Windows or WSL")
    return data


PAGES = ROOT / "utils/tools/generated/terminal-bindings"
FRONT_MATTER = ["---", "tags: [terminals, shortcuts]", "---"]
GENERATED = "Generated by `python utils/tools/terminal_bindings.py`; do not edit this file."


def _from_pages(target: Path) -> str:
    """The link from a generated page (which lives in PAGES) to `target`, posix-relative.

    Computed from the pages' real location so moving the output tree cannot strand a link."""
    return Path(os.path.relpath(target, PAGES)).as_posix()


def render_markdown(data):
    """Return {relative page name: text}: an index hub plus one page per behavior category."""
    categories: dict[str, list] = {}
    for row in data["behaviors"]:
        categories.setdefault(row["id"].split(".")[0], []).append(row)
    pages = {}
    for name, rows in categories.items():
        details = []
        lines = [*FRONT_MATTER, f"# Terminal keybindings: {name}", "", GENERATED, "", "[Back to the index](./index.md).", "",
                 "| Behavior | " + " | ".join(LABELS) + " |", "|---" * (len(LABELS) + 1) + "|"]
        for row in rows:
            cells = []
            for target in TARGETS:
                cell = row["targets"][target]
                chord = cell.get("chord", "").replace("|", "&#124;")
                cells.append((f"{chord}<br>" if chord else "") + cell["status"])
                desc = cell.get("description", "")
                if cell.get("requires"):
                    desc += " Requires: " + "; ".join(cell["requires"]) + "."
                if desc:
                    details.append(f"| `{row['id']}` | {LABELS[TARGETS.index(target)]} | {desc.replace('|', '&#124;')} |")
            lines.append(f"| `{row['id']}` | " + " | ".join(cells) + " |")
        if details:
            lines += ["", "## Behavior differences and prerequisites", "", "| Behavior | Target | Details |", "|---|---|---|", *details]
        pages[f"{name}.md"] = "\n".join(lines) + "\n"
    index = [*FRONT_MATTER, "# Terminal keybindings", "", GENERATED, "",
             data["scope"], data["verification"], "",
             "## Categories", "",
             *(f"- [{name}](./{name}.md): {len(rows)} behavior{'s' * (len(rows) != 1)}." for name, rows in categories.items()), "",
             "## Statuses", "",
             "- `configured`: native binding.",
             "- `default-unverified`: inherited key declared by the helper, not inspected.",
             "- `shell-configured`: provided by the WSL shell hook.",
             "- `disabled`: native default explicitly disabled.",
             "- `not-applicable`: platform-only override.",
             "- `unsupported`: known gap.",
             "- `unverified`: no verified mapping.",
             "",
             "None of these statuses proves GUI functionality.", "",
             "## Sources and checks", "",
             f"- iTerm2: [native definitions]({_from_pages(ROOT / 'iterm2/lib/iterm_profile.py')}). Inherited helper entries remain unverified.",
             "- WezTerm: `wezterm/lib/shortcuts.lua` and `wezterm/lib/herdr_frontend.lua`, evaluated for both platforms using `herdr/bindings.json`.",
             "- WezTerm runs without GUI handlers or a running server.",
             "- Herdr owns attention, and broadcast typing is a popup relay (`herdr/herdr_broadcast.py`).",
             "- Explicit tmux/native backups retain their own semantics in `PARITY.md`.",
             f"- Gap reasons: [coverage exceptions]({_from_pages(GAPS)}).",
             "- New behaviors require a record or explicit gap in every target.",
             "- Definitions: `iterm2/lib/iterm_profile.py`, `wezterm/lib/shortcuts.lua`, `wezterm/lib/platform.lua`,",
             "  `wezterm/export_bindings.lua`, `wezterm/lib/herdr_frontend.lua` and `herdr/bindings.json`;",
             "  their fingerprints are recorded in `utils/tools/terminal-binding-definitions.json`.",
             f"- Machine-readable records: [terminal-bindings.json]({_from_pages(REFERENCE)}).",
             "- Stable behavior IDs can select records for tests and lookups; expected behavior still needs independent assertions.",
             "",
             "Regenerate: `python utils/tools/terminal_bindings.py`.",
             "Check without writing: `python utils/tools/terminal_bindings.py --check`.",
             "Pass `--wezterm PATH` or set `WEZTERM_TEST_BIN` if WezTerm is not on PATH (the standard Mac app bundle is also detected).",
             "On native Linux, the check verifies source fingerprints and generated Markdown. Regeneration uses WezTerm.",
             "Source fingerprints also detect action-only definition changes; behavioral tests establish their meaning.",
             "Run contract checks: `python -X utf8 -B -I tests/terminal_bindings_test.py`.",
             "Existing behavioral suites remain under `iterm2/tests/` and `wezterm/tests/`.", ""]
    return {"index.md": "\n".join(index), **pages}


def leftover_pages(outputs: dict[Path, str], pages_dir: Path = PAGES) -> list[Path]:
    """Page files the generator no longer writes."""
    return [path for path in sorted(pages_dir.glob("*.md")) if path not in outputs]


def artifacts_current(outputs: dict[Path, str], pages_dir: Path = PAGES) -> bool:
    return (all(path.is_file() and path.read_text(encoding="utf-8") == content for path, content in outputs.items())
            and not leftover_pages(outputs, pages_dir))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="exit 1 when the generated reference is stale")
    parser.add_argument("--wezterm", help="wezterm executable that reports the key bindings")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        headless = args.check and headless_check(args.wezterm)
        data = checked_reference() if headless else build_matrix(args.wezterm)
        outputs = {
            REFERENCE: json.dumps(data, ensure_ascii=False, indent=2) + "\n",
            DEFINITIONS: json.dumps({"definition_sha256": definition_fingerprints()}, indent=2) + "\n",
            **{PAGES / name: text for name, text in render_markdown(data).items()},
        }
        if args.check:
            if not artifacts_current(outputs):
                print("Stale terminal binding reference; run python utils/tools/terminal_bindings.py", file=sys.stderr)
                return 1
            mode = "source and artifacts" if headless else "native export"
            print(f"Terminal binding reference is current ({len(TARGETS)} targets, {mode}).")
        else:
            for path in leftover_pages(outputs):
                path.unlink()
            PAGES.mkdir(parents=True, exist_ok=True)
            for path, content in outputs.items():
                path.write_text(content, encoding="utf-8", newline="\n")
            print(f"Generated {len(data['behaviors'])} behaviors across {len(TARGETS)} targets.")
        return 0
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"Terminal binding check failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
