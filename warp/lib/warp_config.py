"""Warp settings, theme and key bindings for bootstrap, and the merge into Warp's own files.

Warp keeps your choices and its own state in the same files, so bootstrap owns keys, not files:
the SETTINGS keys in settings.toml and the BINDINGS/UNBIND actions in keybindings.yaml. Everything
else in those files stays as Warp or you wrote it. warp/install.sh is the entry point.
Usage: warp_config.py theme | settings FILE | keybindings FILE | check-settings FILE | check-keybindings FILE
"""
import json
import re
import sys
import tomllib

THEME_FILE = "bootstrap.yaml"  # relative to ~/.warp/themes
THEME_NAME = "Bootstrap Catppuccin Mocha"

# Catppuccin Mocha, the same values as MOCHA in iterm2/lib/iterm_profile.py, except the background:
# Warp's block chrome sits on top of it, so it uses Mocha's mantle (one step darker than base).
# Accent is Mocha surface1, not blue: Warp paints the Ctrl+Tab switcher's selected row with it,
# and a blue row swallows the blue prompt text.
PALETTE = {
    "accent": "#45475A",
    "cursor": "#F5E0DC",
    "background": "#181825",
    "foreground": "#CDD6F4",
    "normal": {
        "black": "#45475A", "red": "#F38BA8", "green": "#A6E3A1", "yellow": "#F9E2AF",
        "blue": "#89B4FA", "magenta": "#F5C2E7", "cyan": "#94E2D5", "white": "#BAC2DE",
    },
    "bright": {
        "black": "#585B70", "red": "#F38BA8", "green": "#A6E3A1", "yellow": "#F9E2AF",
        "blue": "#89B4FA", "magenta": "#F5C2E7", "cyan": "#94E2D5", "white": "#A6ADC8",
    },
}

# (table, key, value). Only these keys are written; Warp's reset-to-default removes a key, and
# the next install puts it back.
SETTINGS = (
    ("appearance.themes", "system_theme", False),
    # Warp falls back to its Dark theme unless name and path both match the theme file exactly.
    ("appearance.themes", "theme", {"custom": {"name": THEME_NAME, "path": THEME_FILE}}),
    # The family name; iTerm2's PostScript name (JetBrainsMonoNF-Medium) does not match.
    ("appearance.text", "font_name", "JetBrainsMono Nerd Font"),
    ("appearance.text", "font_size", 14.0),
    ("appearance.text", "font_weight", "medium"),
    ("appearance.window", "open_windows_at_custom_size", True),
    ("appearance.window", "new_windows_num_columns", 160),
    ("appearance.window", "new_windows_num_rows", 44),
    # On/off only: Warp has no dim amount, so this is its one fixed strength.
    ("appearance.panes", "should_dim_inactive_panes", True),
    # Left Option is Meta (word keys, Esc+ in full-screen apps); right Option still types symbols.
    ("terminal.input", "extra_meta_keys", {"left_alt": True, "right_alt": False}),
    # Starship draws the prompt, as in the other terminals.
    ("terminal.input", "honor_ps1", True),
    ("terminal", "osc52_clipboard_access", "write_only"),
    # A terminal first: new sessions open a shell, not an agent conversation.
    ("general", "default_session_mode", "terminal"),
    # Warp's own agent hooks (Claude Code, Codex, Gemini) raise these; they stand in for the
    # waiting/done flags the other terminals get from wezterm-notify. Sound and the rest stay yours.
    ("notifications.preferences", "mode", "enabled"),
    ("notifications.preferences", "is_needs_attention_enabled", True),
    ("notifications.preferences", "is_agent_task_completed_enabled", True),
    ("agents.warp_agent.other", "show_agent_notifications", True),
    ("appearance.tabs", "show_indicators_button", True),
    # Ctrl+Tab walks the tab bar in order, like the other terminals. The two cycle_most_recent_*
    # values open a switcher popup instead.
    ("keys", "ctrl_tab_behavior_setting", "activate_prev_next_tab"),
    ("privacy", "telemetry_enabled", False),
    ("privacy", "crash_reporting_enabled", False),
    ("agents", "cloud_conversation_storage_enabled", False),
)

