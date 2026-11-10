-- Pane actions: close (a known agent exits first, then confirm=false), fan a pane out into an even grid, clone a pane's program.
local wezterm = require("wezterm")
local platform = require("platform")
local util = require("util")
local act = wezterm.action

local M = {}

-- WezTerm's own prompt (CloseCurrentPane with confirm = true) removes the pane from the GUI's
-- local layout, which hands the neighbour a stale, too-tall size (a Claude prompt ends up below
-- the window). Closing with confirm = false goes through the mux and sizes the neighbour correctly.
local close_now = act.CloseCurrentPane({ confirm = false })

-- Closing a pane kills a coding agent with SIGHUP mid-turn, which can cut off a tool call or a
-- file write. These agents get their own exit command first; only these are verified.
local AGENT_EXIT = { claude = "/exit", codex = "/quit", devin = "/exit" }
local INTERPRETERS = { node = true, bun = true }
local EXIT_WAIT_MS, EXIT_POLL_MS = 5000, 250

-- Smallest pane worth reading, in cells. Grid size follows from how much room the current pane
-- has: half an ultrawide gives 2x2, a full one 4x2, a laptop 2x2. Tune these if the counts feel off.
local FAN_MIN_COLS = 75
local FAN_MIN_ROWS = 22
local FAN_MAX_ROWS = 2
local FAN_MAX_PANES = 8

local pane_cwd = util.pane_cwd

-- The tooling interpreter platform.lua names (BOM.md, Python); never a bare Unix name, which the GUI's
-- PATH resolves to Apple's 3.9 and Windows hangs on (docs/api-gotchas.md#calls-that-fail-quietly).
local native_python = platform.python
local lease_script = wezterm.config_dir .. "/lib/../../wsl/program_clone_lease.py"

-- The reason a clone cannot use the tooling interpreter yet, or nil. Mac only: Windows names a
-- launcher, not a path, and Linux's is the distro's.
local function python_missing()
	if platform.is_mac and not util.exists(native_python) then
		return "Python runtime missing (dt up python-tooling), opened a shell"
	end
end
-- Same label prefix as program_clone_lease.py HOLDER_PREFIX: the sweep only returns leases it recognises.
local function lease_holder()
	return string.format("bootstrap-fanout-%x%06x", os.time(), math.random(0, 0xffffff))
end

-- Return the pool leases of clones whose program has exited, in the background, after the
-- launch that triggered it. A lease otherwise lasts until someone runs `treehouse return`.
-- A WSL pane's pool lives in Linux, so the bridge starts that sweep from the pane's own directory.
-- Best effort: a spawn failure (background_child_process raises on a missing python) must not
-- undo the split that already happened.
local function sweep_idle_leases(pane, cwd)
	local ok, err
	if require("wsl").is_pane(pane) then
		ok, _, err = require("wsl").call("sweep", pane:pane_id())
	else
		ok, err = pcall(wezterm.background_child_process, { native_python, lease_script, "--sweep", cwd })
	end
	if not ok then wezterm.log_warn("lease sweep not started: " .. tostring(err)) end
end

