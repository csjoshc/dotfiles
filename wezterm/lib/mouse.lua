-- Double and triple click copy what WezTerm selected and confirm it with a toast.
local wezterm = require("wezterm")
local act = wezterm.action

local M = {}

-- Double and triple click copy the word or line WezTerm selected and confirm it. links.lua owns
-- the single click, so these are appended to its bindings, never assigned over them.
function M.apply(config)
	local function complete_selection(window, pane)
		window:perform_action(act.CompleteSelection("ClipboardAndPrimarySelection"), pane)
		if window:get_selection_text_for_pane(pane) ~= "" then
			window:toast_notification("WezTerm", "Copied selection to clipboard", nil, 1500)
		end
	end

	config.mouse_bindings = config.mouse_bindings or {}
	for _, streak in ipairs({ 2, 3 }) do
		table.insert(config.mouse_bindings, {
			event = { Up = { streak = streak, button = "Left" } },
			mods = "NONE",
			action = wezterm.action_callback(complete_selection),
		})
	end
end

return M
