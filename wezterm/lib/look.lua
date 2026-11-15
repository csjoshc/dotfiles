-- Appearance: theme, font, tab bar look, window decorations, and dimming of whatever is not focused.
local wezterm = require("wezterm")
local platform = require("platform")

local M = {}

-- Light or dark: one word every frontend reads (iTerm2's daemon, notify.sh, tmux.conf). Missing
-- or anything else means dark. Cmd+Shift+T flips it.
M.STATE = (os.getenv("XDG_STATE_HOME") or (wezterm.home_dir .. "/.local/state")) .. "/dotfiles/appearance"
if platform.is_windows and wezterm.GLOBAL.appearance_path then
	M.STATE = wezterm.GLOBAL.appearance_path
end

function M.mode()
	local file = io.open(M.STATE, "r")
	if not file then
		return "dark"
	end
	local word = file:read("l")
	file:close()
	return word == "light" and "light" or "dark"
end

-- Mocha and Latte in the same roles: bar is mantle, the pills blue / surface1, help text as named.
local THEMES = {
	dark = {
		scheme = "Catppuccin Mocha",
		bar = "#181825",
		active = { "#89b4fa", "#11111b" },
		-- sky: Herdr's ui.accent; its titlebar title matches the active tab, not the pill blue.
		sky = "#89dceb",
		-- subtext0: dimmer than the terminal text so the blue active pill carries the focus.
		inactive = { "#45475a", "#a6adc8" },
		hover = { "#585b70", "#cdd6f4" },
		quiet = "#6c7086",
		help = { group = "#6c7086", keys = "#f9e2af", desc = "#cdd6f4" },
		inactive_pane = { saturation = 0.7, brightness = 0.45 },
		-- Kun's 0.8 lets the wallpaper wash out the text; 0.95 keeps a hint of translucency.
		opacity = 0.95,
		blur = 20,
	},
	light = {
		scheme = "Catppuccin Latte Ink",
		-- latte_ink in theme/palette.json: Latte's own yellow, pink and sky are under 2.5:1 on base.
		ink = { green = "#327c21", yellow = "#996114", magenta = "#8839ef", cyan = "#13797e" },
		bar = "#e6e9ef",
		active = { "#1e66f5", "#eff1f5" },
		-- ink.sky: the latte_ink override Herdr's accent uses, not plain latte sky.
		sky = "#0374a1",
		-- surface2: one step darker than surface1 so inactive pills separate from the mantle bar.
		inactive = { "#acb0be", "#5c5f77" },
		hover = { "#9ca0b0", "#4c4f69" },
		quiet = "#8c8fa1",
		help = { group = "#8c8fa1", keys = "#996114", desc = "#4c4f69" },
		-- 0.45 turns Latte's background mid-grey; a light overcast reads as dimmed.
		inactive_pane = { saturation = 0.7, brightness = 0.85 },
		-- Opaque paper, as in Obsidian: on a light background any wallpaper shows as grey haze.
		opacity = 1.0,
		blur = 0,
	},
}
M.theme = THEMES[M.mode()]

-- The renderer shares these colors so the pill caps meet the bar without visible seams.
M.tab_bar = {
	background = M.theme.bar,
	active_tab = { bg_color = M.theme.active[1], fg_color = M.theme.active[2] },
	inactive_tab = { bg_color = M.theme.inactive[1], fg_color = M.theme.inactive[2] },
	inactive_tab_hover = { bg_color = M.theme.hover[1], fg_color = M.theme.hover[2] },
	-- The fancy bar draws a divider between tabs; matching the bar hides it so only pills show.
	inactive_tab_edge = M.theme.bar,
	inactive_tab_edge_hover = M.theme.bar,
	new_tab = { bg_color = M.theme.bar, fg_color = M.theme.quiet },
	new_tab_hover = { bg_color = M.theme.inactive[1], fg_color = M.theme.hover[2] },
}

-- Writes the other mode; the reload re-reads it here and tmux_frontend.lua re-themes tmux.
M.toggle = wezterm.action_callback(function()
	if platform.is_windows then
		local wsl = require("wsl")
		local ok, _, err = wsl.call("appearance-toggle", os.getenv("WEZTERM_TMUX_SERVER") or "wezterm")
		if not ok then wezterm.log_error("look: appearance toggle failed: " .. tostring(err)); return end
		wezterm.reload_configuration()
		return
	end
	local next_mode = M.mode() == "light" and "dark" or "light"
	wezterm.run_child_process({ "mkdir", "-p", (M.STATE:gsub("/[^/]*$", "")) })
	local file, err = io.open(M.STATE, "w")
	if not file then
		wezterm.log_error("look: cannot write " .. M.STATE .. ": " .. tostring(err))
		return
	end
	file:write(next_mode, "\n")
	file:close()
	wezterm.reload_configuration()
end)

function M.apply(config)
	if platform.is_windows then
		-- A file-watch reload already reads the new mode, so the status tick sees no mismatch.
		wezterm.on("window-config-reloaded", function()
			local wsl = require("wsl")
			local ok, _, err = wsl.call("appearance-apply", os.getenv("WEZTERM_TMUX_SERVER") or "wezterm")
			if not ok then wezterm.log_error("look: appearance apply failed: " .. tostring(err)) end
		end)
		wezterm.on("update-status", function()
			local now = os.time()
			if now - (wezterm.GLOBAL.appearance_checked or 0) < 5 then return end
			wezterm.GLOBAL.appearance_checked = now
			if not wezterm.GLOBAL.appearance_path then
				local wsl = require("wsl")
				local ok, path = wsl.call("appearance-path")
				if not ok or not path or not path:match("^/") then return end
				wezterm.GLOBAL.appearance_path = wsl.native_path(path:gsub("[%s]+$", ""))
				M.STATE = wezterm.GLOBAL.appearance_path
			end
			if M.mode() ~= (M.theme == THEMES.light and "light" or "dark") then
				wezterm.reload_configuration()
			end
		end)
	end
	-- A toggle from iTerm2 writes the same file; watching it keeps this window in step.
	local watched = io.open(M.STATE, "r")
	if watched then
		watched:close()
		wezterm.add_to_config_reload_watch_list(M.STATE)
	end
	config.color_scheme = M.theme.scheme
	if M.theme.ink then
		local scheme = wezterm.color.get_builtin_schemes()["Catppuccin Latte"]
		for _, row in ipairs({ scheme.ansi, scheme.brights }) do
			row[3], row[4], row[6], row[7] = M.theme.ink.green, M.theme.ink.yellow, M.theme.ink.magenta, M.theme.ink.cyan
		end
		-- Overlay2 grey, the light twin of Mocha's pale cursor; Latte's rosewater reads as orange.
		scheme.cursor_bg, scheme.cursor_border, scheme.cursor_fg = "#7c7f93", "#7c7f93", "#eff1f5"
		config.color_schemes = { [M.theme.scheme] = scheme }
	end
	-- Explicit fallback chain so emoji and icon glyphs do not depend on WezTerm's fallback
	-- guesses; this is the order `wezterm ls-fonts` resolves on this machine today.
	config.font = wezterm.font_with_fallback({
		{ family = platform.is_windows and "JetBrainsMono Nerd Font" or "JetBrains Mono", weight = "Medium" },
		"Noto Color Emoji",
		"Symbols Nerd Font Mono",
	})
	config.font_size = 14.0
	-- The default 60 fps cap shows rapid scrolling at half a 120Hz display's refresh rate.
	config.max_fps = 120
	-- Typing a reply must not jump away from the question an inline agent (Devin) just asked.
	config.scroll_to_bottom_on_input = false
	config.animation_fps = 60
	if platform.is_mac then
		-- Metal through wgpu; the OpenGL default is what makes fast scrolling look uneven.
		config.front_end = "WebGpu"
		config.webgpu_power_preference = "HighPerformance"
		config.window_background_opacity = M.theme.opacity
		config.macos_window_background_blur = M.theme.blur
	else
		-- Windows translucency is unverified here, so it stays opaque.
		config.window_background_opacity = 1.0
	end
	-- Always show the bar: a single-tab fan-out would otherwise hide the agent status colors.
	config.hide_tab_bar_if_only_one_tab = false
	-- The fancy bar supplies hover, spacing and the window_frame font; agent_status still draws
	-- the rounded pill caps, which are what round the ends (the bar alone draws flat squares).
	-- It defaults to the system UI font, which drops the Nerd Font icons.
	config.use_fancy_tab_bar = true
	-- Tabs close with Cmd+W or Cmd+Shift+W; the per-tab x would crowd the 32-cell label budget.
	config.show_close_tab_button_in_tabs = false
	config.show_tab_index_in_tab_bar = false
	config.window_frame = {
		font = config.font,
		font_size = 15.0,
		active_titlebar_bg = M.theme.bar,
		inactive_titlebar_bg = M.theme.bar,
	}
	config.tab_max_width = 32
	config.colors = { tab_bar = M.tab_bar }

	if platform.is_mac then
		-- Native window controls sit above the tabs so moving the window has its own drag target.
		-- Changing this on a live window leaves a stale layout with no tab bar; open a new window.
		-- Match the terminal background without replacing native title-bar handling with
		-- integrated buttons and WezTerm's tab-strip drag path. The native alternative is a
		-- transparent titlebar whose text colour follows the system, not the scheme.
		config.window_decorations = "TITLE|RESIZE|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR"
		-- The former 0.6cell left border reserved space for traffic lights inside the tab strip.
		-- The former 6.5pt top border aligned the tabs with those integrated controls.
		-- Native decorations reserve their own space, so neither offset belongs here now.
		-- WezTerm still allows dragging from blank/status areas of the tab strip upstream;
		-- use the native title bar for movement (see docs/api-gotchas.md).
	elseif platform.is_windows then
		-- RESIZE alone leaves no way to move or close the window on Windows.
		config.window_decorations = "TITLE|RESIZE"
	end

	-- Dim unfocused panes only. Window-level dimming used set_config_overrides, which reloads
	-- the config mid-drag and stretches the frame.
	config.inactive_pane_hsb = M.theme.inactive_pane
end

return M