-- Split `pane` into `n` equal parts along `direction`; returns the panes in order.
local function split_even(pane, n, direction, spawn)
	local parts = { pane }
	local rest = pane
	for i = 1, n - 1 do
		-- Layout owns only geometry; each program gets its own verified launch command.
		local command, receipt = spawn()
		local ok, child = pcall(function()
			return rest:split({ direction = direction, size = (n - i) / (n - i + 1), cwd = command.cwd, args = command.args })
		end)
		if not ok then
			if type(receipt) == "string" then
				error(tostring(child) .. "; lease retained for review: " .. receipt)
			elseif receipt then
				local returned, _, reason = require("wsl").call("return", wezterm.json_encode(receipt))
				if not returned then wezterm.log_warn("Unspawned allocation retained for review: "
					.. tostring(receipt.lease or receipt.cwd) .. " " .. tostring(reason)) end
			end
			error(child)
		end
		rest = child
		parts[#parts + 1] = rest
	end
	return parts
end

-- The mux-server list entry for `pane`: by the `agent_pane` id that zshrc (and the agent hooks)
-- publish as a user var, else, for shells that started before zshrc did so, by an unambiguous
-- match on title and working directory.
local function find_server_entry(pane, entries)
	local server_id = tonumber(pane:get_user_vars().agent_pane)
	if server_id then
		for _, entry in ipairs(entries) do
			if entry.pane_id == server_id then
				return entry
			end
		end
		return nil
	end
	local function norm(path)
		return ((path or ""):gsub("^file://[^/]*", ""):gsub("/+$", ""))
	end
	local title, cwd, found = pane:get_title(), norm(pane_cwd(pane)), nil
	for _, entry in ipairs(entries) do
		if entry.tty_name and entry.title == title and norm(entry.cwd) == cwd then
			if found then
				wezterm.log_info("clone_pane: no agent_pane var and title/cwd match is ambiguous")
				return nil
			end
			found = entry
		end
	end
	if not found then
		wezterm.log_info("clone_pane: no agent_pane var and no title/cwd match")
	end
	return found
end

-- The shell command line of the focused pane's foreground program, or nil for a bare shell.
-- Panes normally live in the mux server, where get_foreground_process_info() is nil. There we go
-- via the pane's server entry: its tty, then the foreground process on that tty. Panes we cannot
-- identify just get a plain split. Windows has no mux server, so the direct read is the only path.
local function foreground_command(pane)
	if require("wsl").is_pane(pane) then return require("wsl").foreground(pane) end
	local info = pane:get_foreground_process_info()
	if info and info.argv and #info.argv > 0 then
		return info.argv
	end
	if platform.is_windows then
		return nil
	end
	-- The GUI exports its own socket in WEZTERM_UNIX_SOCKET, which would list GUI pane ids with no
	-- tty. Clearing it makes --prefer-mux reach the mux server from the config.
	local ok, out = wezterm.run_child_process({
		"env", "-u", "WEZTERM_UNIX_SOCKET", wezterm.executable_dir .. "/wezterm",
		"--config-file", wezterm.config_file, "cli", "--prefer-mux", "list", "--format", "json",
	})
	if not ok then
		wezterm.log_warn("clone_pane: wezterm cli list failed: " .. tostring(out))
		return nil
	end
	local entry = find_server_entry(pane, wezterm.json_parse(out))
	if not (entry and entry.tty_name) then
		return nil
	end
	local tty = entry.tty_name:gsub("^/dev/", "")
	local ps_ok, ps_out = wezterm.run_child_process({ "ps", "-t", tty, "-o", "pid=,tpgid=,command=" })
	if not ps_ok then
		wezterm.log_warn("clone_pane: ps failed for " .. tty .. ": " .. tostring(ps_out))
		return nil
	end
	-- The foreground process group's leader is the one whose pid equals the tty's tpgid.
	for line in ps_out:gmatch("[^\n]+") do
		local pid, tpgid, command = line:match("^%s*(%d+)%s+(%d+)%s+(.*)$")
		if pid and pid == tpgid then
			-- ps prints argv re-joined with spaces, which loses quoting. procinfo has the exact
			-- argv; fall back to the ps string only when the process is gone or unreadable.
			local ok_info, proc = pcall(wezterm.procinfo.get_info_for_pid, tonumber(pid))
			if ok_info and proc and proc.argv and #proc.argv > 0 then
				return proc.argv
			end
			return command
		end
	end
	wezterm.log_info("clone_pane: no foreground process on " .. tty)
	return nil
end

-- The exit command for an agent's foreground argv (table, or the ps string fallback), else nil.
-- npm's codex runs as `node .../codex.js`, so an interpreter's script name counts too.
local function agent_exit_command(command)
	local argv = type(command) == "table" and command or {}
	if type(command) == "string" then
		for word in command:gmatch("%S+") do argv[#argv + 1] = word end
	end
	local function stem(path) return path and (path:gsub("^.*[/\\]", ""):gsub("%.%w+$", "")) end
	local name = stem(argv[1])
	if INTERPRETERS[name] then name = stem(argv[2]) end
	if name == "devin" then
		-- `devin acp` reads JSON-RPC on stdin; typed text is protocol garbage, so it closes at once.
		for _, arg in ipairs(argv) do
			if arg == "acp" then return nil end
		end
	end
	return name and AGENT_EXIT[name]
end

-- Close the focused pane. A bare shell or any other program closes at once; an agent is asked to
-- exit and given up to EXIT_WAIT_MS, so the slower close only happens when there is work to save.
local close_pane = wezterm.action_callback(function(window, pane)
	local exit = agent_exit_command(foreground_command(pane))
	if exit then
		-- Ctrl+C clears typed input or interrupts a turn; Enter goes separately, or the command
		-- arrives as one paste and is not submitted.
		window:perform_action(act.SendKey({ key = "c", mods = "CTRL" }), pane)
		wezterm.sleep_ms(300)
		-- A second Ctrl+C on an idle Codex composer quits it; typing the exit string then would
		-- land in the user's shell, so only send it while the agent is still the foreground.
		if agent_exit_command(foreground_command(pane)) then
			window:perform_action(act.SendString(exit), pane)
			wezterm.sleep_ms(200)
			window:perform_action(act.SendKey({ key = "Enter" }), pane)
			local waited = 0
			while waited < EXIT_WAIT_MS and agent_exit_command(foreground_command(pane)) do
				wezterm.sleep_ms(EXIT_POLL_MS)
				waited = waited + EXIT_POLL_MS
			end
		end
	end
	window:perform_action(close_now, pane)
end)

-- argv that re-runs `command` in a new pane, or nil for a bare shell (a plain split is enough).
-- The pane keeps a shell open after the program exits.
local function launch_args(command, pane, cwd)
	if not command then
		return nil
	end
	local program = (type(command) == "table" and command[1] or command:match("^%S+")):gsub("^.*[/\\]", "")
	if platform.is_shell(program) then
		return nil
	end
	if require("wsl").is_pane(pane) then
		local script = wezterm.shell_join_args(command) .. "; exec /usr/bin/zsh -l"
		if cwd then script = "cd -- " .. wezterm.shell_quote_arg(cwd) .. " && " .. script end
		return { "/usr/bin/zsh", "-lic", script }
	end
	return platform.run_then_shell(command)
end

-- Lease a pool worktree (treehouse) for the repo at `cwd`, cut from the branch checked out there.
-- Returns its path, or nil plus a reason. Committed work carries over; uncommitted edits do not.
-- --no-fetch keeps this quick, since it blocks the GUI. The lease lasts until the program exits
-- and a later clone's sweep returns it (sweep_idle_leases), or someone runs `treehouse return`.
local function lease_worktree(cwd)
	if python_missing() then return nil, python_missing() end
	-- Checked first so a plain folder gets a short message, not treehouse's raw git error.
	local checked, root = wezterm.run_child_process({ native_python, lease_script, "--repository-root", cwd })
	if not checked then return nil, "Cannot verify the Git repository, opened a shell" end
	if (root or ""):gsub("%s+$", "") == "null" then return cwd end
	local parsed, value = pcall(wezterm.json_parse, root)
	if not parsed or type(value) ~= "string" or value == "" then
		return nil, "Cannot verify the Git repository, opened a shell"
	end
	local treehouse = util.find_bin(platform.bin_candidates("treehouse"))
	if not treehouse then
		return nil, "treehouse not installed, opened a shell"
	end
	local _, branch = wezterm.run_child_process({ "git", "-C", cwd, "branch", "--show-current" })
	branch = (branch or ""):gsub("%s+$", "")
	-- treehouse reads the repo from its working directory; git -C has no equivalent here.
	local lease = { treehouse, "get", "--lease", "--no-fetch", "--lease-holder", lease_holder() }
	local cmd = platform.is_windows
		and { "cmd.exe", "/c", "cd", "/d", cwd, "&&", table.unpack(lease) }
		or { "sh", "-c", 'cd "$1" && shift && exec "$@"', "sh", cwd, table.unpack(lease) }
	if branch ~= "" then
		table.insert(cmd, "--base")
		table.insert(cmd, branch)
	end
	local ok, out, err = wezterm.run_child_process(cmd)
	local path = (out or ""):gsub("%s+$", "")
	if not ok or path == "" then
		return nil, "No worktree, opened a shell: " .. (err or ""):gsub("%s+$", "")
	end
	return path
end

local function native_argv(command, destination)
	if type(command) ~= "table" then return nil, "Cannot verify foreground arguments, opened a shell" end
	if python_missing() then return nil, python_missing() end
	local ok, out, err = wezterm.run_child_process({ native_python, lease_script,
		"--native-argv", destination, wezterm.json_encode(command) })
	if not ok then return nil, "Cannot safely clone program: " .. (err or "") end
	local parsed, value = pcall(wezterm.json_parse, out)
	if not parsed or type(value) ~= "table" or #value == 0 then return nil, "Invalid clone policy output" end
	return value
end

local fan_out = wezterm.action_callback(function(window, pane)
	local dims = pane:get_dimensions()
	local cols = math.max(1, math.floor(dims.cols / FAN_MIN_COLS))
	local rows = math.max(1, math.min(FAN_MAX_ROWS, math.floor(dims.viewport_rows / FAN_MIN_ROWS)))
	while cols * rows > FAN_MAX_PANES and cols > 1 do cols = cols - 1 end
	local cwd = pane_cwd(pane)
	local command = foreground_command(pane)
	local args = launch_args(command, pane)
	local wsl = require("wsl")
	local no_lease -- first reason a native cell had to open a shell instead of the program
	local pooled = false -- a cell asked treehouse for a lease, so the pool is worth sweeping afterwards
	local function spawn()
		if wsl.is_pane(pane) then
			if args then
				pooled = true
				local ok, out, err = wsl.call("clone", pane:pane_id())
				if not ok then error(err or "Cannot acquire an isolated worktree") end
				local receipt = wezterm.json_parse(out)
				return { cwd = receipt.cwd, args = launch_args(receipt.argv, pane, receipt.cwd) }, receipt
			end
			-- Pin a bare shell too: a fresh WSL child's native cwd can override split cwd.
			if cwd then
				return { cwd = cwd, args = { "/usr/bin/zsh", "-lic", "cd -- " .. wezterm.shell_quote_arg(cwd) .. " && exec /usr/bin/zsh -l" } }
			end
			return { cwd = cwd, args = args }
		end
		-- Native: same contract as clone_pane. Each program cell gets its own worktree; a cell
		-- the pool cannot serve becomes a plain shell, never a second agent in the checkout.
		if not args then
			return { cwd = cwd, args = args }
		end
		if not cwd then
			no_lease = no_lease or "Cannot determine the pane directory, opened a shell"
			return {}
		end
		if platform.is_mac then
			local valid, reason = native_argv(command, cwd)
			if not valid then no_lease = no_lease or reason; return { cwd = cwd } end
		end
		local path, reason = lease_worktree(cwd)
		pooled = pooled or path ~= cwd
		if path then
			if platform.is_mac then
				local rewritten, failure = native_argv(command, path)
				if not rewritten then error(failure .. "; lease retained for review: " .. path) end
				args = platform.run_then_shell("cd -- " .. wezterm.shell_quote_arg(path)
					.. " && " .. wezterm.shell_join_args(rewritten))
			elseif path == cwd then
				local rewritten, failure = native_argv(command, cwd)
				if not rewritten then no_lease = no_lease or failure; return { cwd = cwd } end
				args = platform.run_then_shell(rewritten)
			end
			return { cwd = path, args = args }, path ~= cwd and path or nil
		end
		no_lease = no_lease or reason
		return { cwd = cwd }
	end
	local ok, err = pcall(function()
		for _, column in ipairs(split_even(pane, cols, "Right", spawn)) do
			split_even(column, rows, "Bottom", spawn)
		end
	end)
	pane:activate()
	-- After the grid's own leases, so the sweep never contends with them for the pool.
	if pooled then sweep_idle_leases(pane, cwd) end
	if not ok then
		-- Do not tear down a successfully launched program or a lease the user may have adopted.
		window:toast_notification("WezTerm", "Fan-out stopped; created panes retained: " .. tostring(err), nil, 5000)
	elseif no_lease then
		window:toast_notification("WezTerm", no_lease, nil, 5000)
	end
end)

-- Split and start a fresh copy of whatever the focused pane is running (a new claude, not the
-- same session), in its own treehouse worktree so two agents never edit the same checkout.
-- Outside a git repo, or if the lease fails, toast and open a plain shell. Never relaunch the
-- agent in the same checkout.
-- A bare shell, or a pane we cannot read, gets a plain split.
local function clone_pane(direction)
	return wezterm.action_callback(function(window, pane)
		local dims = pane:get_dimensions()
		local cells = direction == "Right" and dims.cols or dims.viewport_rows
		-- Native SplitPane can launch an orphan before rejecting the layout; see wezterm/docs/api-gotchas.md.
		if cells < 3 then
			window:toast_notification("WezTerm", "Not enough space to split this pane", nil, 5000)
			return
		end
		wezterm.log_info("clone_pane: " .. direction)
		local split = { direction = direction, command = { domain = "CurrentPaneDomain" } }
		local command = foreground_command(pane)
		local args = launch_args(command, pane)
		wezterm.log_info("clone_pane: args = " .. tostring(args and args[3]))
		-- A bare shell has nothing worth isolating, so it gets a plain split with no lease.
		local cwd = args and pane_cwd(pane)
		local pooled = false -- this clone asked a pool for a lease, so it is worth sweeping afterwards
		if args then
			local path, reason
			if require("wsl").is_pane(pane) then
				pooled = true
				local ok, out, err = require("wsl").call("clone", pane:pane_id())
				if ok then
					local receipt = wezterm.json_parse(out)
					path = receipt.cwd
					args = launch_args(receipt.argv, pane, receipt.cwd)
				else reason = err end
			elseif cwd then
				path, reason = lease_worktree(cwd)
				pooled = path ~= cwd
				if path == cwd then
					local rewritten
					rewritten, reason = native_argv(command, cwd)
					if rewritten then args = platform.run_then_shell(rewritten) else path = nil end
				end
			end
			if path then
				if require("wsl").is_pane(pane) then args = launch_args(command, pane, path) end
				split.command = { args = args, cwd = path, domain = "CurrentPaneDomain" }
			else
				wezterm.log_warn("clone_pane: no worktree: " .. tostring(reason))
				window:toast_notification("WezTerm", reason or "No worktree, opened a shell", nil, 5000)
				if cwd then
					split.command = { cwd = cwd, domain = "CurrentPaneDomain" }
				end
			end
		end
		window:perform_action(act.SplitPane(split), pane)
		if pooled then sweep_idle_leases(pane, cwd) end
	end)
end

M.foreground_command = foreground_command
M.clone_pane = clone_pane
M.close_pane = close_pane
M.agent_exit_command = agent_exit_command
M.fan_out = fan_out

return M
