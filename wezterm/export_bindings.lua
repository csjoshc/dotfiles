-- Headless inspection only: no windows, handlers, user config or shell processes.
local wezterm = require("wezterm")
local root = wezterm.config_file:gsub("[/\\]export_bindings.lua$", "")
package.path = root .. "/lib/?.lua;" .. package.path
local platform = require("platform")
local shortcuts = require("shortcuts")
local result = {}
for target, triple in pairs({ ["wezterm-mac"] = "aarch64-apple-darwin", ["wezterm-windows"] = "x86_64-pc-windows-msvc" }) do
    for key, value in pairs(platform.detect(triple)) do platform[key] = value end
    -- Custom callbacks are identified by behavior; they are not executed during inspection.
    local actions = {}
    for _, name in ipairs({ "fan_out", "clone_right", "clone_down", "close_pane", "move_pane_to_new_window", "save_scrollback", "jump_to_next_agent", "toggle_broadcast" }) do
        actions[name] = wezterm.action.Nop
    end
    result[target] = shortcuts.apply({}, actions)
end
print("BINDINGS_JSON:" .. wezterm.json_encode(result))
return {}
