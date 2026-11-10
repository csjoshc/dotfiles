# Dynamic Profile for iTerm2. Source of truth for the bootstrap profile, its keys and the help list.
# Action ids are from iTerm2's sources/Keyboard/iTermKeyBindingAction.h.

import json
import os

try:
    from .agent import KIND_BG
except ImportError:
    from agent import KIND_BG  # type: ignore[no-redef]

GUID = "c0deba5e-b007-4000-8000-000000000001"
NAME = "bootstrap"

NEXT_TAB, PREVIOUS_TAB = 0, 2
SEND_ESCAPE, SEND_HEX = 10, 11
SELECT_PANE_LEFT, SELECT_PANE_RIGHT, SELECT_PANE_ABOVE, SELECT_PANE_BELOW = 18, 19, 20, 21
TOGGLE_FULLSCREEN = 23
SELECT_MENU_ITEM = 25
SPLIT_HORIZONTALLY, SPLIT_VERTICALLY = 28, 29
NEXT_PANE, PREVIOUS_PANE = 30, 31
MOVE_TAB_LEFT, MOVE_TAB_RIGHT = 33, 34
INVOKE = 60

# NSEventModifierFlag: command 0x100000, shift 0x20000, option 0x80000,
# control 0x40000, numeric-pad/function 0x200000 (arrow keys).
CMD = 0x100000
SHIFT = 0x20000
OPT = 0x80000
CTRL = 0x40000
FN = 0x200000
LEFT, RIGHT, UP, DOWN = 0xF702, 0xF703, 0xF700, 0xF701
RETURN, DELETE = 0x0D, 0x7F

# Opaque, so screenshots come out clean. Focus shows as an overcast over the whole pane:
# inactive split panes and background windows dim by the pane amount, and the daemon deepens
# it while another app is in front.
PANE_DIMMING = 0.28
APP_INACTIVE_DIMMING = 0.36

# App-wide settings the installer and the daemon both apply.
PREFERENCES = (
    ("EnableAPIServer", True),
    ("UseMetal", True),
    ("DimInactiveSplitPanes", True),
    ("DimOnlyText", False),
    ("DimBackgroundWindows", True),
    ("SplitPaneDimmingAmount", PANE_DIMMING),
    # Match WezTerm: OSC 52 clipboard, dark tab bar (light in light mode, preferences()), own
    # tabs, no scroll animation.
    ("AllowClipboardAccess", True),
    ("TabStyleWithAutomaticOption", 1),
    ("AppleWindowTabbingMode", "manual"),
    ("NSScrollAnimationEnabled", False),
    # Stock default, managed so a toggled-off install converges. iTerm2 skips it while the app
    # reports mouse clicks (Herdr, mouse-mode tmux); WezTerm has no equivalent (PARITY.md).
    ("OptionClickMovesCursor", True),
)

# Catppuccin Mocha, matching wezterm/lib/look.lua.
MOCHA = {
    "Background Color": "1E1E2E",
    "Foreground Color": "CDD6F4",
    "Bold Color": "CDD6F4",
    "Cursor Color": "F5E0DC",
    "Cursor Text Color": "1E1E2E",
    "Link Color": "89DCEB",
    "Selected Text Color": "CDD6F4",
    "Selection Color": "585B70",
    "Ansi 0 Color": "45475A",
    "Ansi 1 Color": "F38BA8",
    "Ansi 2 Color": "A6E3A1",
    "Ansi 3 Color": "F9E2AF",
    "Ansi 4 Color": "89B4FA",
    "Ansi 5 Color": "F5C2E7",
    "Ansi 6 Color": "94E2D5",
    "Ansi 7 Color": "BAC2DE",
    "Ansi 8 Color": "585B70",
    "Ansi 9 Color": "F38BA8",
    "Ansi 10 Color": "A6E3A1",
    "Ansi 11 Color": "F9E2AF",
    "Ansi 12 Color": "89B4FA",
    "Ansi 13 Color": "F5C2E7",
    "Ansi 14 Color": "94E2D5",
    "Ansi 15 Color": "A6ADC8",
}

