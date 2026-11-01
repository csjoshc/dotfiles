-- Small helpers shared by the lib modules.
local wezterm = require("wezterm")
local M = {}

-- Newer builds return a Url object for a working directory, older ones a string.
function M.cwd_path(dir)
	if type(dir) == "userdata" or type(dir) == "table" then
		return dir.file_path
	end
	return dir
end

-- The pane's working directory as a plain path, or nil when the shell sent no OSC 7.
function M.pane_cwd(pane)
	local state = require("wsl").state(pane)
	if state and type(state.cwd) == "string" then return state.cwd end
	return M.cwd_path(pane:get_current_working_dir())
end

function M.exists(path)
	path = require("wsl").native_path(path)
	local f = io.open(path, "r")
	if f then
		f:close()
		return true
	end
	-- On Windows, io.open cannot open a directory, but WezTerm's read_dir can identify one.
	local ok, entries = pcall(wezterm.read_dir, path)
	return ok and type(entries) == "table"
end

-- The first path in `candidates` that exists, or nil.
function M.find_bin(candidates)
	for _, path in ipairs(candidates) do
		if M.exists(path) then
			return path
		end
	end
end

return M
