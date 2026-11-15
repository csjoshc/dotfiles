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
    result[target] = shortcuts.apply({}, require("herdr_frontend").shortcut_options(root .. "/herdr"))
end
print("BINDINGS_JSON:" .. wezterm.json_encode(result))
return {}
