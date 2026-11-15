-- Loads the production config twice, once as macOS and once as Windows, and checks that Windows
-- gets the same shortcuts and behaviours (minus the four zsh editing keys). Runs on a Mac:
-- platform.detect() is pure, so the Windows branch is exercised by swapping the detected triple.
--   wezterm --config-file $PWD/tests/windows_test.lua show-keys 2>&1 | grep -E "WINDOWS TEST|FAIL"
local wezterm = require("wezterm")
local root = wezterm.config_file:gsub("\\", "/"):gsub("/tests/[^/]*$", "")
package.path = root .. "/lib/?.lua;" .. package.path

local LIBS = { "platform", "util", "status_files", "look", "session", "agent_status", "panes", "export", "broadcast", "shortcuts", "links", "mouse", "prune", "idle_windows" }
local real_on = wezterm.on
local real_action_callback = wezterm.action_callback

local function plain(label) return (label:gsub("\27%[[%d;:]*m", ""):gsub("\27%(B", "")) end

-- Load wezterm.lua for `triple`, returning the config, the help rows and the registered handlers.
local function load_as(triple)
	for _, name in ipairs(LIBS) do package.loaded[name] = nil end
	local handlers, selectors, callback_code, callbacks = {}, {}, {}, {}
	wezterm.on = function(name, fn) handlers[name] = fn end
	wezterm.action_callback = function(fn)
		local action = real_action_callback(fn)
		local id = wezterm.to_string(action):match("user%-defined%-(%d+)")
		if id then callback_code[id] = string.dump(fn) end
		callbacks[action] = fn
		return action
	end
	local real_action = wezterm.action
	wezterm.action = setmetatable({}, {
		__index = function(_, name)
			local member = real_action[name]
			if name == "InputSelector" then
				return function(args)
					selectors[#selectors + 1] = args
					return member(args)
				end
			end
			return member
		end,
	})
	local platform = require("platform")
	local detected = platform.detect(triple)
	for k, v in pairs(detected) do platform[k] = v end
	local config = assert(loadfile(root .. "/wezterm.lua"))()
	wezterm.on = real_on
	wezterm.action = real_action
	wezterm.action_callback = real_action_callback
	local help
	for _, sel in ipairs(selectors) do
		if sel.title == "Shortcuts" then help = sel end
	end
	local rows = {}
	for _, c in ipairs(help and help.choices or {}) do rows[#rows + 1] = plain(c.label) end
	return config, rows, handlers, platform, callback_code, callbacks, require("util")
end

local failures, passed = {}, 0
local function check(name, cond, detail)
	if cond then passed = passed + 1 else failures[#failures + 1] = name .. (detail and (" :: " .. tostring(detail)) or "") end
end

-- Descriptions are the contract: the same words must appear in both helpers.
local function desc_of(row)
	-- Columns are padded with at least two spaces; the description follows the last such run.
	local desc, pos = row, 1
	while true do
		local s, e = row:find("%s%s+", pos)
		if not s then break end
		desc, pos = row:sub(e + 1), e + 1
	end
	return desc
end
local function described(rows)
	local set = {}
	for _, row in ipairs(rows) do set[desc_of(row)] = row end
	return set
end

-- Status files live in a temp dir for the whole run, so the startup wipe can be observed.
local tmp = os.getenv("TMPDIR") or os.getenv("TEMP") or os.getenv("TMP") or "/tmp"
local sep = package.config:sub(1, 1)
local dir = tmp .. sep .. "wez-status-" .. os.time()
local platform = require("platform")
local created, create_error = platform.mkdir_p(dir)
assert(created, create_error)
local real_getenv = os.getenv
os.getenv = function(name)
	if name == "WEZTERM_AGENT_STATUS_DIR" then return dir end
	return real_getenv(name)
end
local function write_status(id, text)
	local f = assert(io.open(dir .. "/" .. id, "w"))
	f:write(text .. "\n")
	f:close()
end
local function file_exists(id)
	local f = io.open(dir .. "/" .. id, "r")
	if f then f:close() end
	return f ~= nil
end

local mac, mac_rows, _, mac_platform, mac_callback_code = load_as("aarch64-apple-darwin")
write_status(3, "waiting:1700000000")
local win, win_rows, win_handlers, win_platform, win_callback_code, win_callbacks, win_util = load_as("x86_64-pc-windows-msvc")
check("W0a config evaluation preserves live status files", file_exists(3))
win_handlers["gui-startup"]()
check("W0c GUI startup wipes stale status files", not file_exists(3))
write_status(4, "waiting:1700000000")
load_as("x86_64-pc-windows-msvc")
check("W0b a config reload keeps live status files", file_exists(4))
os.remove(dir .. "/4")

check("W0 the Windows config loads", win ~= nil and win_platform.is_windows)
check("Windows uses the same installed Nerd Font family as Terminal", wezterm.to_string(win.font):find("JetBrainsMono Nerd Font", 1, true) ~= nil, wezterm.to_string(win.font))

-- Shortcuts: every Mac binding has a Windows counterpart.
local MAC_ONLY = {}
local mac_desc, win_desc = described(mac_rows), described(win_rows)
local missing = {}
for desc in pairs(mac_desc) do
	if not MAC_ONLY[desc] and not win_desc[desc] then missing[#missing + 1] = desc end
end
table.sort(missing)
check("W1 every Mac shortcut is also bound on Windows", #missing == 0, table.concat(missing, "; "))
check("W1b WSL exposes every Mac word-editing action", (function()
	return win_desc["Word back"] and win_desc["Word forward"] and win_desc["Delete previous word"]
end)())
local mac_only_rows = 0
for desc in pairs(MAC_ONLY) do
	if mac_desc[desc] then mac_only_rows = mac_only_rows + 1 end
end
check("W1c the Windows helper has every Mac action", #win_rows == #mac_rows - mac_only_rows, #win_rows .. " vs " .. #mac_rows)
check("W1d every Windows help row keeps a gap between key and description", (function()
	for _, row in ipairs(win_rows) do
		if not row:find("^%S+%s+.-%s%s+%S") then return false, row end
	end
	return true
end)())

-- Compare the actual action attached to each logical chord, not only the help description. Callback
-- event IDs are allocated each time the config loads, so compare their Lua bytecode instead.
local function action_signatures(config, target_platform, callback_code, reverse)
	local reverse_mods, reverse_phys = {}, {}
	if reverse then
		for logical, translated in pairs(target_platform.mods) do reverse_mods[translated] = logical end
		reverse_mods[target_platform.mods.CMD] = "CMD"
		for logical, translated in pairs(target_platform.phys) do reverse_phys[translated] = logical end
	end
	local out = {}
	for _, binding in ipairs(config.keys or {}) do
		local key, mods = binding.key, binding.mods
		if reverse then
			key, mods = reverse_phys[key] or key, reverse_mods[mods] or mods
		end
		local action = wezterm.to_string(binding.action):gsub("user%-defined%-(%d+)", function(id)
			return "user-defined-callback:" .. (callback_code[id] or ("unmapped:" .. id))
		end)
		out[mods .. "+" .. key] = action
	end
	return out
end

local mac_actions = action_signatures(mac, mac_platform, mac_callback_code, false)
local win_actions = action_signatures(win, win_platform, win_callback_code, true)
local mac_only_keys = {
	["OPT+LeftArrow"] = true, ["OPT+RightArrow"] = true,
}
local action_mismatches, missing_actions, unexpected_mac_only = {}, {}, {}
for chord, signature in pairs(mac_actions) do
	-- selene: allow(empty_if) -- the CMD+/ branch skips that chord on purpose
	if chord == "OPT+Backspace" then
		-- Windows ConPTY drops the DEL in ESC+DEL; Ctrl+W is zsh backward-kill-word.
		check("Windows word delete survives ConPTY and Mac retains its natural editing bytes",
			win_actions[chord] == wezterm.to_string(wezterm.action.SendString("\23"))
			and signature == wezterm.to_string(wezterm.action.SendString("\27\127")))
	elseif chord == "CMD+/" then
		-- The help selector intentionally displays platform-specific chord labels (W4 verifies them).
	elseif mac_only_keys[chord] then
		if win_actions[chord] then unexpected_mac_only[#unexpected_mac_only + 1] = chord end
	else
		if not win_actions[chord] then
			missing_actions[#missing_actions + 1] = chord
		elseif win_actions[chord] ~= signature then
			action_mismatches[#action_mismatches + 1] = chord
		end
	end
end
check("W1e every shared Windows shortcut invokes the same action as Mac", #action_mismatches == 0 and #missing_actions == 0,
	table.concat(action_mismatches, ",") .. (#missing_actions > 0 and (" missing: " .. table.concat(missing_actions, ",")) or ""))
local wsl_domain = { DomainName = "WSL:" .. require("wsl").distribution }
check("W1g Alt+T and Alt+N open WSL even from a PowerShell pane",
	win_actions["CMD+t"] == wezterm.to_string(wezterm.action.SpawnTab(wsl_domain))
	and win_actions["CMD+n"] == wezterm.to_string(wezterm.action.SpawnCommandInNewWindow({ domain = wsl_domain })),
	tostring(win_actions["CMD+t"]))
check("W1h Mac keeps WezTerm's own Cmd+T and Cmd+C", mac_actions["CMD+t"] == nil and mac_actions["CMD+c"] == nil)
check("W1f word arrows (zsh) stay off the Windows bindings", (function()
	for chord in pairs(mac_only_keys) do
		if not mac_actions[chord] or win_actions[chord] then return false end
	end
	return #unexpected_mac_only == 0
end)(), table.concat(unexpected_mac_only, ","))

-- No chord on Windows uses the Mac modifier, and none is bound twice.
local seen, dupes, cmd = {}, {}, {}
for _, k in ipairs(win.keys) do
	local id = k.mods .. "+" .. k.key
	if seen[id] then dupes[#dupes + 1] = id end
	seen[id] = true
	if k.mods:find("CMD") or k.mods:find("SUPER") then cmd[#cmd + 1] = id end
end
check("W2 no Windows key is bound twice", #dupes == 0, table.concat(dupes, ","))
check("W3 no Windows chord uses Cmd or the Win key", #cmd == 0, table.concat(cmd, ","))
check("W3b resize and move-tab do not collide", seen["ALT|CTRL+LeftArrow"] and seen["ALT|SHIFT+LeftArrow"])
check("W3c punctuation binds by physical key", seen["ALT+phys:LeftBracket"] and seen["ALT+phys:Slash"], table.concat((function()
	local t = {}
	for id in pairs(seen) do if id:find("Bracket") or id:find("Slash") or id:find("%[") then t[#t + 1] = id end end
	return t
end)(), ","))
check("W4 the help key and the helper agree", (function()
	for _, row in ipairs(win_rows) do if row:find("Alt+/", 1, true) and row:find("shortcut", 1, true) then return true end end
	return false
end)(), table.concat(win_rows, "\n"))
check("W4b help rows spell Windows chords", (function()
	for _, row in ipairs(win_rows) do if row:find("⌘", 1, true) then return false end end
	return true
end)())
check("W4c WezTerm defaults are listed in Windows spelling", (function()
	for _, row in ipairs(win_rows) do if row:find("Alt+T", 1, true) and row:find("New tab", 1, true) then return true end end
	return false
end)())
check("W5 Shift+Enter still reaches OMP as CSI-u", (function()
	for _, k in ipairs(win.keys) do if k.key == "Enter" and k.mods == "SHIFT" then return true end end
	return false
end)())

for _, case in ipairs({
	{ name = "Mac", triple = "aarch64-apple-darwin", pane_mods = "CMD", tab_mods = "CMD|SHIFT" },
	{ name = "Windows", triple = "x86_64-pc-windows-msvc", pane_mods = "ALT", tab_mods = "ALT|SHIFT" },
}) do
	-- Reload so require("panes") is the module instance this config was built from.
	case.config = load_as(case.triple)
	local real_close_pane = require("panes").close_pane
	for _, close in ipairs({
		{ name = "pane", mods = case.pane_mods, action = wezterm.action.CloseCurrentPane({ confirm = false }) },
		{ name = "tab", mods = case.tab_mods, action = wezterm.action.CloseCurrentTab({ confirm = false }) },
	}) do
		local actual
		for _, key in ipairs(case.config.keys) do
			if key.key == "w" and key.mods == close.mods then actual = key.action end
		end
		-- The pane close is panes.close_pane so an agent can exit first; logic_test.lua G3/G4 check
		-- that it ends in CloseCurrentPane without a prompt. Tab closes stay a plain confirm=false.
		local expected = close.name == "pane" and actual == real_close_pane
			or close.name == "tab" and wezterm.to_string(actual) == wezterm.to_string(close.action)
		check("W5 " .. case.name .. " closes the " .. close.name .. " without a prompt", expected,
			wezterm.to_string(actual))
	end
	check("W5 " .. case.name .. " retains window-close confirmation",
		case.config.window_close_confirmation == "AlwaysPrompt")
	check("W5 " .. case.name .. " does not exempt local shells from window-close confirmation",
		case.config.skip_close_confirmation_for_processes_named ~= nil
			and #case.config.skip_close_confirmation_for_processes_named == 0)
end

-- Broadcast: the key table pastes and toggles on the translated chord.
local bc = win.key_tables and win.key_tables.broadcast or {}
local has_paste, has_toggle = false, false
for _, k in ipairs(bc) do
	if k.key == "v" and k.mods == "ALT" then has_paste = true end
	if k.key == "b" and k.mods == "ALT" then has_toggle = true end
end
check("W6 broadcast paste and toggle use Alt", has_paste and has_toggle)

-- Mouse: Ctrl is the open and bypass key; nothing binds SUPER.
check("W7 Alt bypasses TUI mouse capture", win.bypass_mouse_reporting_modifiers == "ALT", win.bypass_mouse_reporting_modifiers)
local super, ctrl_up = 0, 0
for _, b in ipairs(win.mouse_bindings or {}) do
	if b.mods == "SUPER" then super = super + 1 end
	if b.mods == "ALT" and b.event.Up then ctrl_up = ctrl_up + 1 end
end
check("W8 no mouse binding uses the Win key", super == 0, super)
check("W8b Alt+click opens links", ctrl_up == 1, ctrl_up)
check("W8c Windows drive paths are clickable", (function()
	for _, r in ipairs(win.hyperlink_rules or {}) do if r.regex:find("[A-Za-z]:", 1, true) then return true end end
	return false
end)())
check("W8d Mac config has no Windows path rule", (function()
	for _, r in ipairs(mac.hyperlink_rules or {}) do if r.regex:find("[A-Za-z]:", 1, true) then return false end end
	return true
end)())
local function mouse_signatures(config, target_platform, callback_code)
	local out = {}
	for _, binding in ipairs(config.mouse_bindings or {}) do
		local event = binding.event.Up and "Up" or (binding.event.Down and "Down")
		local spec = binding.event[event]
		local mods = binding.mods:gsub(target_platform.open_mod, "OPEN")
		local action = wezterm.to_string(binding.action):gsub("user%-defined%-(%d+)", function(id)
			return "user-defined-callback:" .. (callback_code[id] or ("unmapped:" .. id))
		end)
		out[table.concat({ event, spec and spec.button or "", tostring(spec and spec.streak or ""), mods,
			tostring(binding.mouse_reporting == true) }, ":")] = action
	end
	return out
end
local mac_mouse = mouse_signatures(mac, mac_platform, mac_callback_code)
local win_mouse = mouse_signatures(win, win_platform, win_callback_code)
check("W8e Windows mouse bindings keep the Mac actions with Ctrl as the open key", (function()
	for key, action in pairs(mac_mouse) do if win_mouse[key] ~= action then return false end end
	for key in pairs(win_mouse) do if mac_mouse[key] == nil then return false end end
	return true
end)())
local plain_click = win_callbacks[win.mouse_bindings[1].action]
local function simulated_link_click(modifiers, uri)
	local window, pane = { copied = nil }, {}
	function pane:get_current_working_dir() return nil end
	function window:keyboard_modifiers() return modifiers end
	function window:copy_to_clipboard(text) self.copied = text end
	function window:toast_notification() self.toasted = true end
	function window:perform_action(_, target)
		if target == pane then self.uri_result = win_handlers["open-uri"](self, pane, uri or "https://example.com/docs") end
	end
	plain_click(window, pane)
	return window
end
local ctrl_click = simulated_link_click("ALT")
local ordinary_click = simulated_link_click("NONE")
check("W8f Alt-click opens the link instead of copying it",
	plain_click ~= nil and ctrl_click.copied == nil and ctrl_click.uri_result == nil)
check("W8g an ordinary click copies the link and suppresses opening",
	ordinary_click.copied == "https://example.com/docs" and ordinary_click.uri_result == false and ordinary_click.toasted)
local link_util = win_util
local find_bin, exists, spawn_child = link_util.find_bin, link_util.exists, wezterm.background_child_process
local opened
link_util.find_bin = function() return "Code.exe" end -- stand-in for installed Code.exe; the Mac has no LOCALAPPDATA
link_util.exists = function() return true end -- the test is about path parsing and editor argv, not disk state
wezterm.background_child_process = function(args) opened = args end
local w8h_ok, w8h_result = pcall(function()
	local drive_uri = "fileline:C:\\src\\wezterm.lua:42:7"
	local drive_click = simulated_link_click("ALT", drive_uri)
	return opened and opened[2] == "--goto" and opened[3] == "C:\\src\\wezterm.lua:42:7" and drive_click.copied == nil
end)
link_util.find_bin = find_bin
link_util.exists = exists
wezterm.background_child_process = spawn_child
check("W8h Alt-click on a drive path opens the editor at its line and column",
	w8h_ok and w8h_result,
	(not w8h_ok and tostring(w8h_result)) or (opened and table.concat(opened, " ")))

-- Session: local PowerShell maintenance fallback, WSL default domain, no Unix mux.
check("W9 the shell is a PowerShell", win.default_prog and win.default_prog[1]:find("powershell") ~= nil or (win.default_prog and win.default_prog[1] == "pwsh.exe"), wezterm.to_string(win.default_prog))
check("W9b no mux domain on Windows", win.unix_domains == nil)
check("W9c GUI startup registers status cleanup", type(win_handlers["gui-startup"]) == "function")
check("W9d Windows uses a native resizable title bar", win.window_decorations == "TITLE|RESIZE")
check("W9d Mac uses a native title bar with its background flag",
	mac.window_decorations == "TITLE|RESIZE|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR")
check("W9d terminal tabs have no integrated-control offsets on either platform",
	mac.window_frame.border_top_height == nil and mac.window_frame.border_left_width == nil
		and win.window_frame.border_top_height == nil and win.window_frame.border_left_width == nil)
check("W9e agent status still runs on Windows", win_handlers["update-status"] ~= nil and win_handlers["format-tab-title"] ~= nil)

-- Platform helpers that other modules rely on.
check("W10 Windows relaunch keeps a shell open", (function()
	local argv = win_platform.run_then_shell({ "claude", "--resume" })
	return argv[#argv] == "& 'claude' '--resume'" and argv[#argv - 1] == "-Command" and argv[#argv - 2] == "-NoExit"
end)())
check("W10b PowerShell and cmd count as shells", win_platform.is_shell("pwsh.exe") and win_platform.is_shell("cmd.exe") and win_platform.is_shell("PowerShell.exe") and not win_platform.is_shell("claude.exe"))
check("W10c editor candidates are Code.exe paths", (function()
	for _, p in ipairs(win_platform.editor_candidates()) do if not p:find("Code.exe", 1, true) then return false end end
	return true
end)())

local callback = wezterm.action_callback
wezterm.action_callback = function(fn) return fn end
package.loaded.panes = nil
local panes = require("panes")
wezterm.action_callback = callback
local function fan_args(argv, outside_git)
	local split
	local pane = {
		get_foreground_process_info = function() return { argv = argv } end,
		get_current_working_dir = function() return { file_path = dir } end,
		get_dimensions = function() return { cols = 150, viewport_rows = 22 } end,
		activate = function() end,
	}
	function pane:split(opts) split = opts; return self end
	-- A program only relaunches in a leased worktree; answer git and treehouse so the quoting
	-- under test is reached, and let anything else (the real pwsh below) through.
	local util, platform_mod = require("util"), require("platform")
	local run, orig_find_bin, bin_candidates = wezterm.run_child_process, util.find_bin, platform_mod.bin_candidates
	local real_spawn, sweeps = wezterm.background_child_process, {}
	platform_mod.bin_candidates = function(name) return { [[C:\tools\]] .. name .. ".exe" } end
	util.find_bin = function(candidates) return candidates[1] end
	wezterm.run_child_process = function(args)
		local line = table.concat(args, " ")
		if args[3] == "--repository-root" then
			-- Python's text stdout ends lines with CRLF on Windows.
			return true, (outside_git and "null" or wezterm.json_encode(dir)) .. "\r\nbootstrap-fanout-0\r\n", ""
		end
		if args[3] == "--native-argv" then return true, args[5], "" end
		if line:find("rev-parse --is-inside-work-tree", 1, true) then return true, "true\n", "" end
		if line:find("branch --show-current", 1, true) then return true, "main\n", "" end
		if line:find("treehouse", 1, true) then
			check("Plain Windows directories never request a worktree", not outside_git)
			return true, dir .. "/lease\n", ""
		end
		return run(args)
	end
	-- The idle-lease sweep is a detached process; record the request instead of spawning `python`.
	wezterm.background_child_process = function(args) sweeps[#sweeps + 1] = args end
	local window = { toast_notification = function() end }
	panes.fan_out(window, pane)
	wezterm.run_child_process, util.find_bin, platform_mod.bin_candidates = run, orig_find_bin, bin_candidates
	wezterm.background_child_process = real_spawn
	if split and split.args and not outside_git then
		check("Windows fan-out sweeps idle leases once with the Windows python", #sweeps == 1
			and sweeps[1][1] == "python" and sweeps[1][3] == "--sweep" and sweeps[1][4] == dir, #sweeps)
	else
		check("Windows fan-out without a lease sweeps nothing", #sweeps == 0, #sweeps)
	end
	return split and split.args, split and split.cwd
end
local relaunched = fan_args({ [[C:\Program Files\agent's\agent.exe]], "--prompt", [[C:\work\ "quoted" $HOME `literal` O'Brien]], "" })
check("W10d fan-out quotes Windows argv for PowerShell",
	relaunched and relaunched[#relaunched] == [[& 'C:\Program Files\agent''s\agent.exe' '--prompt' 'C:\work\ "quoted" $HOME `literal` O''Brien' '']],
	relaunched and relaunched[#relaunched])
check("W10e a shell in Program Files opens a plain split",
	fan_args({ [[C:\Program Files\PowerShell\7\pwsh.exe]], "-NoLogo" }) == nil)
local plain_args, plain_cwd = fan_args({ [[C:\Program Files\agent's\agent.exe]], "literal value" }, true)
check("Windows fan-out outside Git relaunches in the source directory", plain_cwd == dir and plain_args
	and plain_args[#plain_args] == [[& 'C:\Program Files\agent''s\agent.exe' 'literal value']])

local pwsh = os.getenv("WEZTERM_TEST_PWSH")
if pwsh then
	local script = dir .. "/capture args.ps1"
	local f = assert(io.open(script, "w"))
	f:write("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); $args | ConvertTo-Json -Compress\n")
	f:close()
	local expected = { [[C:\work\project\]], [[O'Brien said "hello"]], "$HOME $(throw 'expanded') `literal`", "", "don't change ‘smart’ quotes" }
	local argv = { script }
	for _, arg in ipairs(expected) do argv[#argv + 1] = arg end
	local launch = fan_args(argv)
	local ok, out, err = wezterm.run_child_process({ pwsh, "-NoProfile", "-NonInteractive", "-Command", launch[#launch] })
	check("W10f fan-out arguments round-trip through real PowerShell",
		ok and wezterm.json_encode(wezterm.json_parse(out)) == wezterm.json_encode(expected), out .. err)
	local native = { pwsh, "-NoProfile", "-NonInteractive", "-File", script }
	for _, arg in ipairs(expected) do native[#native + 1] = arg end
	launch = win_platform.run_then_shell(native)
	local ran
	ran, ok, out, err = pcall(wezterm.run_child_process, { pwsh, "-NoProfile", "-NonInteractive", "-Command", launch[#launch] })
	check("W10g launch arguments survive a native process boundary",
		ran and ok and wezterm.json_encode(wezterm.json_parse(out)) == wezterm.json_encode(expected), tostring(out or ok) .. tostring(err or ""))
	os.remove(script)

	local run = wezterm.run_child_process
	wezterm.run_child_process = function(args)
		if args[1] == "cmd.exe" then return run({ "mkdir", (args[4]:gsub("\\", "/")) }) end
		local actual = { table.unpack(args) }
		actual[1] = pwsh
		return run(actual)
	end
	local target = dir .. "/export O'Brien [notes]"
	local export_created = win_platform.mkdir_p(target)
	check("W13 Windows export creates its directory", export_created)
	local repeated = win_platform.mkdir_p(target)
	check("W13b Windows export accepts an existing directory", repeated)
	local blocked = dir .. "/not a directory"
	f = assert(io.open(blocked, "w"))
	f:write("keep")
	f:close()
	local collision = win_platform.mkdir_p(blocked)
	check("W13c Windows export reports a file blocking its directory", not collision)
	f = assert(io.open(blocked, "r"))
	check("W13d the blocking file is untouched", f:read("*a") == "keep")
	f:close()
	wezterm.run_child_process = run
else
	io.stderr:write("WINDOWS TEST NOTE: PowerShell execution skipped; set WEZTERM_TEST_PWSH\n")
end

-- links.parse_target must not read a drive letter as a line number.
local links = require("links")
local p1, l1, c1 = links.parse_target("C:\\src\\a.ts:42:7")
check("W11 drive paths parse with line and column", p1 == "C:\\src\\a.ts" and l1 == 42 and c1 == 7, p1 .. " " .. tostring(l1) .. " " .. tostring(c1))
local p2, l2 = links.parse_target("src/a.ts:42")
check("W11b posix paths still parse", p2 == "src/a.ts" and l2 == 42)

-- Status files: the Windows notify channel round-trips through the temp directory.
local sf = require("status_files")
write_status(7, "waiting:1700000000")
check("W12 a status file reads back", sf.read(7) == "waiting:1700000000", tostring(sf.read(7)))
check("W12b a missing file is nil", sf.read(8) == nil)
write_status(9, "garbage")
check("W12c a malformed file is nil", sf.read(9) == nil)
sf.clear(7)
check("W12d clear removes the file", sf.read(7) == nil)

-- Idle windows: the Windows stand-in for prune.lua. Pure decision over per-pane observations.
local idle = require("idle_windows")
local T = idle.IDLE_SECONDS
local store = {}
local shells = { { id = 1, idle = true }, { id = 2, idle = true } }
check("W14 a fresh idle window is not closed", not idle.should_close(shells, store, 1000, false, 2))
check("W14b still open just under the threshold", not idle.should_close(shells, store, 1000 + T - 1, false, 2))
check("W14c closed once every pane has been idle for the threshold", idle.should_close(shells, store, 1000 + T, false, 2))
check("W14d never the focused window", not idle.should_close(shells, store, 1000 + T, true, 2))
check("W14e never the last window", not idle.should_close(shells, store, 1000 + T, false, 1))
store = {}
idle.should_close(shells, store, 1000, false, 2)
shells[2].idle = false
idle.should_close(shells, store, 1000 + T / 2, false, 2)
shells[2].idle = true
-- Idle again from 1000 + T, so the window waits a full threshold from there.
check("W14f a pane that ran something restarts its clock", not idle.should_close(shells, store, 1000 + T, false, 2)
	and not idle.should_close(shells, store, 1000 + 2 * T - 1, false, 2)
	and idle.should_close(shells, store, 1000 + 2 * T, false, 2))
store = {}
local flagged = { { id = 1, idle = true, flagged = true } }
idle.should_close(flagged, store, 1000, false, 2)
check("W14g an agent flag keeps the window", not idle.should_close(flagged, store, 1000 + T, false, 2))
check("W14h no panes, nothing to close", not idle.should_close({}, store, 1000 + T, false, 2))
-- WSL panes: the GUI sees only wsl.exe, so the record wsl.zsh keeps decides.
local function wsl_pane(id, record)
	if record then
		local f = assert(io.open(dir .. "/pane-" .. id .. ".json", "w"))
		f:write(record)
		f:close()
	end
	return {
		pane_id = function() return id end,
		get_domain_name = function() return "WSL:" .. require("wsl").distribution end,
		get_foreground_process_info = function() return { name = "wsl.exe", children = {} } end,
	}
end
check("W14j a WSL pane at its prompt is a bare shell", idle.bare_shell(wsl_pane(61, '{"tty": "/dev/pts/1", "busy": false}')))
check("W14k a WSL pane running a command is not", not idle.bare_shell(wsl_pane(62, '{"tty": "/dev/pts/1", "busy": true}')))
check("W14l a WSL record without busy, or none at all, is not", not idle.bare_shell(wsl_pane(63, '{"tty": "/dev/pts/1"}'))
	and not idle.bare_shell(wsl_pane(64)))
check("W14m a PowerShell pane with nothing under it still is", idle.bare_shell({
	get_domain_name = function() return "local" end,
	get_foreground_process_info = function() return { name = "pwsh.exe", children = {} } end,
}))
for id = 61, 63 do os.remove(dir .. "/pane-" .. id .. ".json") end
check("W14i the Windows load registers it, the Mac load does not", (function()
	package.loaded.idle_windows = nil
	local registered = {}
	wezterm.on = function(name) registered[name] = true end
	local pl = require("platform")
	local mac_p = pl.detect("aarch64-apple-darwin")
	for k, v in pairs(mac_p) do pl[k] = v end
	require("idle_windows").apply()
	local on_mac = registered["update-status"]
	package.loaded.idle_windows = nil
	registered = {}
	local win_p = pl.detect("x86_64-pc-windows-msvc")
	for k, v in pairs(win_p) do pl[k] = v end
	require("idle_windows").apply()
	wezterm.on = real_on
	return not on_mac and registered["update-status"] == true
end)())
-- A file-watch reload can read the new mode before the status tick sees a mismatch.
do
	local saved_look = package.loaded.look
	local saved_path = wezterm.GLOBAL.appearance_path
	local wsl = require("wsl")
	local saved_call = wsl.call
	local handlers, calls = {}, {}
	wezterm.on = function(name, fn) handlers[name] = fn end
	wezterm.GLOBAL.appearance_path = dir .. "/appearance"
	local tmux_mode = "dark"
	wsl.call = function(operation)
		calls[#calls + 1] = operation
		if operation == "appearance-apply" then tmux_mode = require("look").mode() end
		return true, "", ""
	end
	for _, mode in ipairs({ "light", "dark" }) do
		local file = assert(io.open(dir .. "/appearance", "w"))
		file:write(mode .. "\n")
		file:close()
		package.loaded.look = nil
		handlers = {}
		local before = #calls
		require("look").apply({})
		check("W15 config evaluation does not start appearance helpers (" .. mode .. ")", #calls == before)
		if handlers["window-config-reloaded"] then handlers["window-config-reloaded"]() end
		check("W15 reload synchronizes tmux after the GUI already reads " .. mode,
			#calls == before + 1 and calls[#calls] == "appearance-apply" and tmux_mode == mode)
	end
	wsl.call = saved_call
	wezterm.on = real_on
	wezterm.GLOBAL.appearance_path = saved_path
	package.loaded.look = saved_look
	os.remove(dir .. "/appearance")
end
os.getenv = real_getenv
if sep == "\\" then
	wezterm.run_child_process({ "cmd.exe", "/c", "rmdir", "/s", "/q", dir })
else
	wezterm.run_child_process({ "rm", "-rf", dir })
end

io.stderr:write(string.format("WINDOWS TEST: %d passed, %d failed\n", passed, #failures))
for _, fl in ipairs(failures) do io.stderr:write("  FAIL " .. fl .. "\n") end
return {}
