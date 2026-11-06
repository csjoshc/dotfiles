import json
import re
from pathlib import Path

INPUTS = ("orca/settings.json", "orca/keybindings.json", "orca/plugin/orca-plugin.json")
COMMANDS = {
    "cloneRight": "pane.clone_right", "cloneDown": "pane.clone_down", "fanOut": "pane.fan_out",
    "jumpAgent": "agent.jump", "saveHandoff": "scrollback.save_handoff", "appearance": "window.appearance",
    "help": "help.shortcuts", "broadcast": "pane.broadcast", "paneToTab": "pane.to_tab", "pickPane": "pane.pick",
    "tabMoveLeft": "tab.move_left", "tabMoveRight": "tab.move_right", "fullscreen": "window.fullscreen",
    "terminalFontIncrease": "font.size", "terminalFontDecrease": "font.size", "terminalFontReset": "font.size",
    **{f"focus{direction.title()}": f"pane.focus_{direction}" for direction in ("left", "right", "up", "down")},
    **{f"resize{direction.title()}": f"pane.resize_{direction}" for direction in ("left", "right", "up", "down")},
}
NATIVE = {
    "terminal.closePane": ("pane.close", "Mod+W"),
    "terminal.splitRight": ("pane.split_right", "Mod+D"),
    "terminal.splitDown": ("pane.split_down", "Mod+Shift+D"),
    "terminal.focusNextPane": ("pane.next", "Mod+BracketRight"),
    "terminal.focusPreviousPane": ("pane.previous", "Mod+BracketLeft"),
    "terminal.expandPane": ("pane.zoom", "Mod+Shift+Enter"),
    "terminal.copySelection": ("clipboard.copy_paste", "Mod+C"),
    "terminal.paste": ("clipboard.copy_paste", "Mod+V"),
    "terminal.search": ("scrollback.search", "Mod+F"),
    "terminal.clear": ("scrollback.clear", "Mod+K"),
    "tab.newTerminal": ("tab.new", "Mod+T"),
    "tab.close": ("tab.close", "Mod+W"),
    "tab.rename": ("tab.rename", "Mod+R"),
    "tab.nextAllTypes": ("tab.next", "Mod+Shift+BracketRight"),
    "tab.previousAllTypes": ("tab.previous", "Mod+Shift+BracketLeft"),
    "tab.selectByIndex": ("tab.select", "Ctrl+1"),
}
UNBOUND = {
    "refreshAgentLabels": {"status": "unbound", "description": "Agent labels have no shared shortcut behavior ID."},
    "gracefulClose": {
        "status": "unbound", "behavior": "pane.close",
        "description": "Opt-in command, not native Cmd+W; graceful agent exit is limited to Claude/Codex.",
    },
    "idleCleanup": {"status": "unsupported", "description": "Idle cleanup is unavailable; command only reports the gap."},
}
NOTES = {
    "pane.close": "Native close remains in place; not the plugin gracefulClose command. No generic graceful-exit guarantee.",
    "pane.split_right": "Split right within the tab's worktree; does not allocate an agent lease.",
    "pane.split_down": "Split down within the tab's worktree; does not allocate an agent lease.",
    "pane.to_tab": "Move pane to a tab retaining its PTY; requires the custom native control.",
    "pane.pick": "Numbered pane picker through the custom native control.",
    "pane.broadcast": "Toggle input broadcast within the current tab.",
    "scrollback.save_handoff": "Export retained scrollback through the plugin wrapper; runtime acceptance ongoing.",
    "agent.jump": "Jump to an agent needing attention through the plugin wrapper; runtime acceptance ongoing.",
    "pane.fan_out": "Fan-out wrapper; new agent leases use separate workspaces. Runtime acceptance ongoing.",
    "window.appearance": "Toggle shared appearance through the custom native control and authored light/dark settings.",
    "help.shortcuts": "Open native effective shortcuts; this generated table does not inspect live effective settings.",
    "font.size": "Terminal font increase, decrease and reset, not UI zoom; authored settings supply the base size.",
}


def parse_chord(chord):
    if not isinstance(chord, str):
        raise ValueError(f"invalid Orca chord: {chord!r}")
    parts = chord.split("+")
    modifiers, key = parts[:-1], parts[-1]
    if "Mod" in modifiers and ({"Meta", "Ctrl"} & set(modifiers)):
        raise ValueError(f"Orca forbids Mod combined with Meta or Ctrl: {chord}")
    aliases = {"Mod": "CMD", "Meta": "CMD", "Ctrl": "CTRL", "Alt": "ALT", "Shift": "SHIFT"}
    if (not modifiers or len(set(modifiers)) != len(modifiers)
            or any(mod not in aliases for mod in modifiers) or not re.fullmatch(r"[A-Za-z0-9]+", key)):
        raise ValueError(f"invalid Orca chord: {chord}")
    mods = {aliases[mod] for mod in modifiers}
    names = {"ArrowLeft": "LeftArrow", "ArrowRight": "RightArrow", "ArrowUp": "UpArrow", "ArrowDown": "DownArrow",
             "BracketLeft": "[", "BracketRight": "]", "Slash": "/", "Equal": "=", "Minus": "-", "Plus": "+"}
    key = names.get(key, key)
    symbols = {"LeftArrow": "←", "RightArrow": "→", "UpArrow": "↑", "DownArrow": "↓", "Enter": "⏎"}
    shown = "".join(symbol for mod, symbol in (("CTRL", "⌃"), ("ALT", "⌥"), ("SHIFT", "⇧"), ("CMD", "⌘"))
                    if mod in mods) + symbols.get(key, key)
    return shown, {"mods": "|".join(sorted(mods)), "key": key}


