-- Windows counterpart of prune.lua. There is no mux server on Windows, so nothing prunes idle
-- shells, and a test run or an agent that opens windows leaves them until someone clicks through
-- the close prompt (57 empty shells after a few days away, 2026-10-26). Each tick a window checks
-- itself: when every pane has been a bare shell (no running command and no agent flag) for
-- IDLE_SECONDS without a break, and the window is neither focused nor the last one, its panes are
-- closed. PowerShell/cmd panes count as bare with no child process; a long in-process command
-- (Start-Sleep) looks idle, so keep the threshold long. Mac and Linux keep prune.lua; this module
-- is inert there.
local wezterm = require("wezterm")
local platform = require("platform")
local status_files = require("status_files")

local M = {}
M.IDLE_SECONDS = 30 * 60

-- Pure. panes: { { id = , idle = bool, flagged = bool }, ... } for one window; store: a table like
-- wezterm.GLOBAL that keeps "idle_since_<id>" across ticks. Returns true when the window should
-- close now. A pane that stops being idle resets its clock, so the wait is continuous.
function M.should_close(panes, store, now, focused, window_count)
	local all_idle = #panes > 0
	for _, p in ipairs(panes) do
		local key = "idle_since_" .. p.id
		if p.idle and not p.flagged then
			store[key] = store[key] or now
			if now - store[key] < M.IDLE_SECONDS then
				all_idle = false
			end
		else
			store[key] = nil
			all_idle = false
		end
	end
	return all_idle and not focused and window_count > 1
end

-- A shell with nothing running under it. Unknown means not idle.
-- WSL panes (the default domain, wsl.lua): the GUI only sees wsl.exe, so read the record wsl.zsh keeps;
-- `busy` is false only at the prompt. A record without it (a shell from before) stays unknown.
function M.bare_shell(pane)
	local wsl = require("wsl")
	if wsl.is_pane(pane) then
		local state = wsl.state(pane)
		return state ~= nil and state.busy == false
	end
	local ok, info = pcall(pane.get_foreground_process_info, pane)
	if not ok or not info or not info.name or not platform.is_shell(info.name) then
		return false
	end
	return next(info.children or {}) == nil
end

function M.apply()
	if not platform.is_windows then
		return
	end
	wezterm.on("update-status", function(window)
		local ok, err = pcall(function()
			local panes = {}
			for _, tab in ipairs(window:mux_window():tabs()) do
				for _, p in ipairs(tab:panes()) do
					local id = p:pane_id()
					panes[#panes + 1] = { id = id, idle = M.bare_shell(p), flagged = status_files.read(id) ~= nil, pane = p }
				end
			end
			if M.should_close(panes, wezterm.GLOBAL, os.time(), window:is_focused(), #wezterm.mux.all_windows()) then
				wezterm.log_info(string.format("idle_windows: closing window %d, %d idle shell pane(s)", window:window_id(), #panes))
				for _, p in ipairs(panes) do
					window:perform_action(wezterm.action.CloseCurrentPane({ confirm = false }), p.pane)
				end
			end
		end)
		if not ok then
			wezterm.log_error("idle_windows: " .. tostring(err))
		end
	end)
end

return M
