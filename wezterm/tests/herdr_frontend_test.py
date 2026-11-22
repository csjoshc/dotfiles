import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import pytest
from wezterm_support import NO_WATCH, WEZ, WEZTERM, show_keys


@unittest.skipUnless(Path(WEZTERM).exists() or shutil.which("wezterm"), "WezTerm not installed")
class HerdrFrontendTests(unittest.TestCase):
    def inspect(self, body):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            (config / "wezterm.lua").write_text(f"""
local wezterm = require("wezterm")
wezterm.config_dir = {json.dumps(WEZ.as_posix())}
package.path = wezterm.config_dir .. "/lib/?.lua;" .. package.path
{body}
return {{}}
""")
            env = {key: value for key, value in os.environ.items() if not key.startswith("WEZTERM_")}
            env.update(HOME=directory, XDG_CONFIG_HOME=str(config / "config"),
                       XDG_STATE_HOME=str(config / "state"), WEZTERM_FRONTEND="herdr")
            result = subprocess.run(
                [WEZTERM, "--config-file", str(config / "wezterm.lua"), *NO_WATCH, "show-keys"],
                env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=15,
            )
            return result.stdout + result.stderr

    def test_reload_tells_herdr_the_host_colour_scheme_changed(self):
        # WezTerm sends no DEC 2031 report, so Herdr would keep answering OSC 10/11 with old colours.
        for triple in ("aarch64-apple-darwin", "x86_64-pc-windows-msvc"):
            for mode, report in (("light", "2"), ("dark", "1")):
                with self.subTest(triple=triple, mode=mode):
                    output = self.inspect(f"""
local platform = require("platform")
for key, value in pairs(platform.detect({json.dumps(triple)})) do platform[key] = value end
require("look").mode = function() return {json.dumps(mode)} end
local handlers = {{}}
wezterm.on = function(name, handler) handlers[name] = handler end
wezterm.background_child_process = function() end
require("herdr_frontend").apply({{ keys = {{}}, set_environment_variables = {{ WSLENV = "" }} }})
local sent = {{}}
local pane = {{}}
local window = {{ active_pane = function() return pane end,
  perform_action = function(_, action, target) assert(target == pane); sent[#sent + 1] = action end }}
handlers["window-config-reloaded"](window, pane)
print("REPORT:" .. #sent .. ":" .. tostring(sent[1] and sent[1].SendString):gsub("\\27", "ESC"))
""")
                    self.assertIn(f"REPORT:1:ESC[?997;{report}n", output)

    def test_reload_keeps_the_backend_of_a_pre_herdr_gui(self):
        for legacy, selected in (("true", "tmux"), ("false", "native")):
            with self.subTest(selected=selected):
                output = self.inspect(f"""
if wezterm.GLOBAL.dotfiles_frontend == nil then wezterm.GLOBAL.tmux_frontend = {legacy} end
local config = dofile(wezterm.config_dir .. "/wezterm.lua")
print("EXISTING-GUI:" .. require("frontend").selected())
print("HERDR-LAUNCH:" .. tostring(table.concat(config.default_prog or {{}}, " "):find("/herdr/", 1, true) ~= nil))
""")
                observed = "\n".join(line for line in output.splitlines()
                                     if "EXISTING-GUI:" in line or "HERDR-LAUNCH:" in line)
                self.assertIn("EXISTING-GUI:" + selected, observed)
                self.assertIn("HERDR-LAUNCH:false", observed)

    def test_empty_environment_override_uses_the_platform_default(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            (config / "wezterm.lua").write_text(f"""
package.path = {json.dumps(WEZ.as_posix() + "/lib/?.lua;")} .. package.path
local platform = require("platform")
platform.is_mac, platform.is_windows = true, false
print("SELECTED:" .. require("frontend").selected())
return {{}}
""")
            env = {**os.environ, "WEZTERM_FRONTEND": "", "HOME": directory,
                   "XDG_CONFIG_HOME": str(config / "config"), "XDG_STATE_HOME": str(config / "state")}
            result = subprocess.run(
                [WEZTERM, "--config-file", str(config / "wezterm.lua"), *NO_WATCH, "show-keys"],
                env=env, capture_output=True, encoding="utf-8", errors="replace", timeout=15,
            )
            self.assertIn("SELECTED:herdr", result.stdout + result.stderr)

    def test_titlebar_strip_shows_the_client_pane_title(self):
        # The drawn titlebar renders no title itself; the bar's right status carries it.
        for title, expected in (("notes - Herdr", "notes - Herdr"), ("", "default")):
            with self.subTest(title=title):
                output = self.inspect(f"""
local handlers = {{}}
wezterm.on = function(name, handler)
  handlers[name] = handlers[name] or {{}}
  table.insert(handlers[name], handler)
end
local platform = require("platform")
for key, value in pairs(platform.detect("aarch64-apple-darwin")) do platform[key] = value end
require("herdr_frontend").apply({{ keys = {{}}, set_environment_variables = {{ WSLENV = "" }} }})
local status
local pane = {{ get_title = function() return {json.dumps(title)} end }}
local window = {{
  active_pane = function() return pane end,
  active_workspace = function() return "default" end,
  set_right_status = function(_, text) status = text end,
  perform_action = function() end,
  window_id = function() return 1 end,
  maximize = function() end,
}}
for _, handler in ipairs(handlers["update-status"]) do pcall(handler, window) end
print("STATUS-RAW:" .. tostring(status))
print("STATUS:" .. tostring(status):gsub("\\27.-\\109", ""))
""")
                self.assertIn(f"STATUS: {expected} ", output)
                # Mocha sky #89dceb: Herdr's ui.accent, not the pill blue.
                self.assertIn("38:2::137:220:235", output)

    def test_windows_herdr_environment_survives_wsl_configuration(self):
        output = self.inspect("""
local platform = require("platform")
for key, value in pairs(platform.detect("x86_64-pc-windows-msvc")) do platform[key] = value end
local getenv = os.getenv
os.getenv = function(name)
  if name == "WSLENV" then return "KEEP:WEZTERM_UNIX_SOCKET/p" end
  return getenv(name)
end
wezterm.run_child_process = function() error("config evaluation started a process") end
wezterm.background_child_process = function() error("config evaluation started a process") end
local config = {}
require("herdr_frontend").apply(config)
assert(config.set_environment_variables.DOTFILES_HERDR_HOST == "wezterm", "WSL erased host")
assert(config.default_domain:match("^WSL:"))
assert(not config.set_environment_variables.WSLENV:find("WEZTERM_UNIX_SOCKET", 1, true))
assert(config.set_environment_variables.WSLENV:find("KEEP", 1, true))
print("WINDOWS-HERDR:ok")
""")
        self.assertIn("WINDOWS-HERDR:ok", output)

    def test_headless_configuration_has_no_gui_capture_or_launch(self):
        for triple in ("aarch64-apple-darwin", "x86_64-pc-windows-msvc"):
            with self.subTest(triple=triple):
                output = self.inspect(f"""
local platform = require("platform")
for key, value in pairs(platform.detect({json.dumps(triple)})) do platform[key] = value end
local handlers = {{}}
wezterm.on = function(name, handler) handlers[name] = handler end
wezterm.run_child_process = function() error("headless config must not probe a GUI") end
wezterm.background_child_process = function() error("headless config must not start anything") end
wezterm.reload_configuration = function() error("headless config must not reload itself") end
wezterm.mux.spawn_window = function() error("headless config must not spawn a window") end
local config = {{}}
require("herdr_frontend").apply(config)
assert(handlers["gui-startup"] == nil, "socket capture must be retired")
assert(config.set_environment_variables.DOTFILES_HERDR_HOST == "wezterm")
print("HEADLESS-HERDR:ok")
""")
                self.assertIn("HEADLESS-HERDR:ok", output)

    def test_explicit_herdr_routes_splits_to_the_inner_multiplexer(self):
        output = show_keys(WEZ, "herdr")
        self.assertIn(r'SendString("\u{2}v")', output)
        self.assertNotIn("SplitHorizontal", output)
        self.assertNotIn("SplitVertical", output)

    @pytest.mark.slow
    def test_default_and_persistent_backup_selection(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "wezterm"
            config.mkdir()
            shutil.copytree(WEZ.parent / "herdr", config.parent / "herdr")
            for name in ("wezterm.lua", "lib", "tmux", "herdr"):
                source = WEZ / name
                if source.is_dir():
                    shutil.copytree(source, config / name)
                else:
                    shutil.copy2(source, config / name)
            default_split = (
                "SplitHorizontal" if sys.platform == "linux" and not WEZTERM.lower().endswith(".exe")
                else r'SendString("\u{2}v")'
            )
            self.assertIn(default_split, show_keys(config, None))
            (config / "frontend").write_text("tmux\n")
            self.assertIn(r'\u{1b}[9000~', show_keys(config, None))
            self.assertIn(r'SendString("\u{2}v")', show_keys(config, "herdr"))
            (config / "frontend").write_text("native\n")
            self.assertIn("SplitHorizontal", show_keys(config, None))

    def test_invalid_selection_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            (config / "wezterm.lua").write_text(f"""
package.path = package.path .. ";{WEZ.as_posix()}/lib/?.lua"
local ok, result = pcall(function() return require("frontend").selected() end)
print("SELECTION:" .. tostring(ok) .. ":" .. tostring(result))
return {{}}
""")
            output = show_keys(config, "misspelled")
            self.assertIn("SELECTION:false:", output)
            self.assertIn("unknown frontend", output)
