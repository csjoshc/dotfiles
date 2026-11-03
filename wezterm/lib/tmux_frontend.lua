-- Mac default: WezTerm as a thin frontend over tmux. tmux owns panes, tabs, layout and agent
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
function M.enabled()
	local choice = os.getenv("WEZTERM_FRONTEND")
	if choice and choice ~= "" then
		return choice == "tmux"
	end
	if not platform.is_mac then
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

local function alt(key) return act.SendString("\x1b" .. key) end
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
	["tab.close"] = alt("W"),
	["pane.split_right"] = user(0),
	["pane.split_down"] = user(1),
	["pane.clone_right"] = alt("e"),
	["pane.clone_down"] = alt("E"),
	["pane.fan_out"] = alt("G"),
	["pane.previous"] = user(16),
	["pane.next"] = user(17),
	["pane.focus_left"] = user(18),
	["pane.focus_right"] = user(19),
	["pane.focus_up"] = user(20),
	["pane.focus_down"] = user(21),
	["pane.pick"] = alt("j"),
	["pane.swap"] = alt("J"),
	["pane.resize_left"] = user(22),
	["pane.resize_right"] = user(23),
	["pane.resize_up"] = user(24),
	["pane.resize_down"] = user(25),
	["pane.to_tab"] = user(26),
	["pane.to_window"] = user(36),
	["scrollback.save_handoff"] = alt("S"),
	["pane.zoom"] = user(27),
	["pane.close"] = alt("w"),
	["scrollback.clear"] = user(28),
	["agent.jump"] = alt("A"),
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
	config.default_prog = { dir .. "/attach.sh" }
	config.set_environment_variables = config.set_environment_variables or {}
	config.set_environment_variables.WEZTERM_TMUX_BIN = util.find_bin(platform.bin_candidates("tmux")) or "tmux"
	-- Agents raise banners through OSC 777 (notify.sh); WezTerm shows them when not in front.
	config.notification_handling = "SuppressFromFocusedWindow"
	-- Explicit backgrounds stay opaque, so an inactive pane's dark background reads as solid
	-- against the translucent active pane.
	config.text_background_opacity = 1.0
	-- Shift+PageUp/Down would scroll WezTerm's own (empty) scrollback; tmux holds the history.
	config.keys[#config.keys + 1] = { key = "PageUp", mods = "SHIFT", action = user(34) }
	config.keys[#config.keys + 1] = { key = "PageDown", mods = "SHIFT", action = user(35) }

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
