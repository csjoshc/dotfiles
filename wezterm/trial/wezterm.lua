-- Trial: WezTerm as a thin frontend over tmux on Mac. tmux owns panes, tabs and agent status;
-- WezTerm draws, opens links, and turns the usual Mac shortcuts into keys tmux binds
-- (tmux.conf here). Runs as its own process beside the normal setup; start.sh launches it.
local wezterm = require("wezterm")
local act = wezterm.action

local here = wezterm.config_file:gsub("/[^/]*$", "")
package.path = here:gsub("/trial$", "") .. "/lib/?.lua;" .. package.path

local config = wezterm.config_builder()
require("look").apply(config)
require("links").apply(config)
require("mouse").apply(config)

-- tmux's status line is the tab bar (top, pills like look.lua); a second bar would show one tab.
config.enable_tab_bar = false
-- Closing a window detaches its tmux session; attach.sh reattaches it in the next window.
config.window_close_confirmation = "NeverPrompt"
config.default_prog = { here .. "/attach.sh" }
-- tmux takes the mouse; Cmd hands a click or drag back to WezTerm (links, native selection).
config.bypass_mouse_reporting_modifiers = "CMD"
-- Agents raise banners through OSC 777 now (notify.sh), not WezTerm's own Lua.
config.notification_handling = "SuppressFromFocusedWindow"
-- Explicit backgrounds stay opaque, so an inactive pane's dark background reads as solid
-- against the translucent active pane.
config.text_background_opacity = 1.0

-- Open at the working size and maximize once per window, as session.lua does for the native
-- setup; later ticks must not maximize again, that fights a drag.
config.initial_cols = 160
config.initial_rows = 44
wezterm.on("update-status", function(window)
	local key = "trial_zoomed_" .. window:window_id()
	if wezterm.GLOBAL[key] then return end
	wezterm.GLOBAL[key] = true
	window:maximize()
end)

local function alt(key) return act.SendString("\x1b" .. key) end
-- user-keys[n] in tmux.conf; keep the numbers in step with that file.
local function user(n) return act.SendString(string.format("\x1b[%d~", 9000 + n)) end

config.keys = {
	-- Root bindings from wsl/tmux.conf and the overlay (positional Command -> Alt).
	{ key = "e", mods = "CMD", action = alt("e") },
	{ key = "e", mods = "CMD|SHIFT", action = alt("E") },
	{ key = "g", mods = "CMD|SHIFT", action = alt("G") },
	{ key = "s", mods = "CMD|SHIFT", action = alt("S") },
	{ key = "a", mods = "CMD|SHIFT", action = alt("A") },
	{ key = "j", mods = "CMD", action = alt("j") },
	{ key = "j", mods = "CMD|SHIFT", action = alt("J") },
	{ key = "w", mods = "CMD", action = alt("w") },
	{ key = "w", mods = "CMD|SHIFT", action = alt("W") },
	-- Trial user keys.
	{ key = "d", mods = "CMD", action = user(0) },
	{ key = "d", mods = "CMD|SHIFT", action = user(1) },
	{ key = "t", mods = "CMD", action = user(2) },
	{ key = "LeftArrow", mods = "CMD", action = user(12) },
	{ key = "RightArrow", mods = "CMD", action = user(13) },
	{ key = "LeftArrow", mods = "CMD|SHIFT", action = user(14) },
	{ key = "RightArrow", mods = "CMD|SHIFT", action = user(15) },
	{ key = "[", mods = "CMD", action = user(16) },
	{ key = "]", mods = "CMD", action = user(17) },
	{ key = "LeftArrow", mods = "CMD|OPT", action = user(18) },
	{ key = "RightArrow", mods = "CMD|OPT", action = user(19) },
	{ key = "UpArrow", mods = "CMD|OPT", action = user(20) },
	{ key = "DownArrow", mods = "CMD|OPT", action = user(21) },
	{ key = "LeftArrow", mods = "CMD|CTRL", action = user(22) },
	{ key = "RightArrow", mods = "CMD|CTRL", action = user(23) },
	{ key = "UpArrow", mods = "CMD|CTRL", action = user(24) },
	{ key = "DownArrow", mods = "CMD|CTRL", action = user(25) },
	{ key = "b", mods = "CMD|SHIFT", action = user(26) },
	{ key = "Enter", mods = "CMD|SHIFT", action = user(27) },
	{ key = "k", mods = "CMD", action = user(28) },
	{ key = "l", mods = "CMD|SHIFT", action = user(29) },
	{ key = "b", mods = "CMD", action = user(30) },
	{ key = "/", mods = "CMD", action = user(31) },
	{ key = "p", mods = "CMD|SHIFT", action = user(32) },
	{ key = "f", mods = "CMD", action = user(33) },
	{ key = "PageUp", mods = "SHIFT", action = user(34) },
	{ key = "PageDown", mods = "SHIFT", action = user(35) },
	{ key = "n", mods = "CMD|SHIFT", action = user(36) },
	-- Kept native: fullscreen, new window, line editing, newline for agents.
	{ key = "Enter", mods = "CMD", action = act.ToggleFullScreen },
	{ key = "Backspace", mods = "CMD", action = act.SendString("\x15") },
	{ key = "LeftArrow", mods = "OPT", action = act.SendString("\x1bb") },
	{ key = "RightArrow", mods = "OPT", action = act.SendString("\x1bf") },
	{ key = "Backspace", mods = "OPT", action = act.SendString("\x1b\x7f") },
	{ key = "Enter", mods = "SHIFT", action = act.SendString("\x1b[13;2u") },
}
for i = 1, 9 do
	config.keys[#config.keys + 1] = { key = tostring(i), mods = "CMD", action = user(2 + i) }
end

return config
