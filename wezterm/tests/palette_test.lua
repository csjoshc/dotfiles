-- The palette must dispatch the same actions as the established macOS shortcuts.
local wezterm = require("wezterm")
local root = wezterm.config_file:gsub("\\", "/"):gsub("/tests/[^/]*$", "")
package.path = root .. "/lib/?.lua;" .. package.path
local platform = require("platform")
local handlers = {}
local real_on = wezterm.on
wezterm.on = function(name, fn) handlers[name] = fn end
local ok, err = pcall(function()
	local config = assert(loadfile(root .. "/wezterm.lua"))()
	local palette = assert(handlers["augment-command-palette"], "command palette has no custom actions")({}, {})
	local expected = {
		{ words = "fan", key = "g", mods = platform.mods["CMD|SHIFT"] },
		{ words = "broadcast", key = "b", mods = platform.mods.CMD },
		{ words = "scrollback", key = "s", mods = platform.mods["CMD|SHIFT"] },
		{ words = "agent", key = "DownArrow", mods = platform.mods["CMD"] },
		{ words = "move pane to new window", key = "n", mods = platform.mods["CMD|SHIFT"] },
	}
	for _, item in ipairs(expected) do
		local binding, command
		for _, key in ipairs(config.keys) do
			if key.key == item.key and key.mods == item.mods then binding = key end
		end
		for _, entry in ipairs(palette) do
			if entry.brief:lower():find(item.words, 1, true) then command = entry end
		end
		assert(binding, "existing shortcut missing for " .. item.words)
		assert(command, "palette command missing for " .. item.words)
		assert(wezterm.to_string(command.action) == wezterm.to_string(binding.action),
			"palette command dispatches a different action for " .. item.words)
	end
	assert(handlers["update-status"] and handlers["format-tab-title"], "agent status handlers disappeared")
end)
wezterm.on = real_on
if ok then
	print("PALETTE TEST: 1 passed, 0 failed")
else
	print("PALETTE TEST: 0 passed, 1 failed: " .. tostring(err))
end
return {}
