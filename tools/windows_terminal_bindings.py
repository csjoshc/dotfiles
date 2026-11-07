"""Extract a versioned reference from Microsoft defaults, never local user settings."""
import hashlib
import json
import re
from urllib.request import urlopen

# Only semantic correspondence is authored here; keys and action payloads come from upstream.
COMMANDS = {
    "tab.previous": ["PrevTab"], "tab.next": ["NextTab"],
    "tab.move_left": ["MoveTabBackward"], "tab.move_right": ["MoveTabForward"],
    "tab.rename": ["OpenTabRenamer"], "tab.new": ["OpenNewTab"],
    "window.new": ["OpenNewWindow"], "window.fullscreen": ["ToggleFullscreen"],
    "pane.split_right": ["DuplicatePaneRight"], "pane.split_down": ["DuplicatePaneDown"],
    "pane.previous": ["MoveFocusPreviousInOrder"], "pane.next": ["MoveFocusNextInOrder"],
    "pane.focus_left": ["MoveFocusLeft"], "pane.focus_right": ["MoveFocusRight"],
    "pane.focus_up": ["MoveFocusUp"], "pane.focus_down": ["MoveFocusDown"],
    "pane.resize_left": ["ResizePaneLeft"], "pane.resize_right": ["ResizePaneRight"],
    "pane.resize_up": ["ResizePaneUp"], "pane.resize_down": ["ResizePaneDown"],
    "pane.to_window": ["MovePaneToNewWindow"], "pane.zoom": ["TogglePaneZoom"],
    "pane.close": ["ClosePane"], "pane.broadcast": ["ToggleBroadcastInput"],
    "scrollback.clear": ["ClearBuffer"], "scrollback.search": ["FindText"],
    "clipboard.copy_paste": ["CopyToClipboard", "PasteFromClipboard"],
    "font.size": ["IncreaseFontSize", "DecreaseFontSize", "ResetFontSize"],
    "selection.copy_mode": ["ToggleMarkMode"], "help.command_palette": ["ToggleCommandPalette"],
    "tab.select": [*[f"SwitchToTab{i}" for i in range(8)], "SwitchToLastTab"],
}
NOTES = {
    "pane.split_right": "Split right, duplicating the profile; does not clone a running program or create a worktree.",
    "pane.split_down": "Split down, duplicating the profile; does not clone a running program or create a worktree.",
    "clipboard.copy_paste": "Copy aliases include Enter, which applies to a selection; paste has separate bindings.",
    "tab.select": "Ctrl+Alt+1–8 selects indexed tabs; Ctrl+Alt+9 selects the last tab.",
    "pane.close": "Close pane; live close/confirmation behavior has not been verified.",
    "pane.to_window": "Move the active pane into a new window; no default shortcut.",
}


def parse_jsonc(text):
    # Match quoted strings first so URLs and comment-like text survive both passes.
    string = r'"(?:[^"\\]|\\.)*"'
    text = re.sub(string + r"|//[^\n]*|/\*.*?\*/",
                  lambda m: m[0] if m[0].startswith('"') else "", text, flags=re.S)
    text = re.sub(string + r"|,\s*(?=[}\]])",
                  lambda m: m[0] if m[0].startswith('"') else "", text)
    return json.loads(text)


def extract_defaults(payload, version, source):
    data = parse_jsonc(payload.decode("utf-8-sig"))
    actions = {r["id"]: r["command"] for r in data["actions"] if "id" in r and "command" in r}
    keys: dict[str, list[str]] = {}
    for row in data["keybindings"]:
        keys.setdefault(row["id"], []).append(row["keys"])
    records = []
    for behavior, names in COMMANDS.items():
        ids = ["Terminal." + name for name in names]
        missing = set(ids) - actions.keys()
        if missing:
            raise ValueError(f"upstream commands missing: {sorted(missing)}")
        chords = [key for name in ids for key in keys.get(name, [])]
        records.append({
            "id": behavior, "chord": " / ".join(chords), "chords": chords,
            "status": "default-reference" if chords else "unbound",
            "description": NOTES.get(behavior, " / ".join(names)),
            "action": {name: actions[name] for name in ids}, "requires": [],
        })
    return {"version": version, "source": source, "sha256": hashlib.sha256(payload).hexdigest(), "records": records}


def refresh(version):
    if not re.fullmatch(r"v[0-9]+(?:\.[0-9]+){3}", version):
        raise ValueError("expected a release tag such as v1.24.12741.0")
    source = f"https://raw.githubusercontent.com/microsoft/terminal/{version}/src/cascadia/TerminalSettingsModel/defaults.json"
    with urlopen(source, timeout=30) as response:
        return extract_defaults(response.read(), version, source)
