-- Trial: WezTerm as a thin frontend over tmux on Mac. tmux owns panes, tabs and agent status;
-- WezTerm only draws and turns the usual Mac shortcuts into keys tmux binds (tmux.conf here).
-- Runs as its own process beside the normal setup; start.sh launches it.
local wezterm = require("wezterm")
local act = wezterm.action

local here = wezterm.config_file:gsub("/[^/]*$", "")
package.path = here:gsub("/trial$", "") .. "/lib/?.lua;" .. package.path

local config = wezterm.config_builder()
require("look").apply(config)

-- tmux's status line is the tab bar; a second one would only ever show one tab.
config.enable_tab_bar = false
config.window_close_confirmation = "NeverPrompt"
-- A private tmux server (-L trial), so the trial never touches another tmux you run.
config.default_prog = { "/opt/homebrew/bin/tmux", "-L", "trial", "-f", here .. "/tmux.conf",
	"new-session", "-A", "-s", "trial" }

local function alt(key) return act.SendString("\x1b" .. key) end
-- user-keys[n] in tmux.conf; keep the numbers in step with that file.
local function user(n) return act.SendString(string.format("\x1b[%d~", 9000 + n)) end

config.keys = {
	-- Existing wsl/tmux.conf root bindings (positional Command -> Alt).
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
	-- Kept native: fullscreen, line editing, newline for agents.
	{ key = "Enter", mods = "CMD", action = act.ToggleFullScreen },
	{ key = "Backspace", mods = "CMD", action = act.SendString("\x15") },
	{ key = "LeftArrow", mods = "OPT", action = act.SendString("\x1bb") },
	{ key = "RightArrow", mods = "OPT", action = act.SendString("\x1bf") },
	{ key = "Backspace", mods = "OPT", action = act.SendString("\x1b\x7f") },
}
for i = 1, 9 do
	config.keys[#config.keys + 1] = { key = tostring(i), mods = "CMD", action = user(2 + i) }
end

return config
