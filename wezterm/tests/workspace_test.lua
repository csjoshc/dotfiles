-- Exercise the palette-to-selector-to-workspace handoff through the real WezTerm action API.
local wezterm = require("wezterm")
local test_file = wezterm.config_file
local root = test_file:gsub("\\", "/"):gsub("/tests/[^/]*$", "")
package.path = root .. "/lib/?.lua;" .. package.path
local real_wsl_run = require("wsl").run
require("wsl").run = function(args) return wezterm.run_child_process(args) end

local handlers, callbacks, selectors, switches = {}, {}, {}, {}
local real_on, real_callback, real_action = wezterm.on, wezterm.action_callback, wezterm.action
wezterm.on = function(name, fn) handlers[name] = fn end
wezterm.action_callback = function(fn)
	local action = real_callback(fn)
	callbacks[action] = fn
	return action
end
wezterm.action = setmetatable({}, {
	__index = function(_, name)
		if name == "InputSelector" or name == "SwitchToWorkspace" then
			return function(args)
				local action = real_action[name](args)
				if name == "InputSelector" then selectors[action] = args else switches[action] = args end
				return action
			end
		end
		return real_action[name]
	end,
})
-- Contract: https://wezterm.org/config/lua/wezterm/run_child_process.html
-- zoxide query -l returns one visited directory per line: https://github.com/ajeetdsouza/zoxide
local project = "/tmp/wezterm-workspace-contract/project"
wezterm.run_child_process = function(args)
	assert(args[1]:match("zoxide$") and args[2] == "query" and args[3] == "-l")
	return true, project .. "\n", ""
end
-- The mux workspace listing is a WezTerm boundary, not an internal collaborator.
-- Contract: https://wezterm.org/config/lua/wezterm.mux/get_workspace_names.html
wezterm.mux.get_workspace_names = function() return {} end

local ok, err = pcall(function()
	assert(loadfile(root .. "/wezterm.lua"))()
	local palette = assert(handlers["augment-command-palette"], "workspace command missing from command palette")
	local window, pane = {}, {}
	local performed = {}
	function window:perform_action(action, target)
		assert(target == pane, "action must target the focused pane")
		performed[#performed + 1] = action
	end
	local command
	for _, entry in ipairs(palette(window, pane)) do
		if entry.brief:lower():find("workspace", 1, true) then command = entry; break end
	end
	assert(command, "workspace command missing from command palette")
	assert(callbacks[command.action], "workspace command must be executable")(window, pane)
	local selector = assert(selectors[performed[#performed]], "workspace picker did not open")
	local choice
	for _, item in ipairs(selector.choices) do
		if item.label:find(project, 1, true) then choice = item; break end
	end
	assert(choice, "zoxide project missing from workspace picker")
	assert(callbacks[selector.action], "workspace picker has no selection callback")(window, pane, choice.id, choice.label)
	local switch = assert(switches[performed[#performed]], "selecting project did not switch workspace")
	assert(switch.spawn and switch.spawn.cwd == project, "workspace started in the wrong directory")
	assert(type(switch.name) == "string" and switch.name ~= "", "workspace must have a stable name")
end)
local existing_ok, existing_err = pcall(function()
	wezterm.mux.get_workspace_names = function() return { "active-project" } end
	local window, pane, performed = {}, {}, {}
	function window:perform_action(action, target)
		assert(target == pane, "action must target the focused pane")
		performed[#performed + 1] = action
	end
	local command
	for _, entry in ipairs(handlers["augment-command-palette"](window, pane)) do
		if entry.brief:lower():find("workspace", 1, true) then command = entry; break end
	end
	assert(command, "workspace command missing from command palette")
	assert(callbacks[command.action])(window, pane)
	local selector = assert(selectors[performed[#performed]], "workspace picker did not open")
	local existing, discovered
	for _, item in ipairs(selector.choices) do
		if item.label:find("active-project", 1, true) then existing = item end
		if item.label:find(project, 1, true) then discovered = item end
	end
	assert(existing and discovered, "picker must include both active workspaces and zoxide projects")
	assert(callbacks[selector.action])(window, pane, existing.id, existing.label)
	local switch = assert(switches[performed[#performed]], "selecting workspace did not switch")
	assert(switch.name == "active-project", "selected the wrong existing workspace")
	assert(switch.spawn == nil, "existing workspace must not request a new spawn")
end)
local missing_ok, missing_err = pcall(function()
	wezterm.run_child_process = function() error("failed to spawn zoxide: executable not found") end
	wezterm.mux.get_workspace_names = function() return { "active-project" } end
	local window, pane, performed = {}, {}, {}
	function window:perform_action(action, target)
		assert(target == pane, "action must target the focused pane")
		performed[#performed + 1] = action
	end
	local command
	for _, entry in ipairs(handlers["augment-command-palette"](window, pane)) do
		if entry.brief:lower():find("workspace", 1, true) then command = entry; break end
	end
	assert(command, "workspace command missing from command palette")
	assert(callbacks[command.action])(window, pane)
	local selector = assert(selectors[performed[#performed]], "workspace picker did not open without zoxide")
	local found = false
	for _, item in ipairs(selector.choices) do
		if item.label:find("active-project", 1, true) then found = true end
	end
	assert(found, "existing workspaces must remain available without zoxide")
end)
local outside_path_ok, outside_path_err = pcall(function()
	-- Contract: https://wezterm.org/config/lua/wezterm/run_child_process.html
	-- The GUI PATH lacks zoxide, but it can be found at a known platform install location.
	local platform = require("platform")
	local util = require("util")
	local expected = platform.bin_candidates("zoxide")[1]
	local real_exists = util.exists
	util.exists = function(path) return path == expected end
	wezterm.run_child_process = function(args)
		if args[1] ~= expected then error("executable not found") end
		assert(args[2] == "query" and args[3] == "-l")
		return true, project .. "\n", ""
	end
	wezterm.mux.get_workspace_names = function() return {} end
	local window, pane, performed = {}, {}, {}
	function window:perform_action(action, target)
		assert(target == pane, "action must target the focused pane")
		performed[#performed + 1] = action
	end
	local command
	for _, entry in ipairs(handlers["augment-command-palette"](window, pane)) do
		if entry.brief:lower():find("workspace", 1, true) then command = entry; break end
	end
	assert(command, "workspace command missing from command palette")
	assert(callbacks[command.action])(window, pane)
	local selector = assert(selectors[performed[#performed]], "workspace picker did not open")
	local found = false
	for _, item in ipairs(selector.choices) do
		if item.label:find(project, 1, true) then found = true end
	end
	assert(found, "platform-installed zoxide project missing when zoxide is absent from PATH")
	util.exists = real_exists
end)
wezterm.on, wezterm.action_callback, wezterm.action = real_on, real_callback, real_action
require("wsl").run = real_wsl_run
local passed = (ok and 1 or 0) + (existing_ok and 1 or 0) + (missing_ok and 1 or 0) + (outside_path_ok and 1 or 0)
if not ok then print("WORKSPACE FAIL: " .. tostring(err)) end
if not existing_ok then print("WORKSPACE FAIL: " .. tostring(existing_err)) end
if not missing_ok then print("WORKSPACE FAIL: " .. tostring(missing_err)) end
if not outside_path_ok then print("WORKSPACE FAIL: " .. tostring(outside_path_err)) end
print("WORKSPACE TEST: " .. passed .. " passed, " .. (4 - passed) .. " failed")
return {}
