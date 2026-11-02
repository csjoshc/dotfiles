-- Appearance: theme, font, tab bar look, window decorations, and dimming of whatever is not focused.
local wezterm = require("wezterm")
local platform = require("platform")

local M = {}

-- The renderer shares these colors so the pill caps meet the bar without visible seams.
M.tab_bar = {
	background = "#181825",
	active_tab = { bg_color = "#89b4fa", fg_color = "#11111b" },
	-- subtext0: dimmer than the terminal text so the blue active pill carries the focus.
	inactive_tab = { bg_color = "#45475a", fg_color = "#a6adc8" },
	inactive_tab_hover = { bg_color = "#585b70", fg_color = "#cdd6f4" },
	-- The fancy bar draws a divider between tabs; matching the bar hides it so only pills show.
	inactive_tab_edge = "#181825",
	inactive_tab_edge_hover = "#181825",
	new_tab = { bg_color = "#181825", fg_color = "#6c7086" },
	new_tab_hover = { bg_color = "#45475a", fg_color = "#cdd6f4" },
}

function M.apply(config)
	config.color_scheme = "Catppuccin Mocha"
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
	config.animation_fps = 60
	if platform.is_mac then
		-- Metal through wgpu; the OpenGL default is what makes fast scrolling look uneven.
		config.front_end = "WebGpu"
		config.webgpu_power_preference = "HighPerformance"
		-- Kun's 0.8 lets the wallpaper wash out the text; 0.95 keeps a hint of translucency.
		config.window_background_opacity = 0.95
		config.macos_window_background_blur = 20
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
		active_titlebar_bg = "#181825",
		inactive_titlebar_bg = "#181825",
	}
	config.tab_max_width = 32
	config.colors = { tab_bar = M.tab_bar }

	if platform.is_mac then
		-- Native window controls sit above the tabs so moving the window has its own drag target.
		-- Changing this on a live window leaves a stale layout with no tab bar; open a new window.
		-- Match the terminal background without replacing native title-bar handling with
		-- integrated buttons and WezTerm's tab-strip drag path.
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
	config.inactive_pane_hsb = { saturation = 0.7, brightness = 0.45 }
end

return M