def action(command, keys, status, when=None):
    if not isinstance(keys, list) or any(not isinstance(key, str) for key in keys):
        raise ValueError(f"Orca binding list required: {command}")
    if command in {"tab.selectByIndex", "workspace.selectByIndex"}:
        if any(not re.search(r"\+[1-9]$", key) for key in keys):
            raise ValueError(f"Orca digit-index binding required: {command}")
        keys = [f"{key[:-1]}{digit}" for key in keys for digit in range(1, 10)]
    for key in keys:
        parse_chord(key)
    return {"command": command, "keys": keys, "status": status if keys else "unbound", "when": when}


def record(behavior, actions, description, requires):
    parsed = [parse_chord(key) for item in actions for key in item["keys"]]
    status = "unbound" if not parsed else (
        "default-unverified" if any(item["status"] == "default-unverified" for item in actions) else "configured")
    return {"id": behavior, "chord": " / ".join(shown for shown, _ in parsed), "status": status,
            "bindings": [binding for _, binding in parsed], "actions": actions,
            "description": NOTES.get(behavior, description), "requires": requires}


def export(root: Path):
    settings, native, manifest = [json.loads((root / path).read_text(encoding="utf-8")) for path in INPUTS]
    if native.get("version") != 1 or manifest.get("manifestVersion") != 2:
        raise ValueError("unsupported Orca keybinding or plugin manifest version")
    overrides = {**native["keybindings"], **native.get("platforms", {}).get("darwin", {})}
    for command, keys in overrides.items():
        action(command, keys, "configured")
    contributes = manifest["contributes"]
    commands = {item["id"]: item for item in contributes["commands"]}
    if len(commands) != len(contributes["commands"]):
        raise ValueError("duplicate Orca plugin command")
    unknown = commands.keys() - COMMANDS.keys() - UNBOUND.keys()
    if unknown:
        raise ValueError(f"unmapped Orca plugin commands: {sorted(unknown)}")
    bindings: dict[str, list[dict]] = {}
    for item in contributes["keybindings"]:
        command = item["command"]
        if command not in commands or command not in COMMANDS:
            raise ValueError(f"unmapped Orca binding command: {command}")
        bindings.setdefault(command, []).append(item)
    grouped: dict[str, list[dict]] = {}
    titles: dict[str, list[str]] = {}
    for command, definition in commands.items():
        if command not in COMMANDS:
            continue
        behavior = COMMANDS[command]
        items = bindings.get(command, [])
        actions = [action(command, [item["key"]], "configured", item.get("when", definition.get("when")))
                   for item in items] or [action(command, [], "unbound", definition.get("when"))]
        grouped.setdefault(behavior, []).extend(actions)
        titles.setdefault(behavior, []).append(definition["title"])
    requirements = [f"Orca {manifest['engines']['orca']} custom native controls", "Enabled authored dotfiles plugin"]
    records = [record(behavior, actions, " / ".join(titles[behavior]), requirements)
               for behavior, actions in grouped.items()]
    for row in records:
        if row["id"] in {"pane.clone_right", "pane.clone_down"}:
            row["description"] += "; agent clones allocate a lease in a separate workspace. Runtime acceptance ongoing."
    grouped = {}
    for command, (behavior, default) in NATIVE.items():
        status = "configured" if command in overrides else "default-unverified"
        grouped.setdefault(behavior, []).append(action(command, overrides.get(command, [default]), status))
    records.extend(record(behavior, actions, "Native " + " / ".join(item["command"] for item in actions), [])
                   for behavior, actions in grouped.items())
    for status, behaviors, reason in (
        ("unsupported", ("window.new", "pane.to_window", "pane.swap", "selection.copy_mode", "selection.quick_select"),
         "No supported mapping in the selected Orca integration."),
        ("unverified", ("help.command_palette", "editing.delete_line_start", "editing.delete_word", "editing.newline",
                        "editing.word_back", "editing.word_forward"),
         "No inspected mapping; terminal input and shell behavior are not established by the preset."),
        ("not-applicable", tuple(f"font.disable_ctrl_{key}" for key in ("equals", "minus", "plus", "zero")),
         "WezTerm Windows-only override that preserves Ctrl input for WSL zsh."),
    ):
        records.extend({"id": behavior, "chord": "", "status": status, "description": reason, "requires": []}
                       for behavior in behaviors)
    source = {
        "paths": list(INPUTS), "version": "not inspected", "engine_requirement": manifest["engines"]["orca"],
        "settings": settings, "native_overrides": overrides,
        "unbound_commands": {command: UNBOUND[command] for command in commands if command in UNBOUND},
        "verification": "Authored configuration only; inherited native shortcuts are default-unverified. "
                        "Plugin wrapper runtime acceptance is ongoing; configured does not mean app-verified.",
    }
    return records, source