# Catppuccin Latte in the same slots, for light mode (Cmd+Shift+T). Accents are latte_ink in
# theme/palette.json: Latte's own yellow, pink and sky are under 2.5:1 on the background.
LATTE = {
    "Background Color": "EFF1F5",
    "Foreground Color": "4C4F69",
    "Bold Color": "4C4F69",
    "Cursor Color": "7C7F93",
    "Cursor Text Color": "EFF1F5",
    "Link Color": "0374A1",
    "Selected Text Color": "4C4F69",
    "Selection Color": "ACB0BE",
    "Ansi 0 Color": "5C5F77",
    "Ansi 1 Color": "D20F39",
    "Ansi 2 Color": "327C21",
    "Ansi 3 Color": "996114",
    "Ansi 4 Color": "1E66F5",
    "Ansi 5 Color": "8839EF",
    "Ansi 6 Color": "13797E",
    "Ansi 7 Color": "ACB0BE",
    "Ansi 8 Color": "6C6F85",
    "Ansi 9 Color": "D20F39",
    "Ansi 10 Color": "327C21",
    "Ansi 11 Color": "996114",
    "Ansi 12 Color": "1E66F5",
    "Ansi 13 Color": "8839EF",
    "Ansi 14 Color": "13797E",
    "Ansi 15 Color": "BCC0CC",
}
COLORS = {"dark": MOCHA, "light": LATTE}
# TabStyleWithAutomaticOption: 0 light, 1 dark; the tab bar follows the mode like WezTerm's.
TAB_STYLE = {"dark": 1, "light": 0}


def appearance_path():
    # The one word WezTerm's Cmd+Shift+T writes too (wezterm/lib/look.lua).
    state = os.environ.get("XDG_STATE_HOME") or os.path.join(os.environ.get("HOME", ""), ".local", "state")
    return os.path.join(state, "dotfiles", "appearance")


def appearance():
    try:
        with open(appearance_path(), encoding="utf-8") as f:
            return "light" if f.readline().strip() == "light" else "dark"
    except OSError:
        return "dark"


def preferences(mode=None):
    tab_style = TAB_STYLE[mode or appearance()]
    return tuple((key, tab_style if key == "TabStyleWithAutomaticOption" else value) for key, value in PREFERENCES)


def _menu(title, identifier=None):
    # Select Menu Item stores "title\nidentifier"; the identifier survives localization.
    return {"Action": SELECT_MENU_ITEM, "Text": f"{title}\n{identifier or title}"}


def _rpc(name):
    return {"Action": INVOKE, "Text": f"{name}()"}


def _escape(text):
    return {"Action": SEND_ESCAPE, "Text": text, "Version": 2, "Apply Mode": 0, "Escaping": 2}


def _divider(word):
    return _menu(f"Move Divider {word}", f"Resize Split Pane.Move Divider {word}")


# Native per-tab broadcast follows panes added later and shows iTerm2's own indicator.
BROADCAST = _menu(
    "Broadcast Input to All Panes in Current Tab",
    "Broadcast Input.Broadcast Input to All Panes in Current Tab",
)

