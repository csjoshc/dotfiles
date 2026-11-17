#!/usr/bin/env python3
"""Generate the Orca plugin that forwards WezTerm's Herdr chords, and the shortcut preset beside it.

Orca hosts the Herdr client in one terminal. WezTerm's Herdr mode sends Herdr's prefix and one input per
chord (wezterm/lib/herdr_frontend.lua); the plugin types the same input for the same Mac chord. The chords
stay in docs/terminal-bindings.json and the inputs in herdr/bindings.json: nothing is listed here."""

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PLUGIN = ROOT / "orca/plugin"
MODS = {"CMD": "Cmd", "CTRL": "Ctrl", "OPT": "Alt", "SHIFT": "Shift"}  # in the order a chord is written
KEYS = {"LeftArrow": "ArrowLeft", "RightArrow": "ArrowRight", "UpArrow": "ArrowUp", "DownArrow": "ArrowDown",
        "[": "BracketLeft", "]": "BracketRight", "/": "Slash"}
# herdr_frontend.lua binds tab N by code, not by a behavior of bindings.json: tab N is code 2 + N.
TAB_SELECT, TAB_CODE = "tab.select", 2
# Plugin chords reach a focused terminal from this release on; before it they ran in app focus only.
ENGINE = ">=1.4.254"
PREFIX = "\x02"  # Ctrl+B: the prefix wezterm/herdr/config.py gives Herdr and herdr_frontend.lua sends


def canonical(chord: str) -> str:
    """A chord as Orca compares it on a Mac: `Mod` is Cmd, modifier order and letter case do not matter."""
    *mods, key = (part.strip() for part in chord.split("+"))
    return "+".join(sorted("Cmd" if mod == "Mod" else mod for mod in mods) + [key.upper() if len(key) == 1 else key])


def collisions(action: str, chord: str, taken: set[str]) -> set[str]:
    """The forwarded chords an Orca action's chord sits on. A select-by-index chord names its first digit
    and stands for all nine."""
    spelled = canonical(chord)
    if action.endswith("selectByIndex") and spelled[-1:].isdigit():
        return {spelled[:-1] + str(n) for n in range(1, 10)} & taken
    return {spelled} & taken


def forwards() -> list[dict[str, str]]:
    """One row per chord WezTerm's Herdr mode forwards on a Mac: the command, its title, the chord and
    the input WezTerm sends after Herdr's prefix."""
    reference = json.loads((ROOT / "docs/terminal-bindings.json").read_text(encoding="utf-8"))["behaviors"]
    herdr = json.loads((ROOT / "herdr/bindings.json").read_text(encoding="utf-8"))
    by_behavior = {entry["behavior"]: entry["input"] for entry in herdr if "behavior" in entry and "code" in entry}
    by_code = {entry["code"]: entry["input"] for entry in herdr if "code" in entry}
    rows = []
    for behavior in reference:
        record = behavior["targets"]["wezterm-mac"]
        bindings = record.get("bindings") or []
        if record.get("status") != "configured" or not (behavior["id"] in by_behavior or behavior["id"] == TAB_SELECT):
            continue
        for n, binding in enumerate(bindings, 1):
            # Spaced: gitleaks takes a manifest's unspaced three-part chord for a secret. Orca trims each part.
            chord = " + ".join([MODS[mod] for mod in MODS if mod in binding["mods"].split("|")]
                             + [KEYS.get(binding["key"], binding["key"].upper() if len(binding["key"]) == 1 else binding["key"])])
            if behavior["id"] == TAB_SELECT:
                rows.append({"command": f"{TAB_SELECT}.{n}", "title": f"Herdr: tab {n}", "key": chord,
                             "input": by_code[TAB_CODE + n]})
            else:
                rows.append({"command": behavior["id"], "title": "Herdr: " + record["description"], "key": chord,
                             "input": by_behavior[behavior["id"]]})
    return rows


def preset(taken: set[str]) -> dict[str, list[str]]:
    """Orca's own Mac shortcuts that sit on a forwarded chord, each with the chords it keeps."""
    defaults = json.loads((ROOT / "orca/defaults.json").read_text(encoding="utf-8"))["darwin"]
    return {action: [chord for chord in chords if not collisions(action, chord, taken)]
            for action, chords in defaults.items() if any(collisions(action, chord, taken) for chord in chords)}


def outputs() -> dict[Path, str]:
    rows = forwards()
    manifest = {
        "manifestVersion": 2,
        "id": "dotfiles-herdr",
        "name": "Herdr chords",
        "version": "0.1.0",
        "description": "Types the chords WezTerm's Herdr mode binds into this workspace's Herdr terminal.",
        "engines": {"orca": ENGINE},
        "execution": "trusted-worker",
        "pluginApi": 1,
        "main": "main.mjs",
        "capabilities": [{"kind": "workspace:read"}, {"kind": "terminal:send"}],
        "contributes": {
            # One command per behavior, however many chords reach it.
            "commands": [{"id": command, "title": title, "when": "workspace"}
                         for command, title in {row["command"]: row["title"] for row in rows}.items()],
            "keybindings": [{"command": row["command"], "key": row["key"], "when": "workspace"} for row in rows],
        },
    }
    table = json.dumps({row["command"]: PREFIX + row["input"] for row in rows}, indent=2)
    keys = {"version": 1, "keybindings": {}, "platforms": {
        "darwin": preset({canonical(row["key"]) for row in rows}), "linux": {}, "win32": {}}}
    return {
        PLUGIN / "orca-plugin.json": json.dumps(manifest, indent=2) + "\n",
        PLUGIN / "forward.mjs": "// Generated by `python utils/tools/orca_plugin.py`; do not edit this file.\n"
                                f"export default {table};\n",
        ROOT / "orca/keybindings.json": json.dumps(keys, indent=2) + "\n",
    }


