-- Native Windows GUI operations for panes in a Linux WSL domain.
local wezterm = require("wezterm")
local source_distro, source_root
if (wezterm.target_triple or ""):find("windows") then
	local source = io.open(wezterm.config_dir .. "/wsl-source", "r")
	if source then
		source_distro, source_root = source:read("*l", "*l")
		source:close()
	end
end
local M = { distribution = source_distro or os.getenv("WEZTERM_WSL_DISTRO") or "Ubuntu-24.04" }

local function windows()
	return require("platform").is_windows
end

function M.is_path(path)
	return windows() and type(path) == "string" and path:sub(1, 1) == "/" and path:sub(1, 2) ~= "//"
end

function M.is_pane(pane)
	if not windows() or type(pane.get_domain_name) ~= "function" then return false end
	return pane:get_domain_name() == "WSL:" .. M.distribution
end

function M.linux_path(path)
	local normalized = path:gsub("\\", "/")
	local drive, rest = normalized:match("^(%a):/(.*)$")
	if drive then return "/mnt/" .. drive:lower() .. "/" .. rest end
	local host, distro, linux = normalized:match("^//([^/]+)/([^/]+)(/.*)$")
	if (host == "wsl.localhost" or host == "wsl$") and distro:lower() == M.distribution:lower() then
		return linux
	end
	return normalized
end

function M.native_path(path)
	if windows() and type(path) == "string" and path:sub(1, 2) == "//" then
		return (path:gsub("/", "\\"))
	end
	if M.is_path(path) then
		-- DrvFS paths can be inaccessible via the WSL UNC server from Windows.
		local drive, rest = path:match("^/mnt/(%a)(/.*)$")
		if drive then return drive:upper() .. ":" .. rest:gsub("/", "\\") end
		return "\\\\wsl.localhost\\" .. M.distribution .. path:gsub("/", "\\")
	end
	return path
end

local function helper_path()
	if source_root then return M.script_path("wsl_bridge.py") end
	local source = assert(package.searchpath("wsl", package.path)):gsub("\\", "/")
	return M.linux_path((source:gsub("/lib/wsl.lua$", "/wsl_bridge.py")))
end

function M.script_path(relative)
	if source_root then return source_root .. "/wezterm/" .. relative end
	return M.linux_path(wezterm.config_dir .. "/" .. relative)
end

function M.command(operation, ...)
	local status_dir = require("status_files").dir()
	local argv = { "wsl.exe", "--distribution", M.distribution, "--exec", "/usr/bin/env",
		"WEZTERM_AGENT_STATUS_DIR=" .. M.linux_path(status_dir), "/usr/bin/python3", helper_path(), operation }
	for _, arg in ipairs({ ... }) do argv[#argv + 1] = tostring(arg) end
	return argv
end

function M.call(operation, ...)
	return wezterm.run_child_process(M.command(operation, ...))
end

function M.run(argv, cwd)
	local args = { cwd or "~" }
	for _, arg in ipairs(argv) do args[#args + 1] = arg end
	return M.call("run", table.unpack(args))
end

function M.state_for_id(id)
	if type(id) ~= "number" then return nil end
	local file = io.open(require("status_files").dir() .. "/pane-" .. id .. ".json", "r")
	if not file then return nil end
	local text = file:read("*a"); file:close()
	local ok, state = pcall(wezterm.json_parse, text)
	return ok and type(state) == "table" and state or nil
end

function M.state(pane)
	return M.is_pane(pane) and M.state_for_id(pane:pane_id()) or nil
end

function M.clear_status(id)
	if M.state_for_id(tonumber(id)) then
		wezterm.background_child_process(M.command("notify", "clear", id))
	end
end

function M.foreground(pane)
	if not M.state(pane) then return nil end
	local ok, out = M.call("foreground", pane:pane_id())
	if not ok then wezterm.log_error("WSL foreground: " .. tostring(out)); return nil end
	local parsed, argv = pcall(wezterm.json_parse, out)
	return parsed and type(argv) == "table" and #argv > 0 and argv or nil
end

function M.configure(config, default_prog)
	config.wsl_domains = { { name = "WSL:" .. M.distribution, distribution = M.distribution,
		default_cwd = "~", default_prog = default_prog or { "/usr/bin/zsh", "-l" } } }
	config.default_domain = "WSL:" .. M.distribution
	-- These variables must cross the Windows/WSL boundary for each newly spawned pane.
	local inherited = os.getenv("WSLENV") or ""
	config.set_environment_variables = {
		WSLENV = inherited .. ":WEZTERM_PANE:WEZTERM_AGENT_STATUS_DIR/p:WEZTERM_WSL_BRIDGE",
		WEZTERM_AGENT_STATUS_DIR = require("status_files").dir(),
		WEZTERM_WSL_BRIDGE = helper_path(),
	}
	config.launch_menu = { { label = "PowerShell 7 (Windows maintenance)",
		args = require("platform").shell_prog(), domain = { DomainName = "local" } } }
end

return M
