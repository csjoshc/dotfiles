#!/usr/bin/env python3
"""Generate the Orca plugin that forwards WezTerm's Herdr chords, and the shortcut preset beside it.

Orca hosts the Herdr client in one terminal. WezTerm's Herdr mode sends Herdr's prefix and one input per
chord (wezterm/lib/herdr_frontend.lua); the plugin types the same input for the same Mac chord. The chords
stay in docs/terminal-bindings.json and the inputs in herdr/bindings.json: nothing is listed here."""

import json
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


def main() -> int:
    for path, text in outputs().items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"Generated {len(forwards())} forwarded chords.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
