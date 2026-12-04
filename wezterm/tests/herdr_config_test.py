import importlib.util
import json
import shlex
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.pure
def test_generated_configuration_keeps_native_attention_and_all_macro_bindings():
    spec = importlib.util.spec_from_file_location("herdr_config", ROOT / "herdr/config.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    config = tomllib.loads(module.render())
    # Cmd+Down and Cmd+Up walk the agent sidebar across spaces.
    assert config["keys"]["next_agent"] == ["prefix+N"]
    assert config["keys"]["previous_agent"] == ["prefix+ctrl+p"]
    assert config["keys"]["copy_mode"] == ["prefix+[", "prefix+/"]
    assert config["ui"]["agent_panel_sort"] == "priority"
    # The prompt line is where the eye already sits, so the tab row and its cwd/branch status go bottom.
    assert config["ui"]["tab_bar_position"] == "bottom"
    [status] = config["ui"]["tab_bar_right"]
    assert status["type"] == "command"
    assert status["command"].endswith("tab_status.sh") and Path(status["command"]).is_file()
    assert config["ui"]["tab_bar_right_separator"] == " · "
    commands = {entry["key"]: entry for entry in config["keys"]["command"]}
    # Herdr runs these through a login shell, so the interpreter is the tooling one, never PATH's python3.
    interpreter = shlex.quote(module.tooling_python())
    for binding in json.loads((ROOT.parent / "herdr/bindings.json").read_text()):
        if "macro" in binding:
            command = commands["prefix+" + binding["key"]]
            assert command["type"] == ("popup" if binding.get("popup") else "shell")
            assert binding["macro"][0] in command["command"]
            assert command["command"].startswith(interpreter + " "), command["command"]
            assert "python3 " not in command["command"].replace(interpreter, "")
    assert (commands["prefix+B"]["width"], commands["prefix+B"]["height"]) == ("100%", 8)
    assert (commands["prefix+P"]["width"], commands["prefix+P"]["height"]) == ("80%", "70%")
    # Cmd+Shift+Up/Down arrive as prefix+( and ); the original ctrl chords stay for typed use.
    assert config["keys"]["previous_workspace"] == ["prefix+ctrl+[", "prefix+("]
    assert config["keys"]["next_workspace"] == ["prefix+ctrl+]", "prefix+)"]
    assert config["keys"]["switch_tab"] == ""
    assert config["keys"]["detach"] == "prefix+q"
    # A macro, not type = "plugin_action": Herdr ignores that key silently when the plugin is missing.
    assert commands["prefix+r"]["type"] == "shell" and commands["prefix+r"]["command"].endswith(" review")


@pytest.mark.pure
def test_reviewr_theme_is_the_herdr_theme_for_each_appearance():
    spec = importlib.util.spec_from_file_location("herdr_config", ROOT / "herdr/config.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for mode in ("dark", "light"):
        herdr = tomllib.loads(module.render(mode))["theme"]["name"]
        # Agents commit every turn, so the uncommitted scope is usually empty; branch shows the work.
        assert tomllib.loads(module.reviewr(mode)) == {"theme": herdr, "default_scope": "branch"}
    with pytest.raises(ValueError):
        module.reviewr("invalid")


@pytest.mark.pure
def test_generated_theme_follows_shared_manual_appearance_not_host_os_detection():
    spec = importlib.util.spec_from_file_location("herdr_config", ROOT / "herdr/config.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    dark = tomllib.loads(module.render("dark"))["theme"]
    light = tomllib.loads(module.render("light"))["theme"]
    assert dark["name"] == "catppuccin"
    assert light["name"] == "catppuccin-latte"
    assert dark["auto_switch"] is False and light["auto_switch"] is False
    palette = json.loads((ROOT.parent / "theme/palette.json").read_text())
    assert light["custom"]["green"] == palette["latte_ink"]["green"]
    assert dark["custom"]["green"] == palette["catppuccin_mocha"]["green"]
    assert dark["custom"]["text"] == palette["catppuccin_mocha"]["text"]
    assert light["custom"]["text"] == palette["catppuccin_latte"]["text"]
    with pytest.raises(ValueError):
        module.render("invalid")


@pytest.mark.pure
def test_active_pane_stands_out_against_dimmed_inactive_borders():
    # Herdr draws 1-cell borders with no width or dim setting, so contrast must come from colour.
    spec = importlib.util.spec_from_file_location("herdr_config", ROOT / "herdr/config.py")
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    palette = json.loads((ROOT.parent / "theme/palette.json").read_text())
    dark, light = (tomllib.loads(module.render(mode)) for mode in ("dark", "light"))
    assert dark["ui"]["accent"] == palette["catppuccin_mocha"]["sky"]
    # Latte ink-sky teal reads as the same mid-tone as inactive surface1 borders on the paper
    # background; light uses the backups' shared "active" blue instead.
    assert light["ui"]["accent"] == palette["catppuccin_latte"]["blue"]
    assert dark["theme"]["custom"]["surface1"] == palette["catppuccin_mocha"]["mantle"]
    # Light keeps Latte's true surface1 so inactive tabs and borders stay readable on the bar.
    assert light["theme"]["custom"]["surface1"] == palette["catppuccin_latte"]["surface1"]
    # The current space and focused agent rows in the sidebar need the same visible focus.
    assert dark["theme"]["custom"]["active_row_bg"] == palette["catppuccin_mocha"]["surface1"]
    assert light["theme"]["custom"]["active_row_bg"] == palette["catppuccin_latte"]["surface1"]
    for rendered, table in ((dark, "catppuccin_mocha"), (light, "catppuccin_latte")):
        rows = rendered["ui"]["sidebar"]["agents"]["rows"]
        assert rows[:3] == [
            ["state_icon", "machine", "workspace", "tab"],
            ["agent"],
            [{"token": "$worktree", "fg": palette[table]["mauve"]}],
        ]