def inputs_of(module: str) -> dict[str, str]:
    """The table forward.mjs exports: command -> the text typed into the Herdr terminal."""
    return json.loads(module[module.index("{"):module.rindex("}") + 1])


def write(path: Path, text: str) -> None:
    """Replace a file in one step, keeping its mode: Orca may read its shortcut file while it is written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(path.name + ".tmp")
    # Not Path.write_text(newline=): bootstrap runs this on the system python3, which may be 3.9.
    with open(scratch, "w", encoding="utf-8", newline="\n") as out:
        out.write(text)
    if path.exists():
        shutil.copymode(path, scratch)
    os.replace(scratch, path)


def merged(mine: dict) -> dict:
    """The user's shortcut file with the preset in it: every Mac chord of theirs that sits on a forwarded
    chord is dropped, an action only the preset names is added, and everything else stays as it was."""
    taken = {canonical(row["key"]) for row in forwards()}
    # The three platforms Orca writes, so a file made here has the shape of one Orca made.
    platforms = {"darwin": {}, "linux": {}, "win32": {}, **mine.get("platforms", {})}
    mac = {action: [chord for chord in chords if not (isinstance(chord, str) and collisions(action, chord, taken))]
           if isinstance(chords, list) else chords
           for action, chords in platforms["darwin"].items()}
    platforms["darwin"] = {**preset(taken), **mac}
    return {"version": 1, "keybindings": {}, **mine, "platforms": platforms}


def merge(path: Path, stamp: str, check: bool) -> int:
    """Merge the preset into the user's file, keeping the old one beside it. 1 from --check when the file
    would change; 2 when it is not a shortcut file this can read, which is then left as it is."""
    old = path.read_text(encoding="utf-8") if path.is_file() else None
    try:
        mine = json.loads(old) if old else {}
        usable = isinstance(mine, dict) and isinstance(mine.get("platforms", {}), dict) \
            and isinstance(mine.get("platforms", {}).get("darwin", {}), dict)
    except ValueError:
        usable = False
    if not usable:
        print(f"orca: {path} is not a shortcut file Orca wrote; left as it is", file=sys.stderr)
        return 2
    new = json.dumps(merged(mine), indent=2) + "\n"
    if new == old:
        return 0
    if check:
        return 1
    if old is not None:
        shutil.copy2(path, path.with_name(f"{path.name}.pre-bootstrap.{stamp}"))
    write(path, new)
    print(f"merged   orca/keybindings.json into {path}")
    return 0


def load() -> int:
    """Load the plugin folder into the running Orca. Orca runs none of its code until the user approves the
    access it lists: that access and the command that approves it are printed, and nothing is approved."""
    try:
        argv = ["orca", "plugin", "dev", "load", str(PLUGIN), "--json"]
        done = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as failed:
        print(f"orca: plugin not loaded: {failed}")
        return 1
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        # No JSON: what orca printed is the reason.
        answer = {"error": {"message": (done.stderr or done.stdout).strip()}}
    if answer.get("ok"):
        print(f"ok       orca plugin loaded from {PLUGIN}")
        return 0
    refused = answer.get("error") or {}
    if refused.get("code") != "approval_required":
        print(f"orca: plugin not loaded: {str(refused.get('message') or 'orca gave no reason').splitlines()[0]}")
        return 1
    asked = refused.get("data") or {}
    grants = asked.get("grants") or {}
    print("orca: the plugin is loaded and runs nothing until you approve this access:")
    for line in [grants.get("executionDescription"), *(part.get("description") for part in grants.get("capabilities") or [])]:
        if line:
            print(f"orca:   - {line}")
    print(f"orca: to approve, run: orca plugin dev load {PLUGIN} {asked.get('approveFlag', '')}".rstrip())
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--merge", metavar="FILE", type=Path, help="merge the shortcut preset into the user's file")
    parser.add_argument("--stamp", default="now", help="suffix of the backup --merge keeps")
    parser.add_argument("--check", action="store_true", help="with --merge: change nothing, exit 1 when it would")
    parser.add_argument("--load", action="store_true", help="load the plugin into the running Orca")
    args = parser.parse_args()
    if args.merge:
        return merge(args.merge, args.stamp, args.check)
    if args.load:
        return load()
    for path, text in outputs().items():
        write(path, text)
    print(f"Generated {len(forwards())} forwarded chords.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
