-- Which OS we are on, and everything that differs by OS: the primary modifier, the shell, the
-- mouse open key, file helpers. Modules take these from here so no other file branches on the OS.
-- `detect(triple)` is pure so a test can load the config as another platform.
local wezterm = require("wezterm")

local M = {}

-- Windows uses Alt for Mac Cmd and preserves Ctrl and Shift. Mac Option word editing uses
-- Ctrl; Cmd+Option pane focus needs Alt+Ctrl+Shift to avoid Cmd+Ctrl resize (Alt+Ctrl).
-- Linux desktop keeps the Ctrl+Shift convention; WSL panes use the Windows GUI map.
local MAC_MODS = { CMD = "CMD", ["CMD|SHIFT"] = "CMD|SHIFT", ["CMD|OPT"] = "CMD|OPT", ["CMD|CTRL"] = "CMD|CTRL", OPT = "OPT", SHIFT = "SHIFT" }
local PC_MODS = { CMD = "CTRL|SHIFT", ["CMD|SHIFT"] = "CTRL|SHIFT|ALT", ["CMD|OPT"] = "CTRL|ALT", ["CMD|CTRL"] = "ALT|SHIFT", OPT = "ALT", SHIFT = "SHIFT" }
local WIN_MODS = { CMD = "ALT", ["CMD|SHIFT"] = "ALT|SHIFT", ["CMD|OPT"] = "ALT|CTRL|SHIFT", ["CMD|CTRL"] = "ALT|CTRL", OPT = "CTRL", SHIFT = "SHIFT" }
-- With Shift in the chord, WezTerm matches the shifted character ("{" for "["), so punctuation
-- binds by physical key off the Mac. Letters are case-folded and need nothing.
local PC_PHYS = { ["["] = "phys:LeftBracket", ["]"] = "phys:RightBracket", ["/"] = "phys:Slash" }

function M.detect(triple)
	local p = {}
	p.is_mac = triple:find("darwin") ~= nil
	p.is_windows = triple:find("windows") ~= nil
	p.mods = p.is_mac and MAC_MODS or (p.is_windows and WIN_MODS or PC_MODS)
	p.phys = p.is_mac and {} or PC_PHYS
	-- The key that opens a link on click and bypasses a TUI's mouse capture: Cmd on a Mac (TUIs
	-- cannot see it), Alt on Windows, Ctrl on Linux desktop. `open_mod` is the name
	-- window:keyboard_modifiers() reports, `bypass_mod` the config spelling.
	p.open_mod = p.is_mac and "SUPER" or (p.is_windows and "ALT" or "CTRL")
	p.bypass_mod = p.is_mac and "CMD" or (p.is_windows and "ALT" or "CTRL")
	p.home = wezterm.home_dir
	-- The GUI starts with /usr/bin:/bin on a Mac, where python3 is Apple's 3.9, so name the uv-managed
	-- interpreter utils/tools/python_runtime.py also names (tests/repo/python_runtime_test.py keeps them equal).
	-- Windows keeps the launcher name: a missing program hangs run_child_process there (api-gotchas.md).
	p.python = p.is_windows and "python" or (p.is_mac and p.home .. "/.local/bin/python3.12" or "/usr/bin/python3")
	return p
end

local me = M.detect(wezterm.target_triple)
for k, v in pairs(me) do
	M[k] = v
end

-- Windows: PowerShell 7 if installed, else the Windows PowerShell that ships with the OS. Probed
-- once; where.exe exits non-zero when pwsh is missing, which run_child_process reports as failure.
local shell_prog
function M.shell_prog()
	if shell_prog then
		return shell_prog
	end
	if M.is_windows then
		local ok, found = pcall(wezterm.run_child_process, { "where.exe", "pwsh.exe" })
		shell_prog = (ok and found) and { "pwsh.exe", "-NoLogo" } or { "powershell.exe", "-NoLogo" }
	else
		shell_prog = { "zsh" }
	end
	return shell_prog
end

