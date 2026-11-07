-- Based on kunchenguid/dotfiles. Per-machine tweaks go in local.lua next to this file (untracked).
local wezterm = require("wezterm")

-- Modules live in lib/ beside this file; bootstrap.sh links that directory next to the symlinked
-- wezterm.lua. The path is appended, so a test harness can put another copy of lib/ ahead of it.
package.path = package.path .. ";" .. wezterm.config_dir .. "/lib/?.lua"
for _, name in ipairs({ "platform", "util", "wsl", "status_files", "look", "session", "agent_status", "panes", "export", "broadcast", "shortcuts", "links", "mouse", "prune", "idle_windows", "tmux_frontend" }) do
	wezterm.add_to_config_reload_watch_list(wezterm.config_dir .. "/lib/" .. name .. ".lua")
end

local config = wezterm.config_builder()
for _, name in ipairs({ "frontend", "herdr_frontend" }) do
	wezterm.add_to_config_reload_watch_list(wezterm.config_dir .. "/lib/" .. name .. ".lua")
end

-- Optional untracked overlay: return function(config) ... end
local function finish(cfg)
	local ok, apply_local = pcall(dofile, wezterm.config_dir .. "/local.lua")
	if ok and type(apply_local) == "function" then
		apply_local(cfg)
	end
	return cfg
end

local selected = require("frontend").selected()
if selected == "herdr" then
	require("herdr_frontend").apply(config)
	return finish(config)
end
local tmux_frontend = require("tmux_frontend")
if selected == "tmux" then
	tmux_frontend.apply(config)
	return finish(config)
end

require("look").apply(config)
require("session").apply(config)
require("agent_status").apply()
require("links").apply(config)
require("prune").apply()
require("idle_windows").apply()
require("broadcast").apply(config)

local panes = require("panes")
local actions = {
	fan_out = panes.fan_out,
	clone_right = panes.clone_pane("Right"),
	clone_down = panes.clone_pane("Down"),
	close_pane = panes.close_pane,
	save_scrollback = require("export").save_scrollback,
	jump_to_next_agent = require("agent_status").jump_to_next_agent,
	toggle_broadcast = require("broadcast").toggle,
	move_pane_to_new_window = wezterm.action_callback(function(_, pane)
		pane:move_to_new_window()
	end),
	-- terminal-browser is wired Herdr-first; PARITY.md names this gap.
	override = { ["browser.open"] = false },
}

wezterm.on("augment-command-palette", function()
	return {
		{ brief = "Fan out into an agent grid", action = actions.fan_out },
		{ brief = "Toggle broadcast", action = actions.toggle_broadcast },
		{ brief = "Save scrollback", action = actions.save_scrollback },
		{ brief = "Jump to next waiting agent", action = actions.jump_to_next_agent },
		{ brief = "Move pane to new window", action = actions.move_pane_to_new_window },
		{
			brief = "Switch project workspace",
			action = wezterm.action_callback(function(window, pane)
				local run = require("platform").is_windows and require("wsl").run or wezterm.run_child_process
				local ran, success, output = pcall(run, { "zoxide", "query", "-l" })
				if not ran or not success then
					local zoxide = require("util").find_bin(require("platform").bin_candidates("zoxide"))
					if zoxide then
						ran, success, output = pcall(wezterm.run_child_process, { zoxide, "query", "-l" })
					end
				end
				local choices = {}
				local targets = {}
				for _, name in ipairs(wezterm.mux.get_workspace_names()) do
					local id = "workspace:" .. name
					choices[#choices + 1] = { id = id, label = "Workspace: " .. name }
					targets[id] = { name = name }
				end
				if ran and success then
					for path in output:gmatch("[^\r\n]+") do
						local id = "project:" .. path
						choices[#choices + 1] = { id = id, label = path }
						targets[id] = { name = path, spawn = { cwd = path } }
					end
				end
				window:perform_action(wezterm.action.InputSelector({
					title = "Switch project workspace",
					fuzzy = true,
					choices = choices,
					action = wezterm.action_callback(function(selected_window, selected_pane, id)
						if id and targets[id] then
							selected_window:perform_action(wezterm.action.SwitchToWorkspace(targets[id]), selected_pane)
						end
					end),
				}), pane)
			end),
		},
	}
end)

require("shortcuts").apply(config, actions)
require("mouse").apply(config)

return finish(config)