# One table drives the key map and the Cmd+/ list, so help cannot drift from the bindings.
# Shifted letters use the shifted character: iTerm2 matches Cmd+Shift+E as "E", not "e".
# (group, key code, modifiers, action, description, stable behavior id)
BINDINGS = (
    ("Tabs", LEFT, CMD | FN, {"Action": PREVIOUS_TAB, "Text": ""}, "Previous tab", "tab.previous"),
    ("Tabs", RIGHT, CMD | FN, {"Action": NEXT_TAB, "Text": ""}, "Next tab", "tab.next"),
    ("Tabs", LEFT, CMD | SHIFT | FN, {"Action": MOVE_TAB_LEFT, "Text": ""}, "Move tab left", "tab.move_left"),
    ("Tabs", RIGHT, CMD | SHIFT | FN, {"Action": MOVE_TAB_RIGHT, "Text": ""}, "Move tab right", "tab.move_right"),
    ("Tabs", ord("L"), CMD | SHIFT, _menu("Edit Tab Title"), "Rename tab (empty to reset)", "tab.rename"),
    ("Tabs", ord("W"), CMD | SHIFT, _menu("Close All Panes in Tab"), "Close tab (asks first)", "tab.close"),
    ("Panes", ord("d"), CMD, {"Action": SPLIT_VERTICALLY, "Text": GUID}, "Split side by side", "pane.split_right"),
    ("Panes", ord("D"), CMD | SHIFT, {"Action": SPLIT_HORIZONTALLY, "Text": GUID}, "Split stacked", "pane.split_down"),
    ("Panes", ord("e"), CMD, _rpc("bootstrap_clone_right"), "Split side by side, same program in a new git worktree", "pane.clone_right"),
    ("Panes", ord("E"), CMD | SHIFT, _rpc("bootstrap_clone_down"), "Split stacked, same program in a new git worktree", "pane.clone_down"),
    ("Panes", ord("G"), CMD | SHIFT, _rpc("bootstrap_fan_out"), "Fan out into an even grid", "pane.fan_out"),
    ("Panes", ord("["), CMD, {"Action": PREVIOUS_PANE, "Text": ""}, "Previous pane", "pane.previous"),
    ("Panes", ord("]"), CMD, {"Action": NEXT_PANE, "Text": ""}, "Next pane", "pane.next"),
    ("Panes", LEFT, CMD | OPT | FN, {"Action": SELECT_PANE_LEFT, "Text": ""}, "Focus pane to the left", "pane.focus_left"),
    ("Panes", RIGHT, CMD | OPT | FN, {"Action": SELECT_PANE_RIGHT, "Text": ""}, "Focus pane to the right", "pane.focus_right"),
    ("Panes", UP, CMD | OPT | FN, {"Action": SELECT_PANE_ABOVE, "Text": ""}, "Focus pane above", "pane.focus_up"),
    ("Panes", DOWN, CMD | OPT | FN, {"Action": SELECT_PANE_BELOW, "Text": ""}, "Focus pane below", "pane.focus_down"),
    ("Panes", LEFT, CMD | CTRL | FN, _divider("Left"), "Move pane divider left", "pane.resize_left"),
    ("Panes", RIGHT, CMD | CTRL | FN, _divider("Right"), "Move pane divider right", "pane.resize_right"),
    ("Panes", UP, CMD | CTRL | FN, _divider("Up"), "Move pane divider up", "pane.resize_up"),
    ("Panes", DOWN, CMD | CTRL | FN, _divider("Down"), "Move pane divider down", "pane.resize_down"),
    ("Panes", ord("B"), CMD | SHIFT, _menu("Move Session to Tab"), "Break pane out into its own tab", "pane.to_tab"),
    ("Panes", ord("N"), CMD | SHIFT, _menu("Move Session to Window"), "Move pane to new window", "pane.to_window"),
    ("Panes", ord("S"), CMD | SHIFT, _rpc("bootstrap_save_scrollback"), "Save scrollback to .agent-local/handoff/ and copy absolute path; a full-screen app saves only the visible page", "scrollback.save_handoff"),
    ("Panes", RETURN, CMD | SHIFT, _menu("Maximize Active Pane"), "Zoom pane (toggle)", "pane.zoom"),
    ("Window", RETURN, CMD, {"Action": TOGGLE_FULLSCREEN, "Text": ""}, "Toggle fullscreen", "window.fullscreen"),
    ("Window", ord("k"), CMD, _menu("Clear Buffer"), "Clear scrollback", "scrollback.clear"),
    ("Window", ord("T"), CMD | SHIFT, _rpc("bootstrap_toggle_appearance"), "Toggle light and dark mode", "window.appearance"),
    ("Editing", DELETE, CMD, {"Action": SEND_HEX, "Text": "0x15"}, "Delete to line start", "editing.delete_line_start"),
    ("Editing", LEFT, OPT | FN, _escape("b"), "Word back", "editing.word_back"),
    ("Editing", RIGHT, OPT | FN, _escape("f"), "Word forward", "editing.word_forward"),
    ("Editing", DELETE, OPT, {"Action": SEND_HEX, "Text": "0x1b 0x7f"}, "Delete previous word", "editing.delete_word"),
    # CSI-u keeps Shift+Enter distinct for OMP's multiline composer; plain Return is untouched.
    ("Editing", RETURN, SHIFT, _escape("[13;2u"), "Insert newline in OMP", "editing.newline"),
    ("Agents", DOWN, CMD | FN, _rpc("bootstrap_jump_agent"), "Jump to the next agent that needs you (waiting, failed, then done)", "agent.jump"),
    ("Agents", ord("b"), CMD, BROADCAST, "Broadcast typing to every pane in the tab (toggle)", "pane.broadcast"),
    ("Help", ord("/"), CMD, _rpc("bootstrap_shortcut_help"), "Show this shortcut list", "help.shortcuts"),
)

# Native capability gaps, exported alongside bindings so the reference needs no duplicate list.
GAPS = {
    "pane.pick": "iTerm2 has no pick-a-pane-by-letter action",
    "pane.swap": "iTerm2 has no swap-with-pane-by-letter action",
    "agent.previous": "the daemon jumps by attention, not position, so there is no previous agent; Cmd+Up stays scroll one line up",
    "space.previous": "iTerm2 has no spaces (workspaces); Cmd+Shift+Up keeps its stock behavior",
    "space.next": "iTerm2 has no spaces (workspaces); Cmd+Shift+Down keeps its stock behavior",
    "review.toggle": "reviewr is a Herdr plugin; iTerm2 has no Herdr panes to host it",
    "pane.inspect": "the agentglass inspector is a Herdr plugin pane; iTerm2 has no Herdr panes to host it, so Cmd+P stays Print",
}