# Keys Warp does not already give the shared behavior. Triggers use Warp's own spelling.
# (group, behavior id, Warp action, trigger, description)
BINDINGS = (
    ("Tabs", "tab.previous", "workspace:activate_prev_tab", "cmd-left", "Previous tab"),
    ("Tabs", "tab.next", "workspace:activate_next_tab", "cmd-right", "Next tab"),
    ("Tabs", "tab.move_left", "workspace:move_tab_left", "shift-cmd-left", "Move tab left"),
    ("Tabs", "tab.move_right", "workspace:move_tab_right", "shift-cmd-right", "Move tab right"),
    ("Tabs", "tab.rename", "workspace:rename_active_tab", "shift-cmd-L", "Rename tab"),
    ("Tabs", "tab.close", "workspace:close_active_tab", "shift-cmd-W", "Close tab"),
    ("Agents", "pane.broadcast", "workspace:toggle_sync_terminal_inputs_in_tab", "cmd-b",
     "Broadcast typing to every pane in the tab (toggle)"),
    # A picker, not a jump: Warp's panel lists every CLI agent session with its state.
    ("Agents", "agent.jump", "workspace:toggle_agent_management_view", "shift-cmd-A",
     "Agent panel: every Claude Code, Codex or Gemini session and whether it is blocked (toggle)"),
)

# Warp's priority treats input-editor actions as stronger than workspace bindings. The tab keys
# collide with editor selection and the long-running-command cursor actions, so disable those.
UNBIND = {
    "editor_view:home": "Cmd+Left is previous tab; Ctrl+A still goes to line start",
    "editor_view:end": "Cmd+Right is next tab; Ctrl+E still goes to line end",
    "editor_view:select_to_line_start": "Cmd+Shift+Left is the input editor's tab-move key",
    "editor_view:select_to_line_end": "Cmd+Shift+Right is the input editor's tab-move key",
    "terminal:executing_command_move_cursor_home": "Cmd+Left switches tabs while a command runs",
    "terminal:executing_command_move_cursor_end": "Cmd+Right switches tabs while a command runs",
    "workspace:close_window": "Cmd+Shift+W closes the tab",
    "terminal:bookmark_selected_block": "Cmd+B broadcasts",
    "workspace:toggle_vertical_tabs_panel": "Cmd+B broadcasts",
}

# Warp's own keys that already match the other terminals, listed so the reference covers them.
# (group, behavior id, shown chord, description)
DEFAULTS = (
    ("Panes", "pane.split_right", "⌘D", "Split side by side"),
    ("Panes", "pane.split_down", "⇧⌘D", "Split stacked"),
    ("Panes", "pane.previous", "⌘[", "Previous pane"),
    ("Panes", "pane.next", "⌘]", "Next pane"),
    ("Panes", "pane.focus_left", "⌥⌘←", "Focus pane to the left"),
    ("Panes", "pane.focus_right", "⌥⌘→", "Focus pane to the right"),
    ("Panes", "pane.focus_up", "⌥⌘↑", "Focus pane above"),
    ("Panes", "pane.focus_down", "⌥⌘↓", "Focus pane below"),
    ("Panes", "pane.resize_left", "⌃⌘←", "Move pane divider left"),
    ("Panes", "pane.resize_right", "⌃⌘→", "Move pane divider right"),
    ("Panes", "pane.resize_up", "⌃⌘↑", "Move pane divider up"),
    ("Panes", "pane.resize_down", "⌃⌘↓", "Move pane divider down"),
    ("Panes", "pane.zoom", "⇧⌘⏎", "Maximize pane (toggle)"),
    ("Panes", "pane.close", "⌘W", "Close pane"),
    ("Window", "window.fullscreen", "⌃⌘F", "Toggle fullscreen (macOS menu key; Warp's input owns ⌘⏎)"),
    ("Window", "scrollback.clear", "⌘K", "Clear blocks"),
    ("Editing", "editing.delete_line_start", "⌘⌫", "Delete to line start in Warp's input; full-screen apps get no ^U"),
    ("Editing", "editing.word_back", "⌥←", "Word back in Warp's input; full-screen apps get CSI 1;3D, not ESC b"),
    ("Editing", "editing.word_forward", "⌥→", "Word forward in Warp's input; full-screen apps get CSI 1;3C, not ESC f"),
    ("Editing", "editing.delete_word", "⌥⌫", "Delete previous word; full-screen apps get ESC DEL"),
    ("Editing", "editing.newline", "⇧⏎",
     "Newline in Warp's input; full-screen apps get CSI 13;2u only once they enable the kitty keyboard protocol"),
    ("Help", "help.shortcuts", "⌘/", "Warp's keyboard shortcuts panel (Warp's action names)"),
    ("Help", "help.command_palette", "⌘P", "Command palette (every action)"),
    ("Warp", "tab.new", "⌘T", "New tab, in the same directory"),
    ("Warp", "window.new", "⌘N", "New window"),
    ("Warp", "tab.select", "⌘1-9", "Jump to tab 1 to 8; ⌘9 is the last tab"),
    ("Warp", "scrollback.search", "⌘F", "Find"),
    ("Warp", "clipboard.copy_paste", "⌘C ⌘V", "Copy and paste"),
    ("Warp", "font.size", "⌘= ⌘- ⌘0", "Zoom the whole window bigger, smaller, reset"),
)

