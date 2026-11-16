import json
import shlex
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORE = ROOT.parents[1] / "herdr"  # herdr/: the shared core this adapter renders a config for
sys.path.insert(0, str(ROOT.parents[1] / "lib"))
from python_runtime import tooling_python  # noqa: E402

KEYS = """
prefix help settings new_workspace new_worktree open_worktree remove_worktree rename_workspace close_workspace
workspace_picker goto navigate_workspace_up navigate_workspace_down navigate_pane_left navigate_pane_down
navigate_pane_up navigate_pane_right detach reload_config open_notification_target previous_workspace next_workspace
previous_agent next_agent focus_agent new_tab rename_tab previous_tab next_tab move_tab_previous move_tab_next
switch_tab switch_workspace close_tab rename_pane edit_scrollback clear_pane copy_mode focus_pane_left focus_pane_down
focus_pane_up focus_pane_right swap_pane_left swap_pane_down swap_pane_up swap_pane_right cycle_pane_next
cycle_pane_previous last_pane split_vertical split_horizontal close_pane zoom resize_mode resize_pane_left
resize_pane_down resize_pane_up resize_pane_right toggle_sidebar
""".split()
# reviewr ships the same names, so its pane and Herdr share one palette per appearance.
THEMES = {"dark": "catppuccin", "light": "catppuccin-latte"}


def reviewr(mode="dark"):
    if mode not in THEMES:
        raise ValueError("invalid appearance")
    return f"theme = {json.dumps(THEMES[mode])}\ndefault_scope = \"branch\"\n"


def render(mode="dark", home=None):
    """The config for `home`, the account Herdr runs as; its tooling interpreter lives there."""
    if mode not in THEMES:
        raise ValueError("invalid appearance")
    keys: dict[str, str | list[str]] = dict.fromkeys(KEYS, "")
    keys.update(prefix="ctrl+b", help="prefix+?", settings="prefix+s", detach="prefix+q",
                reload_config="prefix+ctrl+r", open_notification_target="prefix+a",
                focus_agent="prefix+alt+1..9", toggle_sidebar="prefix+space",
                new_workspace="prefix+w", previous_workspace="prefix+ctrl+[", next_workspace="prefix+ctrl+]")
    bindings = json.loads((CORE / "bindings.json").read_text())
    commands = []
    for binding in bindings:
        chord = "prefix+" + binding["key"]
        if "native" in binding:
            name = binding["native"]
            current = keys[name]
            chords = current if isinstance(current, list) else [current] if current else []
            chords.append(chord)
            keys[name] = chords
        else:
            popup = binding.get("popup") and (binding.get("width", "80%"), binding.get("height", "70%"))
            commands.append((chord, binding["macro"], popup))
    lines = [
        "onboarding = false", "[keys]",
        *(f"{key} = {json.dumps(value)}" for key, value in keys.items()),
    ]
    for chord, args, popup in commands:
        # Herdr runs this through a login shell, whose python3 is Apple's 3.9 (BOM.md, Python).
        command = shlex.join([tooling_python(home=home), str(ROOT / "macros.py"), *args])
        lines.extend(["[[keys.command]]", f"key = {json.dumps(chord)}",
                      f'type = "{ "popup" if popup else "shell" }"',
                      f"command = {json.dumps(command)}",
                      f"description = {json.dumps('Dotfiles: ' + ' '.join(args))}"])
        if popup:
            lines.extend([f"width = {json.dumps(popup[0])}", f"height = {json.dumps(popup[1])}"])
    palette = json.loads((ROOT.parents[1] / "theme/palette.json").read_text())
    colors = dict(palette["catppuccin_latte" if mode == "light" else "catppuccin_mocha"])
    if mode == "light":
        colors.update(palette["latte_ink"])
    # Borders are one cell wide with no dim setting: a bright accent against inactive borders in
    # mantle, the palette colour nearest the pane background, is the only way to mark the active pane.
    # Latte skips the swap: surface1-as-mantle would wash the tab row and borders into the light bar.
    # Light accents with blue, not ink-sky: a teal border next to a surface1 one reads as the same
    # mid-tone on the paper background, and Latte blue is the "active" colour the backups already use.
    colors["active_row_bg"] = colors["surface1"]
    if mode != "light":
        colors["surface1"] = colors["mantle"]
    accent = colors["blue"] if mode == "light" else colors["sky"]
    lines.extend([
        "[ui]", f"accent = {json.dumps(accent)}", 'agent_panel_sort = "priority"', 'tab_bar_position = "bottom"',
        # Runs on the Herdr server with the focused pane's context; tab_status.sh prints "cwd · branch".
        'tab_bar_right = [{ type = "command", command = ' + json.dumps(str(CORE / "tab_status.sh")) +
        ', interval_seconds = 2, timeout_seconds = 2 }]',
        'tab_bar_right_separator = " · "',
        'window_title = "{workspace} - Herdr"', "show_agent_labels_on_pane_borders = true",
        # $worktree comes from herdr/herdr_worktree.py; Herdr hides the row while it is unset.
        "[ui.sidebar.agents]", 'rows = [["state_icon", "machine", "workspace", "tab"], ["agent"], '
        f'[{{ token = "$worktree", fg = {json.dumps(colors["mauve"])} }}]]',
        "[ui.toast]", 'delivery = "terminal"',
        "[advanced]", "scrollback_limit_bytes = 64000000",
        "[theme]", f"name = {json.dumps(THEMES[mode])}",
        "auto_switch = false",
    ])
    tokens = ("active_row_bg", "blue", "green", "mauve", "overlay0", "overlay1", "peach", "red", "subtext0",
              "surface0", "surface1", "teal", "text", "yellow")
    lines.extend(["[theme.custom]", *(f"{key} = {json.dumps(colors[key])}" for key in tokens if key in colors)])
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(render(), end="")