local function powershell_quote(value)
	local quoted = "'" .. value:gsub("'", "''"):gsub("\u{2018}", "' + [char]0x2018 + '"):gsub("\u{2019}", "' + [char]0x2019 + '") .. "'"
	-- PowerShell normalizes smart quote tokens even inside single-quoted strings.
	return value:find("[\u{2018}\u{2019}]") and ("(" .. quoted .. ")") or quoted
end

-- argv that runs `command` in a new pane and keeps an interactive shell open after it exits.
function M.run_then_shell(command)
	if M.is_windows then
		local quoted = {}
		for i, arg in ipairs(command) do quoted[i] = powershell_quote(arg) end
		local argv = { table.unpack(M.shell_prog()) }
		argv[#argv + 1] = "-NoExit"
		argv[#argv + 1] = "-Command"
		argv[#argv + 1] = "& " .. table.concat(quoted, " ")
		return argv
	end
	if type(command) == "table" then command = wezterm.shell_join_args(command) end
	return { "zsh", "-ic", command .. "; exec zsh" }
end

-- True when `name` (a process basename) is a shell rather than a program worth cloning.
function M.is_shell(name)
	name = name:lower():gsub("%.exe$", "")
	return name:match("sh$") ~= nil or name == "powershell" or name == "cmd" or name == "nu"
end

-- Likely install paths for a CLI the GUI cannot find through its minimal PATH.
function M.bin_candidates(name)
	if M.is_windows then
		local out = {}
		for _, root in ipairs({ os.getenv("LOCALAPPDATA") and os.getenv("LOCALAPPDATA") .. "\\Microsoft\\WinGet\\Links",
			M.home .. "\\scoop\\shims", M.home .. "\\.cargo\\bin", M.home .. "\\.local\\bin" }) do
			out[#out + 1] = root .. "\\" .. name .. ".exe"
		end
		return out
	end
	return { "/opt/homebrew/bin/" .. name, "/usr/local/bin/" .. name, "/usr/bin/" .. name, M.home .. "/.local/bin/" .. name, M.home .. "/.cargo/bin/" .. name }
end

-- VS Code's binary. Code.exe is used directly on Windows: code.cmd only runs through cmd.exe.
function M.editor_candidates()
	if M.is_windows then
		local out = {}
		for _, root in ipairs({ os.getenv("LOCALAPPDATA") and os.getenv("LOCALAPPDATA") .. "\\Programs", os.getenv("ProgramFiles") }) do
			if root then
				out[#out + 1] = root .. "\\Microsoft VS Code\\Code.exe"
			end
		end
		return out
	end
	return { "/usr/local/bin/code", "/opt/homebrew/bin/code", "/usr/bin/code" }
end

-- `mkdir -p` without assuming coreutils. Returns ok, err like run_child_process.
function M.mkdir_p(dir)
	if require("wsl").is_path(dir) then return require("wsl").run({ "mkdir", "-p", dir }) end
	if M.is_windows then
		local argv = { table.unpack(M.shell_prog()) }
		for _, arg in ipairs({ "-NoProfile", "-NonInteractive", "-Command",
			"$ErrorActionPreference = 'Stop'; [System.IO.Directory]::CreateDirectory(" .. powershell_quote(dir) .. ") | Out-Null" }) do
			argv[#argv + 1] = arg
		end
		return wezterm.run_child_process(argv)
	end
	return wezterm.run_child_process({ "mkdir", "-p", dir })
end

-- Open a file with the OS default handler (text editor on a Mac).
function M.open_file_argv(path)
	if M.is_mac then
		return { "open", "-t", path }
	elseif M.is_windows then
		return { "cmd.exe", "/c", "start", "", (path:gsub("/", "\\")) }
	end
	return { "xdg-open", path }
end

-- The script that drops a pane's tint, by mux pane id (Unix only; Windows clears a status file).
function M.notify_clear_argv(pane_id)
	return { M.home .. "/.local/bin/wezterm-notify", "clear", tostring(pane_id) }
end

return M