# Warp Control (warpctrl, Settings > Scripting) can split panes and stage input, but it is a
# server-side feature flag per account and no key binding can run it, so nothing here relies on it.
GAPS = {
    "pane.clone_right": "no key can run a program in a new pane; warpctrl could from the shell, feature-flagged",
    "pane.clone_down": "no key can run a program in a new pane; warpctrl could from the shell, feature-flagged",
    "pane.fan_out": "no key splits into a grid; tab configs open fixed layouts only",
    "pane.pick": "no pick-a-pane-by-letter action",
    "pane.swap": "no swap-panes action",
    "pane.to_tab": "panes move between tabs only by dragging",
    "pane.to_window": "panes move to a new window only by dragging",
    "scrollback.save_handoff": "no action saves output to a file; Copy Command Output (⌥⇧⌘C) copies one block",
    "selection.copy_mode": "no keyboard selection over output",
    "selection.quick_select": "no hint mode; double-click smart-selects paths and URLs",
    "window.appearance": "no built-in action flips between two themes; Warp stays on the Mocha theme",
    "space.previous": "no spaces (workspaces) inside a window; ⌘↑ keeps Warp's own default",
    "space.next": "no spaces (workspaces) inside a window; ⌘↓ keeps Warp's own default",
    "browser.open": "terminal-browser is bound Herdr-first; no key can run a program in a new pane, and it is untried in Warp",
    "review.toggle": "reviewr is a Herdr plugin; Warp has no Herdr panes to host it",
}

_GLYPHS = {"ctrl": "⌃", "alt": "⌥", "shift": "⇧", "cmd": "⌘"}
_KEYS = {"left": "←", "right": "→", "up": "↑", "down": "↓", "enter": "⏎", "backspace": "⌫"}


def shown_chord(trigger):
    *mods, key = trigger.split("-")
    return "".join(_GLYPHS[m] for m in ("ctrl", "alt", "shift", "cmd") if m in mods) + _KEYS.get(key, key.upper())


def binding_records():
    """Records for tools/terminal_bindings.py, from the same tables the installer writes."""
    rows = [{"id": behavior, "group": group, "chord": shown_chord(trigger), "description": desc,
             "status": "configured", "action": {action: trigger}, "requires": []}
            for group, behavior, action, trigger, desc in BINDINGS]
    rows += [{"id": behavior, "group": group, "chord": chord, "description": desc,
              "status": "default-unverified", "requires": []}
             for group, behavior, chord, desc in DEFAULTS]
    rows += [{"id": behavior, "chord": "", "status": "unsupported", "description": reason, "requires": []}
             for behavior, reason in GAPS.items()]
    return rows


def keybindings():
    managed = {action: trigger for _group, _behavior, action, trigger, _desc in BINDINGS}
    managed.update(dict.fromkeys(UNBIND, "none"))
    return managed


