-- Closing the GUI detaches mux tabs instead of killing them, and each reopen adds a bare
-- shell tab. After every attach, kill mux tabs that hold nothing but idle shells in $HOME, so an
-- empty tab you opened by hand goes too. The stray tab appears just after the attach event, hence
-- the second pass.
local wezterm = require("wezterm")

local M = {}

local function home_path(cwd)
	return (cwd or ""):gsub("^file://[^/]*", ""):gsub("/+$", "")
end

-- Server pane ids safe to kill. entries: `wezterm cli list` json. idle_shell(tty): true when the
-- only process on that tty is a shell. A tab goes only if every pane is idle, and at least one tab
-- always stays.
function M.prunable(entries, home, idle_shell)
	local tabs, order = {}, {}
	for _, e in ipairs(entries) do
		local w = tabs[e.tab_id]
		if not w then
			w = { idle = true, panes = {} }
			tabs[e.tab_id] = w
			order[#order + 1] = e.tab_id
		end
		w.panes[#w.panes + 1] = e.pane_id
		local bare = e.tty_name and home_path(e.cwd_path or e.cwd) == home and idle_shell(e.tty_name)
		if not bare then w.idle = false end
	end
	local busy = false
	for _, id in ipairs(order) do
		if not tabs[id].idle then busy = true end
	end
	local kill, spared = {}, busy
	for _, id in ipairs(order) do
		local w = tabs[id]
		if w.idle and spared then
			for _, pid in ipairs(w.panes) do kill[#kill + 1] = pid end
		elseif w.idle then
			spared = true -- every tab is idle: keep the first so the mux is never empty
		end
	end
	return kill
end

local SHELLS = { zsh = true, bash = true, fish = true, sh = true, dash = true, ksh = true, nu = true }

-- A pane that runs a command directly (not through a shell) also has one process on its tty, so
-- count alone cannot tell it from an idle shell. Unknown means not idle.
local function idle_shell(tty)
	local ok, out = wezterm.run_child_process({ "ps", "-t", (tty:gsub("^/dev/", "")), "-o", "comm=" })
	if not ok then return false end
	local names = {}
	for line in out:gmatch("[^\n]+") do names[#names + 1] = line end
	if #names ~= 1 then return false end
	local name = names[1]:gsub("^%s+", ""):gsub("^%-", ""):match("([^/]+)$")
	return SHELLS[name] == true
end

function M.apply()
	-- Native WSL domains have no Unix mux attach. Never invoke env/ps or prune
	-- Linux shells through the Windows GUI's unrelated local domain.
	if require("platform").is_windows then return end
	local function pass()
		local ok, err = pcall(function()
			-- --prefer-mux alone reaches the default server, whatever the config says. A custom socket
			-- (WEZTERM_MUX_SOCKET, used by the lifecycle tests) must be named so a test GUI never
			-- prunes your real panes. The GUI exports its own socket, which would list GUI pane ids.
			local cli = { "env", "-u", "WEZTERM_UNIX_SOCKET", wezterm.executable_dir .. "/wezterm",
				"--config-file", wezterm.config_file, "cli", "--prefer-mux" }
			local sock = os.getenv("WEZTERM_MUX_SOCKET")
			if sock then
				cli = { "env", "WEZTERM_UNIX_SOCKET=" .. sock, wezterm.executable_dir .. "/wezterm", "cli" }
			end
			local function run(...)
				local argv = { table.unpack(cli) }
				for _, a in ipairs({ ... }) do argv[#argv + 1] = a end
				return wezterm.run_child_process(argv)
			end
			local listed, out = run("list", "--format", "json")
			if not listed then
				wezterm.log_warn("prune: cannot list panes: " .. tostring(out))
				return
			end
			local entries = wezterm.json_parse(out)
			local doomed = M.prunable(entries, os.getenv("HOME"), idle_shell)
			wezterm.log_info(string.format("prune: %d panes listed, killing %d", #entries, #doomed))
			for _, pane_id in ipairs(doomed) do
				run("kill-pane", "--pane-id", tostring(pane_id))
			end
		end)
		if not ok then wezterm.log_error("prune: " .. tostring(err)) end
	end
	-- Backup for any stray tab that still gets created after an attach.
	M.after_attach = function()
		pass()
		wezterm.time.call_after(5, pass)
	end
	wezterm.on("gui-attached", M.after_attach)
end

return M
