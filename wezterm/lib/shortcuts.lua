-- Key bindings and the Cmd+/ helper (iTerm2-style ergonomics; Kun's config has no keybindings).
-- One table, written in Mac chords; platform.mods maps each chord to Windows/Linux, so every
-- shortcut exists on every OS and the helper never drifts from the bindings.
-- Word and delete keys send the bytes iTerm2's "Natural Text Editing" preset does, which zsh's
-- default emacs keymap understands.
local wezterm = require("wezterm")
local platform = require("platform")
local act = wezterm.action
local BROADCAST = require("broadcast").TOGGLE_KEY

local M = {}

-- `actions` are built elsewhere: { fan_out, clone_right, clone_down, close_pane,
-- save_scrollback, jump_to_next_agent, toggle_broadcast }. A frontend that is not native
-- WezTerm (tmux_frontend.lua) passes `override` (behavior id -> action) and `default_keys`
-- (behavior id -> { {key, action} }), keeping these chords and records the only key list.
function M.apply(config, actions)
	local override = actions.override or {}
	-- One bypass modifier: a TUI that captures the mouse still lets this key's clicks through.
	config.bypass_mouse_reporting_modifiers = platform.bypass_mod

	local keys, help, records = {}, {}, {}

	-- `mac_mods` is a Mac chord (CMD, CMD|SHIFT, CMD|OPT, CMD|CTRL, OPT, SHIFT); the bound chord is
	-- its platform translation. `only` restricts a binding to one OS (a value in platform).
	-- An override of `false` leaves the chord unbound for a frontend with no such concept; a native
	-- action of `false` binds it only where a frontend supplies one.
	local function bind(behavior, group, mac_mods, key, desc, action, only)
		if (only and not platform[only]) or override[behavior] == false or (action == false and not override[behavior]) then
			return
		end
		action = override[behavior] or action
		desc = (actions.descriptions or {})[behavior] or desc
		assert(action, "missing native action for " .. behavior)
		local mods = assert(platform.mods[mac_mods], "no platform mapping for " .. mac_mods)
		keys[#keys + 1] = { key = platform.phys[key] or key, mods = mods, action = action }
		records[#records + 1] = { id = behavior, group = group, mods = mods, key = platform.phys[key] or key, desc = desc, status = (actions.statuses or {})[behavior] or "configured",
			bindings = { { key = platform.phys[key] or key, mods = mods } } }
		help[#help + 1] = { id = "bound:" .. behavior, group = group, mods = mods, key = key, desc = desc }
	end

	-- iTerm2's stock Cmd+arrows switch tabs; line start/end stay on Ctrl+A / Ctrl+E.
	bind("tab.previous", "Tabs", "CMD", "LeftArrow", "Previous tab", act.ActivateTabRelative(-1))
	bind("tab.next", "Tabs", "CMD", "RightArrow", "Next tab", act.ActivateTabRelative(1))
	-- WezTerm has no drag-to-reorder for tabs; blank/status areas still drag the window.
	bind("tab.move_left", "Tabs", "CMD|SHIFT", "LeftArrow", "Move tab left", act.MoveTabRelative(-1))
	bind("tab.move_right", "Tabs", "CMD|SHIFT", "RightArrow", "Move tab right", act.MoveTabRelative(1))
	-- R is unusable on Windows: the NVIDIA overlay claims Alt+R and Alt+Shift+R itself
	-- (RegisterHotKey wins before WezTerm; probes 2026-10-27). L labels the tab.
	bind("tab.rename", "Tabs", "CMD|SHIFT", "l", "Rename tab", act.PromptInputLine({
		description = "Tab name (empty to reset)",
		action = wezterm.action_callback(function(window, _, line)
			if line then
				window:active_tab():set_title(line)
			end
		end),
	}))
	-- iTerm2 closes the window here; WezTerm has no close-window action, so close the tab.
	bind("tab.close", "Tabs", "CMD|SHIFT", "w", "Close tab immediately", act.CloseCurrentTab({ confirm = false }))

	bind("pane.split_right", "Panes", "CMD", "d", "Split side by side", act.SplitHorizontal({ domain = "CurrentPaneDomain" }))
	bind("pane.split_down", "Panes", "CMD|SHIFT", "d", "Split stacked", act.SplitVertical({ domain = "CurrentPaneDomain" }))
	bind("pane.clone_right", "Panes", "CMD", "e", "Split side by side, same program in a new git worktree", actions.clone_right)
	bind("pane.clone_down", "Panes", "CMD|SHIFT", "e", "Split stacked, same program in a new git worktree", actions.clone_down)
	bind("pane.fan_out", "Panes", "CMD|SHIFT", "g", "Fan out into an even grid", actions.fan_out)
	bind("pane.previous", "Panes", "CMD", "[", "Previous pane", act.ActivatePaneDirection("Prev"))
	bind("pane.next", "Panes", "CMD", "]", "Next pane", act.ActivatePaneDirection("Next"))
	bind("pane.focus_left", "Panes", "CMD|OPT", "LeftArrow", "Focus pane to the left", act.ActivatePaneDirection("Left"))
	bind("pane.focus_right", "Panes", "CMD|OPT", "RightArrow", "Focus pane to the right", act.ActivatePaneDirection("Right"))
	bind("pane.focus_up", "Panes", "CMD|OPT", "UpArrow", "Focus pane above", act.ActivatePaneDirection("Up"))
	bind("pane.focus_down", "Panes", "CMD|OPT", "DownArrow", "Focus pane below", act.ActivatePaneDirection("Down"))
	-- Jump to any pane by letter; the Shift variant swaps it with the focused pane.
	bind("pane.pick", "Panes", "CMD", "j", "Jump to a pane by letter", act.PaneSelect({ alphabet = "abcdefgh" }))
	bind("pane.swap", "Panes", "CMD|SHIFT", "j", "Swap with a pane by letter", act.PaneSelect({ alphabet = "abcdefgh", mode = "SwapWithActive" }))
	bind("pane.resize_left", "Panes", "CMD|CTRL", "LeftArrow", "Resize pane leftwards", act.AdjustPaneSize({ "Left", 5 }))
	bind("pane.resize_right", "Panes", "CMD|CTRL", "RightArrow", "Resize pane rightwards", act.AdjustPaneSize({ "Right", 5 }))
	bind("pane.resize_up", "Panes", "CMD|CTRL", "UpArrow", "Resize pane upwards", act.AdjustPaneSize({ "Up", 3 }))
	bind("pane.resize_down", "Panes", "CMD|CTRL", "DownArrow", "Resize pane downwards", act.AdjustPaneSize({ "Down", 3 }))
	-- Break the focused pane out into its own tab (tmux's prefix+!).
	bind("pane.to_tab", "Panes", "CMD|SHIFT", "b", "Break pane out into its own tab", wezterm.action_callback(function(_, pane)
		local tab = pane:move_to_new_tab()
		tab:activate()
	end))
	bind("pane.to_window", "Panes", "CMD|SHIFT", "n", "Move pane to new window", actions.move_pane_to_new_window)
	bind("scrollback.save_handoff", "Panes", "CMD|SHIFT", "s", "Save scrollback to .agent-local/handoff/ and copy absolute path; a full-screen app saves only the visible page", actions.save_scrollback)
	bind("pane.zoom", "Panes", "CMD|SHIFT", "Enter", "Zoom pane (toggle)", act.TogglePaneZoomState)
	-- Default Cmd+W closes the whole tab; iTerm2 closes just the pane.
	bind("pane.close", "Panes", "CMD", "w", "Close pane; an agent exits first", actions.close_pane)
	-- Herdr's reviewr plugin only. Not R: the NVIDIA overlay owns Alt+Shift+R on Windows (above).
	bind("review.toggle", "Panes", "CMD|SHIFT", "v", "Toggle the reviewr diff pane (Herdr plugin)", false)
	-- Herdr's agentglass plugin only (docs/agentglass.md). P for pane; Herdr's own key is prefix+i.
	bind("pane.inspect", "Panes", "CMD", "p", "Toggle the agentglass inspector split (Herdr plugin)", false)

	-- Herdr spaces and native workspaces; Cmd+Left/Right walk tabs, Cmd+Up/Down walk agents.
	bind("space.previous", "Window", "CMD|SHIFT", "UpArrow", "Previous space (workspace)", act.SwitchWorkspaceRelative(-1))
	bind("space.next", "Window", "CMD|SHIFT", "DownArrow", "Next space (workspace)", act.SwitchWorkspaceRelative(1))
	bind("window.fullscreen", "Window", "CMD", "Enter", "Toggle fullscreen", act.ToggleFullScreen)
	bind("scrollback.clear", "Window", "CMD", "k", "Clear scrollback", act.ClearScrollback("ScrollbackAndViewport"))
	bind("window.appearance", "Window", "CMD|SHIFT", "t", "Toggle light and dark mode", require("look").toggle)

	-- Word and delete keys send the bytes iTerm2's "Natural Text Editing" preset does, which
	-- zsh's emacs keymap understands. Windows maps word deletion to Ctrl+Backspace; its
	-- WSL hook handles Ctrl+arrows in zsh without intercepting them in full-screen programs.
	bind("editing.delete_line_start", "Editing", "CMD", "Backspace", "Delete to line start", act.SendString("\x15"))
	bind("editing.word_back", "Editing", "OPT", "LeftArrow", "Word back", act.SendString("\x1bb"), "is_mac")
	bind("editing.word_forward", "Editing", "OPT", "RightArrow", "Word forward", act.SendString("\x1bf"), "is_mac")
	-- ConPTY consumes ESC+DEL before WSL sees it; Ctrl+W invokes the same zsh widget.
	bind("editing.delete_word", "Editing", "OPT", "Backspace", "Delete previous word", act.SendString(platform.is_windows and "\x17" or "\x1b\x7f"))
	if platform.is_windows then
		-- WSL zsh owns these, leaving Ctrl+arrows intact for full-screen programs.
		for _, entry in ipairs({ { "LeftArrow", "Word back", "editing.word_back" }, { "RightArrow", "Word forward", "editing.word_forward" } }) do
			records[#records + 1] = { id = entry[3], group = "Editing", mods = "CTRL", key = entry[1], desc = entry[2], status = "shell-configured", requires = { "WSL zsh hook" } }
			help[#help + 1] = { id = "shell:" .. entry[1], group = "Editing", mods = "CTRL", key = entry[1], desc = entry[2] }
		end
	end
	-- CSI-u preserves Shift+Enter for OMP's multiline composer; plain Return stays untouched.
	bind("editing.newline", "Editing", "SHIFT", "Enter", "Insert newline in OMP", act.SendString("\x1b[13;2u"))

	-- Herdr walks its agent sidebar, every space included; the other frontends have no agent order,
	-- so Down jumps by attention and Up stays unbound there.
	bind("agent.previous", "Agents", "CMD", "UpArrow", "Previous agent in the sidebar", false)
	bind("agent.jump", "Agents", "CMD", "DownArrow", "Jump to the next agent that needs you (waiting, failed, then done)", actions.jump_to_next_agent)
	bind("pane.broadcast", "Agents", BROADCAST.mac_mods, BROADCAST.key, "Broadcast typing to every pane in the tab (toggle)", actions.toggle_broadcast)

	-- A WezTerm default you rely on, listed in the helper. { mac, linux, windows } spellings.
	-- Windows defaults use Ctrl+Shift, so `alt` rebinds the Cmd ones there as Alt+key.
	local W = platform.is_windows
	local function default_key(behavior, shown, desc, alt)
		alt = (actions.default_keys or {})[behavior] or alt
		local native = {}
		for _, k in ipairs(alt or {}) do native[#native + 1] = { key = k[1], mods = platform.mods.CMD } end
		records[#records + 1] = { id = behavior, group = "WezTerm", desc = desc,
			shown = platform.is_mac and shown[1] or (W and shown[3] or shown[2]), bindings = native,
			status = #native > 0 and "configured" or "default-unverified" }
		help[#help + 1] = { id = "default:" .. behavior, group = "WezTerm", desc = desc,
			shown = platform.is_mac and shown[1] or (W and shown[3] or shown[2]) }
		for _, k in ipairs(alt or {}) do
			keys[#keys + 1] = { key = k[1], mods = platform.mods.CMD, action = k[2] }
		end
	end

	-- New tabs and windows open WSL even from a PowerShell maintenance pane.
	local wsl = W and { DomainName = "WSL:" .. require("wsl").distribution }
	local tabs = {}
	for n = 1, W and 9 or 0 do
		tabs[n] = { tostring(n), act.ActivateTab(n == 9 and -1 or n - 1) }
	end
	default_key("tab.new", { "⌘T", "Ctrl+Shift+T", "Alt+T" }, "New tab, in the same directory", W and { { "t", act.SpawnTab(wsl) } })
	default_key("window.new", { "⌘N", "Ctrl+Shift+N", "Alt+N" }, "New window", W and { { "n", act.SpawnCommandInNewWindow({ domain = wsl }) } })
	default_key("tab.select", { "⌘1-9", "Ctrl+Shift+1-9", "Alt+1-9" }, "Jump to tab 1 to 9", tabs)
	default_key("scrollback.search", { "⌘F", "Ctrl+Shift+F", "Alt+F" }, "Search the scrollback", W and { { "f", act.Search("CurrentSelectionOrEmptyString") } })
	default_key("clipboard.copy_paste", { "⌘C ⌘V", "Ctrl+Shift+C Ctrl+Shift+V", "Alt+C Alt+V" }, "Copy and paste",
		W and { { "c", act.CopyTo("Clipboard") }, { "v", act.PasteFrom("Clipboard") } })
	default_key("font.size", { "⌘= ⌘- ⌘0", "Ctrl+= Ctrl+- Ctrl+0", "Alt+= Alt+- Alt+0" }, "Font size bigger, smaller, reset",
		W and { { "=", act.IncreaseFontSize }, { "-", act.DecreaseFontSize }, { "0", act.ResetFontSize } })
	default_key("selection.copy_mode", { "⌃⇧X", "Ctrl+Shift+X", "Ctrl+Shift+X" }, "Copy mode (select text with the keyboard)")
	default_key("selection.quick_select", { "⌃⇧Space", "Ctrl+Shift+Space", "Ctrl+Shift+Space" }, "Quick select (copy a path, hash or URL)")
	default_key("help.command_palette", { "⌃⇧P", "Ctrl+Shift+P", "Ctrl+Shift+P" }, "Command palette (every action)")

	-- The shortcut helper. Built last so it can list itself; selecting a row just closes it.
	local HELP_KEY = { mods = platform.mods.CMD, key = "/" }
	help[#help + 1] = {
		id = "bound:help.shortcuts",
		group = "Help",
		mods = HELP_KEY.mods,
		key = HELP_KEY.key,
		desc = "Show this shortcut list",
	}
	records[#records + 1] = { id = "help.shortcuts", group = "Help", mods = HELP_KEY.mods, key = platform.phys[HELP_KEY.key] or HELP_KEY.key,
		desc = "Show this shortcut list", status = "configured", bindings = { { mods = HELP_KEY.mods, key = platform.phys[HELP_KEY.key] or HELP_KEY.key } } }
	HELP_KEY.key = platform.phys[HELP_KEY.key] or HELP_KEY.key

	local MOD_ORDER = { "CTRL", "OPT", "ALT", "SHIFT", "CMD" }
	local MOD_SHOWN = platform.is_mac and { CTRL = "⌃", OPT = "⌥", ALT = "⌥", SHIFT = "⇧", CMD = "⌘" }
		or { CTRL = "Ctrl+", OPT = "Alt+", ALT = "Alt+", SHIFT = "Shift+", CMD = "Win+" }
	local KEY_SHOWN = { LeftArrow = "←", RightArrow = "→", UpArrow = "↑", DownArrow = "↓", Enter = "⏎", Backspace = "⌫" }

	local function shown_key(entry)
		if entry.shown then
			return entry.shown
		end
		local present = {}
		for m in entry.mods:gmatch("[^|]+") do
			present[m] = true
		end
		local out = ""
		for _, m in ipairs(MOD_ORDER) do
			if present[m] then
				out = out .. MOD_SHOWN[m]
			end
		end
		return out .. (KEY_SHOWN[entry.key] or entry.key:upper())
	end

	local function pad(text, width)
		return text .. string.rep(" ", math.max(0, width - utf8.len(text)))
	end

	local HELP_GROUPS = { "Panes", "Tabs", "Agents", "Window", "Editing", "Help", "WezTerm" }
	local HELP_COLORS = require("look").theme.help
	-- Windows chords spell out "Ctrl+Shift+C Ctrl+Shift+V", so the key column is wider there.
	local KEY_COLUMN = platform.is_mac and 10 or 27

	local function help_choices()
		local rows = {}
		for index, entry in ipairs(help) do
			rows[#rows + 1] = { entry = entry, index = index }
		end
		local function group_rank(group)
			for i, name in ipairs(HELP_GROUPS) do
				if name == group then
					return i
				end
			end
			return #HELP_GROUPS + 1
		end
		table.sort(rows, function(a, b)
			local ra, rb = group_rank(a.entry.group), group_rank(b.entry.group)
			if ra ~= rb then
				return ra < rb
			end
			return a.index < b.index
		end)
		local choices = {}
		for _, row in ipairs(rows) do
			local e = row.entry
			choices[#choices + 1] = {
				id = e.id,
				label = wezterm.format({
					{ Foreground = { Color = HELP_COLORS.group } },
					{ Text = pad(e.group, 9) },
					{ Foreground = { Color = HELP_COLORS.keys } },
					{ Attribute = { Intensity = "Bold" } },
					{ Text = pad(shown_key(e), KEY_COLUMN) },
					"ResetAttributes",
					{ Foreground = { Color = HELP_COLORS.desc } },
					{ Text = e.desc },
					"ResetAttributes",
				}),
			}
		end
		return choices
	end

	keys[#keys + 1] = {
		key = HELP_KEY.key,
		mods = HELP_KEY.mods,
		action = act.InputSelector({
			title = "Shortcuts",
			description = "Your shortcuts.  Type to filter, Esc to close.",
			fuzzy = true,
			fuzzy_description = "Filter: ",
			choices = help_choices(),
			action = wezterm.action_callback(function() end),
		}),
	}

	if platform.is_windows then
		-- Keep unshifted Ctrl input for zsh rather than the native font aliases.
		for _, entry in ipairs({ { "=", "equals" }, { "-", "minus" }, { "0", "zero" }, { "+", "plus" } }) do
			local key = entry[1]
			records[#records + 1] = { id = "font.disable_ctrl_" .. entry[2], group = "Editing", mods = "CTRL", key = key,
				desc = "Disable native font alias; leave Ctrl input for zsh", status = "disabled", bindings = { { mods = "CTRL", key = key } } }
			keys[#keys + 1] = { key = key, mods = "CTRL", action = act.DisableDefaultAssignment }
		end
	end
	config.keys = keys
	local described = 0
	for _, row in ipairs(records) do
		local key = row.key and row.key:gsub("phys:LeftBracket", "["):gsub("phys:RightBracket", "]"):gsub("phys:Slash", "/")
		if row.status == "configured" and row.shown then
			local chords = {}
			for _, binding in ipairs(row.bindings) do chords[#chords + 1] = shown_key(binding) end
			row.chord = table.concat(chords, " / ")
		else
			row.chord = shown_key({ shown = row.shown, mods = row.mods, key = key })
		end
		row.description, row.desc, row.shown = row.desc, nil, nil
		row.requires = row.requires or {}
		described = described + #(row.bindings or {})
		assert(row.id and row.id ~= "", "binding without behavior id")
	end
	assert(described == #keys, "every configured key must have an exported behavior")
	return records
end

return M