def theme_yaml():
    lines = ["# Written by bootstrap warp/install.sh from warp/lib/warp_config.py; rerun it instead of editing.",
             f"name: {THEME_NAME}", "details: darker"]
    lines += [f"{key}: '{PALETTE[key]}'" for key in ("accent", "cursor", "background", "foreground")]
    lines.append("terminal_colors:")
    for shade in ("normal", "bright"):
        lines.append(f"  {shade}:")
        lines += [f"    {name}: '{color}'" for name, color in PALETTE[shade].items()]
    return "\n".join(lines) + "\n"


# --- settings.toml ---------------------------------------------------------------------------

def _same(a, b):
    # tomllib reads 14 and 14.0 as int and float; Warp's schema tells them apart, so do we.
    if type(a) is not type(b):
        return False
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list):
        return len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b, strict=True))
    return a == b


def _lookup(doc, table, key):
    node = doc
    for part in table.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node.get(key) if isinstance(node, dict) else None


def _literal(value):
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {_literal(v)}" for k, v in value.items()) + " }"
    raise TypeError(f"no TOML literal for {value!r}")


_HEADER = re.compile(r"\[\s*([A-Za-z0-9_-]+(?:\s*\.\s*[A-Za-z0-9_-]+)*)\s*\]\s*(?:#.*)?")
_KEY = re.compile(r"([A-Za-z0-9_-]+)\s*=")


def _span(lines, start):
    # A value can run over several lines (Warp writes long arrays that way); it ends at the first
    # line that makes the statement parse on its own.
    for end in range(start, min(len(lines), start + 500)):
        try:
            tomllib.loads("\n".join(lines[start:end + 1]))
            return end
        except tomllib.TOMLDecodeError:
            continue
    raise ValueError(f"settings.toml line {start + 1}: cannot find the end of this value")


def _sections(lines):
    """Map each standard table to its header line, its last line and the span of each plain key."""
    sections = {"": {"header": None, "last": -1, "keys": {}}}
    current = ""
    i = 0
    while i < len(lines):
        text = lines[i].strip()
        if not text or text.startswith("#"):
            i += 1
            continue
        if text.startswith("[["):
            current = None  # array of tables: never managed, only skipped
            i += 1
            continue
        header = _HEADER.fullmatch(text)
        if header:
            current = ".".join(part.strip() for part in header.group(1).split("."))
            sections[current] = {"header": i, "last": i, "keys": {}}
            i += 1
            continue
        end = _span(lines, i)
        key = _KEY.match(text)
        if current is not None:
            if key:
                sections[current]["keys"][key.group(1)] = (i, end)
            sections[current]["last"] = end
        i = end + 1
    return sections


def patch_settings(text):
    """Return settings.toml text with every SETTINGS key set, everything else untouched.

    Edits lines in place so Warp's layout and your comments survive, then re-parses and refuses
    any result that is not exactly the old document plus the managed values.
    """
    doc = tomllib.loads(text)
    pending = [(t, k, v) for t, k, v in SETTINGS if not _same(_lookup(doc, t, k), v)]
    if not pending:
        return text
    lines = text.splitlines()
    for table, key, value in pending:
        sections = _sections(lines)
        statement = f"{key} = {_literal(value)}"
        section = sections.get(table)
        if section and key in section["keys"]:
            start, end = section["keys"][key]
            indent = lines[start][: len(lines[start]) - len(lines[start].lstrip())]
            lines[start:end + 1] = [indent + statement]
        elif (child := sections.get(f"{table}.{key}")) and child["header"] is not None:
            # Warp writes dict settings as a child table because it gives them no max_table_depth.
            # Move that table's setting back into its parent, even if other tables follow it.
            start, end = child["header"], child["last"]
            comments = [line for line in lines[start + 1:end + 1]
                        if not line.strip() or line.lstrip().startswith("#")]
            lines[start:end + 1] = []
            sections = _sections(lines)
            section = sections.get(table)
            if section:
                lines[section["last"] + 1:section["last"] + 1] = comments + [statement]
            else:
                while lines and not lines[-1].strip():
                    lines.pop()
                lines += ([""] if lines else []) + [f"[{table}]", *comments, statement]
        elif section:
            lines.insert(section["last"] + 1, statement)
        else:
            while lines and not lines[-1].strip():
                lines.pop()
            lines += ([""] if lines else []) + [f"[{table}]", statement]
    patched = "\n".join(lines) + "\n"
    expected = tomllib.loads(text)
    for table, key, value in SETTINGS:
        node = expected
        for part in table.split("."):
            node = node.setdefault(part, {})
        node[key] = value
    try:
        result = tomllib.loads(patched)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"settings.toml has a layout this installer cannot patch ({exc}); set the keys by hand") from exc
    if not _same(result, expected):
        raise ValueError("settings.toml has a layout this installer cannot patch; set the keys by hand")
    return patched


