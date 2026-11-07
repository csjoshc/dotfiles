local wezterm = require("wezterm")
local platform = require("platform")
local M = {}

function M.selected()
	if wezterm.GLOBAL.dotfiles_frontend then return wezterm.GLOBAL.dotfiles_frontend end
	local selected = os.getenv("WEZTERM_FRONTEND")
	if wezterm.GLOBAL.tmux_frontend ~= nil then
		selected = wezterm.GLOBAL.tmux_frontend and "tmux" or "native"
		wezterm.GLOBAL.tmux_frontend = nil
	elseif not selected or selected == "" then
		selected = nil
		local file = io.open(wezterm.config_dir .. "/frontend", "r")
		if file then
			selected = file:read("*a"):match("^%s*(.-)%s*$")
			file:close()
		else
			local native = io.open(wezterm.config_dir .. "/native", "r")
			if native then native:close(); selected = "native" end
		end
	end
	if not selected then selected = (platform.is_mac or platform.is_windows) and "herdr" or "native" end
	if selected ~= "herdr" and selected ~= "tmux" and selected ~= "native" then
		error("unknown frontend: " .. tostring(selected) .. "; choose herdr, tmux or native")
	end
	wezterm.GLOBAL.dotfiles_frontend = selected
	return selected
end

return M