# Stock iTerm2 keys worth listing next to ours.
HELP_ONLY = (
    ("Panes", "⌘W", "Close pane (asks first)", "pane.close"),
    ("iTerm2", "⌘T", "New tab, in the same directory", "tab.new"),
    ("iTerm2", "⌘N", "New window", "window.new"),
    ("iTerm2", "⌘1-9", "Jump to tab 1 to 9", "tab.select"),
    ("iTerm2", "⌘F", "Search the scrollback", "scrollback.search"),
    ("iTerm2", "⌘C ⌘V", "Copy and paste", "clipboard.copy_paste"),
    ("iTerm2", "⌘= ⌘- ⌘0", "Font size bigger, smaller, reset", "font.size"),
    ("iTerm2", "⇧⌘C", "Copy mode (select text with the keyboard)", "selection.copy_mode"),
    ("iTerm2", "⇧⌘O", "Open Quickly (every session and action)", "help.command_palette"),
)

RPC_KEYS = tuple(
    (code, mods, action["Text"], desc)
    for _group, code, mods, action, desc, _id in BINDINGS
    if action["Action"] == INVOKE
)

_KEY_SHOWN = {LEFT: "←", RIGHT: "→", UP: "↑", DOWN: "↓", RETURN: "⏎", DELETE: "⌫"}


def shown_chord(code, mods):
    marks = "".join(mark for bit, mark in ((CTRL, "⌃"), (OPT, "⌥"), (SHIFT, "⇧"), (CMD, "⌘")) if mods & bit)
    return marks + _KEY_SHOWN.get(code, chr(code).upper())


# (group, shown keys, description), grouped in WezTerm's help order.
_GROUPS = ("Panes", "Tabs", "Agents", "Window", "Editing", "Help", "iTerm2")
SHORTCUTS = tuple(
    sorted(
        [(g, shown_chord(code, mods), desc) for g, code, mods, _a, desc, _id in BINDINGS]
        + [(g, keys, desc) for g, keys, desc, _id in HELP_ONLY],
        key=lambda row: _GROUPS.index(row[0]),
    )
)


def binding_records():
    """Export the same records used by the profile and shortcut helper.

    Inherited help entries are declarations, not inspected application defaults.
    """
    rows = []
    for group, code, mods, action, desc, behavior in BINDINGS:
        rows.append({
            "id": behavior, "group": group, "chord": shown_chord(code, mods),
            "description": desc, "status": "configured", "action": dict(action),
            "requires": ["iTerm2 Python runtime and bootstrap daemon"] if action["Action"] == INVOKE else [],
        })
    for group, chord, desc, behavior in HELP_ONLY:
        rows.append({
            "id": behavior, "group": group, "chord": chord, "description": desc,
            "status": "default-unverified", "requires": [],
        })
    rows.extend({"id": behavior, "chord": "", "status": "unsupported", "description": reason, "requires": []}
                for behavior, reason in GAPS.items())
    return rows


def _color(hex_rgb):
    h = hex_rgb.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))
    return {
        "Red Component": r,
        "Green Component": g,
        "Blue Component": b,
        "Alpha Component": 1,
        "Color Space": "sRGB",
    }


def _chord(code, mods):
    return f"0x{code:x}-0x{mods:x}"


def keyboard_map():
    keys = {}
    for _group, code, mods, action, _desc, _id in BINDINGS:
        chord = _chord(code, mods)
        if chord in keys:
            raise ValueError(f"duplicate binding {chord}")
        keys[chord] = dict(action)
    return keys


def profile(mode=None):
    colors = {name: _color(hex_rgb) for name, hex_rgb in COLORS[mode or appearance()].items()}
    return {
        "Name": NAME,
        "Guid": GUID,
        "Normal Font": "JetBrainsMonoNF-Medium 14",
        "Non Ascii Font": "JetBrainsMonoNF-Medium 14",
        "Use Non-ASCII Font": False,
        "ASCII Anti Aliased": True,
        "Non-ASCII Anti Aliased": True,
        "Horizontal Spacing": 1,
        "Vertical Spacing": 1,
        "Columns": 160,
        "Rows": 44,
        "Window Type": 0,
        "Scrollback Lines": 20000,
        "Unlimited Scrollback": False,
        "Transparency": 0,
        "Blur": False,
        "Custom Directory": "Recycle",
        "Working Directory": "",
        # Left Option is Esc+ and right Option types symbols, like WezTerm's Alt defaults.
        "Option Key Sends": 2,
        "Right Option Key Sends": 0,
        "Silence Bell": False,
        "Visual Bell": True,
        "Flashing Bell": False,
        "Mouse Reporting": True,
        "Allow Title Setting": True,
        "Keyboard Map": keyboard_map(),
        "Tags": ["bootstrap"],
        "Badge Text": "",
        "Use Separate Colors for Light and Dark Mode": False,
        **colors,
    }


def dynamic_profiles(mode=None):
    return {"Profiles": [profile(mode)]}


def dynamic_profiles_json(mode=None):
    # Byte for byte what install.sh writes and --check compares, so a toggle never reads as stale.
    return json.dumps(dynamic_profiles(mode), indent=2) + "\n"


# Keep a mention of the done color so a theme change has one place to look.
STATUS_COLORS = KIND_BG
