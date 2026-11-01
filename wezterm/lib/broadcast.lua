-- Broadcast input (tmux's synchronize-panes): while it is on, what you type in one pane also goes
-- to every other pane in the same tab. WezTerm has no catch-all key handler, so a key table binds
-- every key we want mirrored and sends the bytes to each pane itself. Keys it does not list (Cmd
-- shortcuts, function keys) fall through to the normal bindings and reach the focused pane only.
local wezterm = require("wezterm")
local platform = require("platform")
local act = wezterm.action

local M = {}

local TABLE = "broadcast"
local OFF = -1
local BG, FG = "#f38ba8", "#11111b"

-- Flat key: GLOBAL cannot update nested tables in place. Value is the tab id being broadcast to.
local function state_key(window_id)
	return "broadcast_tab_" .. window_id
end

local function target_tab(window_id)
	local id = wezterm.GLOBAL[state_key(window_id)]
	return id ~= nil and id ~= OFF and id or nil
end

function M.is_on(window)
	return target_tab(window:window_id()) ~= nil
end

-- Used by the tab title, which only gets ids, not a window object.
function M.marks_tab(window_id, tab_id)
	return target_tab(window_id) == tab_id
end

local function flash(text)
	wezterm.GLOBAL.flash_text = text
	wezterm.GLOBAL.flash_until = os.time() + 4
end

local function stop(window, pane)
	wezterm.GLOBAL[state_key(window:window_id())] = OFF
	window:perform_action(act.ClearKeyTableStack, pane)
end

-- Run `fn` on every pane of the broadcast tab. If you have switched tabs since turning it on, it
-- turns itself off and acts on the focused pane only: typing must never leak into another tab.
local function each_target(window, pane, fn)
	local panes = { pane }
	local tab = window:active_tab()
	if target_tab(window:window_id()) == tab:tab_id() then
		panes = tab:panes()
	else
		stop(window, pane)
	end
	for _, p in ipairs(panes) do
		local ok, err = pcall(fn, p)
		if not ok then
			wezterm.log_warn("broadcast: pane skipped: " .. tostring(err))
		end
	end
end

local function send(text)
	return wezterm.action_callback(function(window, pane)
		each_target(window, pane, function(p)
			p:send_text(text)
		end)
	end)
end

local paste = wezterm.action_callback(function(window, pane)
	each_target(window, pane, function(p)
		window:perform_action(act.PasteFrom("Clipboard"), p)
	end)
end)

M.toggle = wezterm.action_callback(function(window, pane)
	if M.is_on(window) then
		stop(window, pane)
		flash("broadcast off")
		return
	end
	local tab = window:active_tab()
	if #tab:panes() < 2 then
		flash("broadcast: no other pane in this tab")
		return
	end
	wezterm.GLOBAL[state_key(window:window_id())] = tab:tab_id()
	window:perform_action(act.ActivateKeyTable({ name = TABLE, one_shot = false }), pane)
	flash("broadcast on")
end)

-- Reconcile from update-status. A tab switch must end the broadcast even before the next
-- keypress. A missing key table is not off: config reload pops it; copy mode must keep it.
function M.sync(window, pane)
	local wid = window:window_id()
	local target = target_tab(wid)
	if not target then
		return
	end
	local ok, tab_id, table_name = pcall(function()
		return window:active_tab():tab_id(), window:active_key_table()
	end)
	if not ok then
		return
	end
	if tab_id ~= target then
		stop(window, pane)
		return
	end
	if table_name == nil then
		window:perform_action(act.ActivateKeyTable({ name = TABLE, one_shot = false }), pane)
	end
end

-- Right-status items for the red badge, empty when off.
function M.badge_items(window)
	if not M.is_on(window) then
		return {}
	end
	return {
		{ Background = { Color = BG } },
		{ Foreground = { Color = FG } },
		{ Attribute = { Intensity = "Bold" } },
		{ Text = " \u{25cf} BROADCAST " },
		"ResetAttributes",
		{ Text = " " },
	}
end

-- Physical keys on a US layout: { name, plain, shifted }. Physical (phys:) names keep matching exact
-- whatever the keyboard produces; the cost is that the bytes sent assume US-ANSI.
-- An ordered list, not a map: WezTerm names each callback by registration order, and pairs() order
-- changes on every config load, so a map remapped punctuation after a reload (space typed as "=").
local PUNCTUATION = {
	{ "Minus", "-", "_" },
	{ "Equal", "=", "+" },
	{ "LeftBracket", "[", "{" },
	{ "RightBracket", "]", "}" },
	{ "Backslash", "\\", "|" },
	{ "Semicolon", ";", ":" },
	{ "Quote", "'", '"' },
	{ "Comma", ",", "<" },
	{ "Period", ".", ">" },
	{ "Slash", "/", "?" },
	{ "Grave", "`", "~" },
	{ "Space", " ", " " },
}
local SHIFTED_DIGITS = ")!@#$%^&*("

-- Keys that are not text. Same bytes WezTerm sends, so a shell or an agent cannot tell the difference.
local SPECIAL = {
	{ "Enter", "NONE", "\r" },
	{ "Tab", "NONE", "\t" },
	{ "Tab", "SHIFT", "\27[Z" },
	{ "Backspace", "NONE", "\127" },
	{ "Escape", "NONE", "\27" },
	{ "UpArrow", "NONE", "\27[A" },
	{ "DownArrow", "NONE", "\27[B" },
	{ "RightArrow", "NONE", "\27[C" },
	{ "LeftArrow", "NONE", "\27[D" },
	{ "Home", "NONE", "\27[H" },
	{ "End", "NONE", "\27[F" },
	{ "PageUp", "NONE", "\27[5~" },
	{ "PageDown", "NONE", "\27[6~" },
	{ "Delete", "NONE", "\27[3~" },
	-- Same bytes as the Option editing keys in shortcuts.lua.
	{ "LeftArrow", "ALT", "\27b" },
	{ "RightArrow", "ALT", "\27f" },
	{ "Backspace", "ALT", "\27\127" },
	{ "Space", "CTRL", "\0" },
}

-- Written as a Mac chord; shortcuts.lua and the key table both bind its platform translation.
M.TOGGLE_KEY = { mac_mods = "CMD", mods = platform.mods.CMD, key = "b" }

function M.apply(config)
	local keys = {}
	local function add(key, mods, action)
		keys[#keys + 1] = { key = key, mods = mods, action = action }
	end

	for byte = string.byte("a"), string.byte("z") do
		local lower = string.char(byte)
		local phys = "phys:" .. lower:upper()
		add(phys, "NONE", send(lower))
		add(phys, "SHIFT", send(lower:upper()))
		add(phys, "CTRL", send(string.char(byte - 96)))
	end
	for digit = 0, 9 do
		local phys = "phys:" .. digit
		add(phys, "NONE", send(tostring(digit)))
		add(phys, "SHIFT", send(SHIFTED_DIGITS:sub(digit + 1, digit + 1)))
	end
	for _, entry in ipairs(PUNCTUATION) do
		add("phys:" .. entry[1], "NONE", send(entry[2]))
		add("phys:" .. entry[1], "SHIFT", send(entry[3]))
	end
	for _, entry in ipairs(SPECIAL) do
		add(entry[1], entry[2], send(entry[3]))
	end

	add("v", platform.mods.CMD, paste)
	if platform.is_mac then
		add("Backspace", "CMD", send("\21"))
	end
	-- The toggle key lives here too so turning it off never depends on key fallthrough.
	add(M.TOGGLE_KEY.key, M.TOGGLE_KEY.mods, M.toggle)

	config.key_tables = config.key_tables or {}
	config.key_tables[TABLE] = keys
end

return M
