-- Mac and Windows default: WezTerm as a thin frontend over tmux. tmux owns panes, tabs and agent
-- status; WezTerm draws, opens links and turns the shortcuts.lua chords into keys tmux binds
-- (wezterm/tmux/tmux.conf). One owner for layout is what removes the GUI/mux size desyncs.
-- ~/.config/wezterm/native, or WEZTERM_FRONTEND=native, keeps the native mux setup instead.
local wezterm = require("wezterm")
local platform = require("platform")
local util = require("util")
local act = wezterm.action

local M = {}

-- WEZTERM_FRONTEND wins (tests, shell launches); the Dock passes no shell environment, so a
-- file is the switch that works there.
local function choose()
	local choice = os.getenv("WEZTERM_FRONTEND")
	if choice and choice ~= "" then
		return choice == "tmux"
	end
	if not (platform.is_mac or platform.is_windows) then
		return false
	end
	local flag = io.open(wezterm.config_dir .. "/native", "r")
	if flag then
		flag:close()
		return false
	end
	-- Without the tmux link (bootstrap.sh adds it) every window would fail to start; stay native.
	local attach = io.open(wezterm.config_dir .. "/tmux/attach.sh", "r")
	if not attach then
		wezterm.log_warn("tmux_frontend: " .. wezterm.config_dir .. "/tmux is missing; run bootstrap.sh. Using the native setup.")
		return false
	end
	attach:close()
	return true
end

