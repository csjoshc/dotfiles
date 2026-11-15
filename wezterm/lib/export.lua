-- Save the focused pane's scrollback to a text file, so an agent's output can go into a handoff.
local wezterm = require("wezterm")
local platform = require("platform")
local util = require("util")

local M = {}

local function git(cwd, ...)
	local argv = { "git", "-C", cwd, ... }
	local ok, out
	if require("wsl").is_path(cwd) then ok, out = require("wsl").run(argv, cwd)
	else ok, out = wezterm.run_child_process(argv) end
	return ok and (out:gsub("%s+$", "")) or nil
end

-- <repo>/.agent-local/handoff, matching the handoff skill, or ~/.agent-local/handoff outside a
-- repo. The repo's local exclude file hides it from git, so a transcript is never committed.
local function export_dir(cwd)
	local root = cwd and git(cwd, "rev-parse", "--show-toplevel")
	if not root or root == "" then
		return platform.home .. "/.agent-local/handoff"
	end
	local exclude = git(cwd, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude")
	if exclude and git(cwd, "check-ignore", "-q", ".agent-local/handoff/x") == nil then
		local f = io.open(require("wsl").native_path(exclude), "a")
		if f then
			f:write("\n.agent-local/handoff/\n")
			f:close()
		end
	end
	return root .. "/.agent-local/handoff"
end

M.save_scrollback = wezterm.action_callback(function(window, pane)
	local cwd = util.pane_cwd(pane)
	local dir = export_dir(cwd)
	local ok, err = platform.mkdir_p(dir)
	if not ok then
		window:toast_notification("WezTerm", "Could not create " .. dir .. ": " .. tostring(err), nil, 5000)
		return
	end
	local text = pane:get_lines_as_text(pane:get_dimensions().scrollback_rows)
	text = text:gsub("%s+$", "") .. "\n"
	local path = string.format("%s/scrollback-%s.txt", dir, os.date("%Y%m%d-%H%M%S"))
	local f, open_err = io.open(require("wsl").native_path(path), "w")
	if not f then
		window:toast_notification("WezTerm", "Could not write " .. path .. ": " .. tostring(open_err), nil, 5000)
		return
	end
	f:write(text)
	f:close()
	wezterm.log_info("export: saved " .. path)
	-- macOS toasts arrive quietly in Notification Center, so also flash the path in the status bar
	-- and put it on the clipboard.
	local shown = path
	if path:sub(1, #platform.home) == platform.home then
		shown = "~" .. path:sub(#platform.home + 1)
	end
	wezterm.GLOBAL.flash_text = "saved " .. shown
	wezterm.GLOBAL.flash_until = os.time() + 8
	window:copy_to_clipboard(path)
	window:toast_notification("WezTerm", "Saved scrollback: " .. path, nil, 4000)
end)

return M
