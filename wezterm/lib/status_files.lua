-- Agent status on Windows: one file per pane, "<kind>:<unix ts>" like the agent_status user var.
-- A hook on Windows has no tty to write escapes to, and ConPTY strips OSC 1337 anyway, so
-- notify.ps1 writes these files and agent_status.lua reads them on every tick. Pane ids on Windows
-- are GUI ids (no mux server), so $WEZTERM_PANE in the pane names the file directly.
local wezterm = require("wezterm")

local M = {}

-- WEZTERM_AGENT_STATUS_DIR overrides the location (tests). notify.ps1 uses the same default.
-- Forward slashes on purpose: Windows accepts them and the tests run on a Mac.
function M.dir()
	return os.getenv("WEZTERM_AGENT_STATUS_DIR") or ((os.getenv("LOCALAPPDATA") or wezterm.home_dir) .. "/wezterm-agent-status")
end

local function path_for(pane_id)
	return M.dir() .. "/" .. tostring(pane_id)
end

-- "waiting:<ts>" / "done:<ts>", or nil when the pane has no flag.
function M.read(pane_id)
	local f = io.open(path_for(pane_id), "r")
	if not f then
		return nil
	end
	local status = f:read("*l")
	f:close()
	if status and status:match("^%a+:%d+$") then
		return status
	end
	return nil
end

function M.clear(pane_id)
	os.remove(path_for(pane_id))
end

-- Pane ids restart from zero with the GUI, so a flag left by a closed pane would land on a new
-- one. Drop every file at startup.
function M.clear_all()
	local ok, entries = pcall(wezterm.read_dir, M.dir())
	if not ok or type(entries) ~= "table" then
		return
	end
	for _, path in ipairs(entries) do
		os.remove(path)
	end
end

return M