-- Once per GUI process: a reload after bootstrap.sh adds the link mid-session must not give open
-- native windows tmux keys (Cmd+D would type ESC[9000~ into a shell). A switch needs a restart.
function M.enabled()
	if wezterm.GLOBAL.tmux_frontend == nil then
		wezterm.GLOBAL.tmux_frontend = choose()
	end
	return wezterm.GLOBAL.tmux_frontend
end

-- user-keys[n] in tmux.conf; keep the numbers in step with that file.
local function user(n) return act.SendString(string.format("\x1b[%d~", 9000 + n)) end

-- Behavior id (shortcuts.lua) -> what WezTerm sends to tmux. Anything not listed keeps its
-- native action: fullscreen, line editing, Shift+Enter, help, font size, clipboard.
M.ACTIONS = {
	["tab.previous"] = user(12),
	["tab.next"] = user(13),
	["tab.move_left"] = user(14),
	["tab.move_right"] = user(15),
	["tab.rename"] = user(29),
	["tab.close"] = user(38),
	["pane.split_right"] = user(0),
	["pane.split_down"] = user(1),
	["pane.clone_right"] = user(43),
	["pane.clone_down"] = user(44),
	["pane.fan_out"] = user(45),
	["pane.previous"] = user(16),
	["pane.next"] = user(17),
	["pane.focus_left"] = user(18),
	["pane.focus_right"] = user(19),
	["pane.focus_up"] = user(20),
	["pane.focus_down"] = user(21),
	["pane.pick"] = user(41),
	["pane.swap"] = user(42),
	["pane.resize_left"] = user(22),
	["pane.resize_right"] = user(23),
	["pane.resize_up"] = user(24),
	["pane.resize_down"] = user(25),
	["pane.to_tab"] = user(26),
	["pane.to_window"] = user(36),
	["scrollback.save_handoff"] = user(39),
	["pane.zoom"] = user(27),
	["pane.close"] = user(37),
	["scrollback.clear"] = user(28),
	["agent.jump"] = user(40),
	["pane.broadcast"] = user(30),
}

-- WezTerm defaults that would act on WezTerm's own single pane; shortcuts.lua binds these keys
-- (Cmd+key) only where a frontend supplies them.
M.DEFAULT_KEYS = {
	["tab.new"] = { { "t", user(2) } },
	["scrollback.search"] = { { "f", user(33) } },
	["tab.select"] = (function()
		local keys = {}
		for i = 1, 9 do keys[i] = { tostring(i), user(2 + i) } end
		return keys
	end)(),
}

-- WezTerm's own tab and pane chords (not in shortcuts.lua) would do nothing under tmux, or open a
-- hidden WezTerm tab or split; each goes to the tmux key that does the native thing. {mods, key, n}
M.NATIVE_DEFAULTS = {
	{ "CTRL", "Tab", 13 }, { "SHIFT|CTRL", "Tab", 12 }, { "CTRL", "PageDown", 13 }, { "CTRL", "PageUp", 12 },
	{ "SUPER", "}", 13 }, { "SUPER", "{", 12 }, { "SHIFT|SUPER", "}", 13 }, { "SHIFT|SUPER", "{", 12 },
	{ "SHIFT|SUPER", "]", 13 }, { "SHIFT|SUPER", "[", 12 },
	{ "SHIFT|CTRL", "PageUp", 14 }, { "SHIFT|CTRL", "PageDown", 15 },
	{ "SHIFT|CTRL", "LeftArrow", 18 }, { "SHIFT|CTRL", "RightArrow", 19 },
	{ "SHIFT|CTRL", "UpArrow", 20 }, { "SHIFT|CTRL", "DownArrow", 21 },
	{ "SHIFT|ALT|CTRL", "LeftArrow", 22 }, { "SHIFT|ALT|CTRL", "RightArrow", 23 },
	{ "SHIFT|ALT|CTRL", "UpArrow", 24 }, { "SHIFT|ALT|CTRL", "DownArrow", 25 },
	{ "ALT|CTRL", "%", 0 }, { "SHIFT|ALT|CTRL", "%", 0 }, { "SHIFT|ALT|CTRL", "5", 0 },
	{ "ALT|CTRL", '"', 1 }, { "SHIFT|ALT|CTRL", '"', 1 }, { "SHIFT|ALT|CTRL", "'", 1 },
	{ "CTRL", "T", 2 }, { "SHIFT|CTRL", "t", 2 }, { "SHIFT|CTRL", "T", 2 },
	{ "CTRL", "Z", 27 }, { "SHIFT|CTRL", "z", 27 }, { "SHIFT|CTRL", "Z", 27 },
	{ "SHIFT|CTRL", "x", 31 }, { "SHIFT|CTRL", "X", 31 },
	{ "SHIFT|CTRL", "phys:Space", 32 },
}
-- Ctrl+Shift+1-9 (and the shifted symbols WezTerm also binds) pick a tab; 9 is the last one.
for i, shifted in ipairs({ "!", "@", "#", "$", "%", "^", "&", "*", "(" }) do
	for _, k in ipairs({ { "CTRL", shifted }, { "SHIFT|CTRL", shifted }, { "SHIFT|CTRL", tostring(i) } }) do
		M.NATIVE_DEFAULTS[#M.NATIVE_DEFAULTS + 1] = { k[1], k[2], 2 + i }
	end
end

-- Windows-only chords: aliases WezTerm binds only on Windows (the Win-key ones) and the native
-- default spellings that fold SHIFT into the key; NATIVE_DEFAULTS spells those Ctrl+uppercase.
-- {mods, key, n} like NATIVE_DEFAULTS.
M.WINDOWS_DEFAULTS = {
	{ "CTRL", "X", 31 },
	{ "SHIFT|CTRL", "w", 38 }, { "SHIFT|CTRL", "W", 38 },
	{ "SUPER", "t", 2 }, { "SUPER", "w", 38 },
	{ "SUPER", "1", 3 }, { "SUPER", "2", 4 }, { "SUPER", "3", 5 }, { "SUPER", "4", 6 },
	{ "SUPER", "5", 7 }, { "SUPER", "6", 8 }, { "SUPER", "7", 9 }, { "SUPER", "8", 10 }, { "SUPER", "9", 11 },
}

function M.apply(config)
	local dir = wezterm.config_dir .. "/tmux"
	require("look").apply(config)
	require("links").apply(config)
	require("shortcuts").apply(config, { override = M.ACTIONS, default_keys = M.DEFAULT_KEYS })
	require("mouse").apply(config)

	-- tmux's status line is the tab bar (top, pills like look.lua); a second bar shows one tab.
	config.enable_tab_bar = false
	-- Closing a window detaches its tmux session; attach.sh reattaches it in the next window.
	config.window_close_confirmation = "NeverPrompt"
	if platform.is_windows then
		local wsl = require("wsl")
		local attach = wsl.linux_path(dir .. "/attach.sh")
		-- Login zsh supplies Linux PATH and the same tool setup as the native WSL shell.
		wsl.configure(config, { "/usr/bin/zsh", "-lc", "exec bash " .. wezterm.shell_join_args({ attach }) })
		config.default_prog = platform.shell_prog()
		local env = config.set_environment_variables
		env.WSLENV = env.WSLENV .. ":BOOTSTRAP_TMUX_FRONTEND:WEZTERM_TMUX_CLI/p:WEZTERM_TMUX_DISTRO:WEZTERM_UNIX_SOCKET"
		env.WEZTERM_TMUX_CLI = wezterm.executable_dir .. "/wezterm.exe"
		env.WEZTERM_TMUX_DISTRO = wsl.distribution
	else
		config.default_prog = { dir .. "/attach.sh" }
		config.set_environment_variables = config.set_environment_variables or {}
		local tmux = util.find_bin(platform.bin_candidates("tmux")) or "tmux"
		config.set_environment_variables.WEZTERM_TMUX_BIN = tmux
		-- tmux.conf picks the theme when the server starts; a toggle after that (here or in iTerm2,
		-- through the watched state file) reloads the config, and this re-themes the live server.
		-- An event, not config evaluation: every `wezterm cli` call evaluates the config too.
		wezterm.on("window-config-reloaded", function()
			local mode = require("look").mode()
			if wezterm.GLOBAL.tmux_appearance == mode then return end
			wezterm.GLOBAL.tmux_appearance = mode
			local server = os.getenv("WEZTERM_TMUX_SERVER") or "wezterm"
			wezterm.background_child_process({ tmux, "-L", server, "source-file", dir .. "/theme-" .. mode .. ".conf" })
		end)
	end
	config.set_environment_variables.BOOTSTRAP_TMUX_FRONTEND = "wezterm"
	-- Agents raise banners through OSC 777 (notify.sh); WezTerm shows them when not in front.
	config.notification_handling = "SuppressFromFocusedWindow"
	-- Explicit backgrounds stay opaque, so an inactive pane's dark background reads as solid
	-- against the translucent active pane.
	config.text_background_opacity = 1.0
	-- Shift+PageUp/Down would scroll WezTerm's own (empty) scrollback; tmux holds the history.
	config.keys[#config.keys + 1] = { key = "PageUp", mods = "SHIFT", action = user(34) }
	config.keys[#config.keys + 1] = { key = "PageDown", mods = "SHIFT", action = user(35) }
	-- Windows already uses Ctrl+Alt+Shift+arrows for focus; skip those resize doubles on Windows.
	local defaults = { table.unpack(M.NATIVE_DEFAULTS) }
	for _, k in ipairs(platform.is_windows and M.WINDOWS_DEFAULTS or {}) do
		defaults[#defaults + 1] = k
	end
	for _, k in ipairs(defaults) do
		if not (platform.is_windows and k[1] == "SHIFT|ALT|CTRL" and k[3] >= 22 and k[3] <= 25) then
			config.keys[#config.keys + 1] = { mods = k[1], key = k[2], action = user(k[3]) }
		end
	end

	-- Open at the working size and maximize once per window, as session.lua does for the native
	-- setup; later ticks must not maximize again, that fights a drag.
	config.initial_cols = 160
	config.initial_rows = 44
	wezterm.on("update-status", function(window)
		local key = "zoomed_" .. window:window_id()
		if wezterm.GLOBAL[key] then return end
		wezterm.GLOBAL[key] = true
		window:maximize()
	end)

	wezterm.on("augment-command-palette", function()
		return {
			{ brief = "Fan out into an agent grid", action = M.ACTIONS["pane.fan_out"] },
			{ brief = "Toggle broadcast", action = M.ACTIONS["pane.broadcast"] },
			{ brief = "Save scrollback", action = M.ACTIONS["scrollback.save_handoff"] },
			{ brief = "Jump to next waiting agent", action = M.ACTIONS["agent.jump"] },
			{ brief = "Move pane to new window", action = M.ACTIONS["pane.to_window"] },
		}
	end)
end

return M