def settings_report(text):
    doc = tomllib.loads(text)
    for table, key, value in SETTINGS:
        have = _lookup(doc, table, key)
        if _same(have, value):
            yield True, f"setting {table}.{key} = {_literal(value)}"
        else:
            shown = "unset" if have is None else _literal(have) if not isinstance(have, list) else repr(have)
            yield False, f"setting {table}.{key} is {shown}, want {_literal(value)}"


# --- keybindings.yaml ------------------------------------------------------------------------

# Warp writes this file as a flat map of strings (serde_yaml): `action: trigger`, quoted when needed.
_PAIR = re.compile(r"""(?P<key>"(?:[^"\\]|\\.)*"|'(?:[^']|'')*'|[^\s'"#][^\s]*?)\s*:\s+(?P<value>.+?)\s*""")
_PLAIN_START = re.compile(r"""[^\s\[\]{}&*!|>'"%@`#,]""")


def _scalar(token):
    if token.startswith('"'):
        return json.loads(token)
    if token.startswith("'"):
        return token[1:-1].replace("''", "'")
    if not _PLAIN_START.match(token) or " #" in token:
        raise ValueError(f"unsupported YAML value {token!r}")
    return token


def parse_keybindings(text):
    """Parse Warp's keybindings.yaml; anything but a flat string map is refused, never guessed at."""
    bindings = {}
    for number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or stripped in ("---", "{}"):
            continue
        pair = _PAIR.fullmatch(stripped)
        if not pair or line[0].isspace():
            raise ValueError(f"keybindings.yaml line {number} is not a flat `action: keys` entry")
        bindings[_scalar(pair.group("key"))] = _scalar(pair.group("value"))
    return bindings


def merge_keybindings(text):
    current = parse_keybindings(text)
    managed = keybindings()
    if all(current.get(action) == trigger for action, trigger in managed.items()):
        return text
    merged = {**current, **managed}
    lines = ["# Bootstrap sets the actions in warp/lib/warp_config.py; Warp rewrites this file when you",
             "# edit shortcuts in Settings, and reads it only at launch."]
    lines += [f"{json.dumps(action)}: {json.dumps(trigger)}" for action, trigger in sorted(merged.items())]
    return "\n".join(lines) + "\n"


def keybindings_report(text):
    current = parse_keybindings(text)
    for action, trigger in keybindings().items():
        have = current.get(action)
        if have == trigger:
            yield True, f"key {action}: {trigger}"
        else:
            yield False, f"key {action} is {have or 'unset'}, want {trigger}"


def _read(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return handle.read()
    except FileNotFoundError:
        return ""


def main(argv):
    mode, *rest = argv or [""]
    try:
        if mode == "theme":
            sys.stdout.write(theme_yaml())
        elif mode == "settings":
            sys.stdout.write(patch_settings(_read(rest[0])))
        elif mode == "keybindings":
            sys.stdout.write(merge_keybindings(_read(rest[0])))
        elif mode in ("check-settings", "check-keybindings"):
            report = settings_report if mode == "check-settings" else keybindings_report
            bad = 0
            for ok, message in report(_read(rest[0])):
                print("ok" if ok else "FAIL", message, sep="\t")
                bad |= not ok
            return bad
        else:
            print(__doc__.strip().splitlines()[-1], file=sys.stderr)
            return 2
    except (ValueError, tomllib.TOMLDecodeError) as exc:
        print(f"warp: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
