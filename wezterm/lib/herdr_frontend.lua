local wezterm = require("wezterm")
local platform = require("platform")
local act = wezterm.action
local M = {}

function M.shortcut_options(dir)
	-- bindings.json lives in the shared herdr/ core: dir links into the checkout at wezterm/herdr,
	-- so the core is two directories up and back down. Windows collapses `..` before it follows the
	-- junction, so there the path is %USERPROFILE%\.config\herdr, which install-wezterm.ps1 links too.
	local file = assert(io.open(dir .. "/../../herdr/bindings.json", "r"),
		"Herdr configuration missing; run bootstrap.sh (Windows: windows\\install-wezterm.ps1)")
	local bindings = wezterm.json_parse(file:read("*a"))
	file:close()
	local actions, codes = {}, {}
	for _, binding in ipairs(bindings) do
		if binding.code then
			local action = act.SendString("\x02" .. binding.input)
			codes[binding.code] = action
			if binding.behavior then actions[binding.behavior] = action end
		end
	end
	local defaults = {
		["tab.new"] = { { "t", codes[2] } },
		["scrollback.search"] = { { "f", codes[33] } },
		["tab.select"] = {},
	}
	for i = 1, 9 do defaults["tab.select"][i] = { tostring(i), codes[2 + i] } end
	return {
		override = actions,
		default_keys = defaults,
		descriptions = {
			["pane.broadcast"] = "Broadcast typing to the tab's panes through a Herdr popup; the chord or Ctrl-] ends it",
			["agent.previous"] = "Previous agent in the Herdr sidebar, across spaces",
			["agent.jump"] = "Next agent in the Herdr sidebar, across spaces (sidebar priority order)",
			["pane.to_window"] = "Move pane to a new Herdr space",
		},
	}, codes
end

function M.apply(config)
	local dir = wezterm.config_dir .. "/herdr"
	local shortcuts, codes = M.shortcut_options(dir)
	wezterm.add_to_config_reload_watch_list(dir .. "/../../herdr/bindings.json")
	wezterm.add_to_config_reload_watch_list(dir .. "/config.py")
	require("look").apply(config)
	local look = require("look")
	-- A drawn titlebar: the native one cannot be recoloured (system picks the text colour), so
	-- Herdr mode trades it for a fancy-bar strip with no tabs — just integrated window buttons and
	-- the window title in Herdr's accent sky, the active tab's own colour. The strip stays the
	-- drag target for the window.
	-- The bar renders no title text itself; the right-status slot carries the client pane's OSC
	-- title ("space - Herdr"), falling back to the workspace name while the pane is still booting.
	-- Left status starts under the integrated buttons, so the title takes the free right edge.
	config.window_decorations = "INTEGRATED_BUTTONS|RESIZE"
	config.enable_tab_bar = true
	config.show_tabs_in_tab_bar = false
	config.show_new_tab_button_in_tab_bar = false
	config.window_frame.font_size = 12.0
	config.window_frame.active_titlebar_fg = look.theme.sky
	config.window_frame.inactive_titlebar_fg = look.theme.sky
	wezterm.on("update-status", function(window)
		local pane = window:active_pane()
		local title = pane and pane:get_title() or ""
		if title == "" then title = window:active_workspace() end
		window:set_right_status(wezterm.format({
			{ Foreground = { Color = look.theme.sky } },
			{ Text = " " .. title .. " " },
		}))
	end)
	-- Cmd+Shift+click: the `edit` macro splits fresh beside Herdr's focused pane, in that pane's
	-- worktree. The Windows GUI only reaches WSL through wsl_bridge.py, which has no such operation yet.
	require("links").apply(config, {
		side_open = not platform.is_windows and function(_, _, editor, target)
			wezterm.background_child_process({ "python3", dir .. "/macros.py", "edit", editor, target })
		end or nil,
	})
	require("shortcuts").apply(config, shortcuts)
	require("mouse").apply(config)
	config.window_close_confirmation = "NeverPrompt"
	config.notification_handling = "SuppressFromFocusedWindow"
	config.initial_cols = 160
	config.initial_rows = 44
	config.set_environment_variables = config.set_environment_variables or {}
	local refresh
	if platform.is_windows then
		local wsl = require("wsl")
		local attach = wsl.linux_path(dir .. "/attach.sh")
		wsl.configure(config, { "/usr/bin/zsh", "-lc", "exec bash " .. wezterm.shell_join_args({ attach }) })
		config.default_prog = platform.shell_prog()
		local env = config.set_environment_variables
		local inherited, owned = {}, { WEZTERM_UNIX_SOCKET = true, DOTFILES_HERDR_HOST = true }
		for entry in env.WSLENV:gmatch("[^:]+") do
			if not owned[entry:match("^[^/]+")] then inherited[#inherited + 1] = entry end
		end
		env.WSLENV = table.concat(inherited, ":") .. ":DOTFILES_HERDR_HOST"
		refresh = wsl.command("herdr-refresh")
	else
		config.default_prog = { "bash", dir .. "/attach.sh" }
		refresh = { "bash", dir .. "/attach.sh", "--refresh" }
		local state = require("look").STATE
		local appearance = io.open(state, "r")
		if appearance then
			appearance:close()
		else
			wezterm.on("update-status", function()
				local now = os.time()
				if now - (wezterm.GLOBAL.herdr_appearance_checked or 0) < 5 then return end
				wezterm.GLOBAL.herdr_appearance_checked = now
				local created = io.open(state, "r")
				if created then created:close(); wezterm.reload_configuration() end
			end)
		end
	end
	config.set_environment_variables.DOTFILES_HERDR_HOST = "wezterm"
	wezterm.on("window-config-reloaded", function(window)
		wezterm.background_child_process(refresh)
		-- WezTerm sends no DEC 2031 colour-scheme report, so Herdr keeps answering OSC 10/11 with
		-- the palette it saw at attach and agents pick dark themes on Latte. This makes it re-query.
		local report = require("look").mode() == "light" and "2" or "1"
		window:perform_action(act.SendString("\x1b[?997;" .. report .. "n"), window:active_pane())
	end)
	local tmux = require("tmux_frontend")
	for _, group in ipairs({ tmux.NATIVE_DEFAULTS, platform.is_windows and tmux.WINDOWS_DEFAULTS or {} }) do
		for _, key in ipairs(group) do
			if not (platform.is_windows and key[1] == "SHIFT|ALT|CTRL" and key[3] >= 22 and key[3] <= 25) then
				config.keys[#config.keys + 1] = { mods = key[1], key = key[2], action = codes[key[3]] }
			end
		end
	end
	config.keys[#config.keys + 1] = { key = "PageUp", mods = "SHIFT", action = codes[34] }
	config.keys[#config.keys + 1] = { key = "PageDown", mods = "SHIFT", action = codes[35] }
	wezterm.on("augment-command-palette", function()
		return {
			{ brief = "Fan out into an agent grid", action = codes[45] },
			{ brief = "Save scrollback", action = codes[39] },
			{ brief = "Next agent (Herdr attention)", action = codes[40] },
			{ brief = "Move pane to new space", action = codes[36] },
			{ brief = "Herdr macros", action = act.SendString("\x02P") },
		}
	end)
end

return M
