--# selene: allow(undefined_variable)
-- Rex key bindings and actions, migrated on 2026-11-11 from the native actions in
-- wezterm/lib/shortcuts.lua. Chords whose Rex default already matches (splits, pane focus, zoom,
-- word and line editing, new tab, find, Cmd+1-9) are not bound here. Cmd+K stays Rex's session
-- picker. A WSL server is the one a Windows client attaches to, and there `cmd` is Ctrl, so the
-- chords below move to Alt and the Mac defaults they leave to Rex are bound there too (CMD).
-- Set up with dt setup --rex, which links this to ~/.config/rex/init.lua (BOM.md, Rex,
-- has the ordered steps); PARITY.md's Rex section maps every behavior.
-- Rex runs this as Lua 5.1 inside its server: no \x escapes, no rex.sleep, and a PATH of /usr/bin:/bin.

-- dt remote supplies the SSH alias while the browser tunnel has its own lifetime.
if rex.host then
  rex.host { label = "Pi 400", endpoint = "ssh://pi-400", id = "host:566fea67-53ec-5d22-b43a-8d00c6752cb2" }
end

-- The Windows client has no Cmd: it reads `cmd` chords as Ctrl, which is the shell's modifier, and
-- ships its own Ctrl chords for the defaults. On a WSL server, the only one that client attaches
-- to, the Cmd chords move to Alt and Ctrl stays with the shell (PARITY.md, Rex).
local function wsl_kernel()
	local result = rex.exec({ "uname", "-r" })
	local release = ((result and result.ok and result.stdout) or ""):lower()
	return release:find("microsoft", 1, true) ~= nil
end
local CMD = wsl_kernel() and "alt" or "cmd"

-- iTerm2's stock Cmd+arrows switch tabs; Rex's defaults here are line start/end and split left/right.
rex.bind(CMD .. "+left", "client.tab.previous")
rex.bind(CMD .. "+right", "client.tab.next")
-- With the tabs in a column beside the panes (the Left Side toolbar layout), up and down are the
-- way through them; Cmd+Shift+Up/Down below go through the sessions. Rex's defaults here jump to
-- the previous and next shell prompt, and the other terminals put the agent jumps on these keys.
rex.bind(CMD .. "+up", "client.tab.previous")
rex.bind(CMD .. "+down", "client.tab.next")
rex.bind("shift+" .. CMD .. "+left", "client.tab.move", { direction = "backward" })
rex.bind("shift+" .. CMD .. "+right", "client.tab.move", { direction = "forward" })
rex.bind("shift+" .. CMD .. "+l", "client.tab.rename")

rex.bind("ctrl+" .. CMD .. "+left", "pane.resize", { direction = "left", amount = 5 })
rex.bind("ctrl+" .. CMD .. "+right", "pane.resize", { direction = "right", amount = 5 })
rex.bind("ctrl+" .. CMD .. "+up", "pane.resize", { direction = "up", amount = 3 })
rex.bind("ctrl+" .. CMD .. "+down", "pane.resize", { direction = "down", amount = 3 })

-- A Rex session is what a Herdr space or a WezTerm workspace was; Rex's defaults here split up and down.
rex.bind("shift+" .. CMD .. "+up", "session.previous")
rex.bind("shift+" .. CMD .. "+down", "session.next")
-- Rex documents Cmd+P as its own default for this, but the key did nothing on 0.1.0 (1925).
rex.bind(CMD .. "+p", "pane.go_to")
-- Rex's default splits along the longer side here.
rex.bind(CMD .. "+enter", "client.window.fullscreen.toggle")
-- Break a pane out into a new tab; the Windows client lacks this action (alt+shift+b below).
if CMD == "cmd" then
  rex.bind("shift+" .. CMD .. "+b", "pane.move_to_new_tab")
end

-- The Mac app's defaults, whose chords the Windows client picks for itself (Ctrl+Shift+T for a new
-- tab where the Mac has Cmd+T). The overlay binds them on Alt as well; the client's stay as extras.
if CMD == "alt" then
  for index = 1, 9 do
    rex.bind("alt+" .. index, "client.tab.goto", { index = index })
  end
  rex.bind("alt+t", "client.tab.new")
  rex.bind("alt+d", "pane.split", { direction = "right" })
  rex.bind("alt+shift+d", "pane.split", { direction = "down" })
  rex.bind("alt+]", "pane.focus_next")
  rex.bind("alt+[", "pane.focus_previous")
  rex.bind("alt+shift+enter", "pane.zoom")
  -- The Windows client has no Move Pane to New Tab; its picker is the nearest action it has.
  rex.bind("alt+shift+b", "pane.move_to_tab")
  rex.bind("alt+f", "client.find.open")
  rex.bind("alt+k", "session.switch")
  rex.bind("alt+shift+p", "client.palette.toggle")
  	rex.bind("alt+c", "pane.copy")
	rex.bind("alt+shift+a", "pane.select_all")
	-- Directional pane focus, which that client binds nowhere; WezTerm's map puts Mac Cmd+Opt on
	-- Ctrl+Alt+Shift there, since Ctrl+Alt is the resize chord.
	rex.bind("ctrl+alt+shift+left", "pane.focus.left")
	rex.bind("ctrl+alt+shift+right", "pane.focus.right")
	rex.bind("ctrl+alt+shift+up", "pane.focus.up")
	rex.bind("ctrl+alt+shift+down", "pane.focus.down")
end

-- The scroll keys the other frontends have; Rex binds none by default.
rex.bind("shift+pageup", "client.scroll.page_up")
rex.bind("shift+pagedown", "client.scroll.page_down")

-- Opt+Backspace (delete word) and Shift+Enter (CSI-u, which keeps it apart from Return for OMP's
-- multiline composer) are bound with the broadcast keys at the end: those send their bytes always.

local TERMINAL = "com.superlogical.terminal"
-- The same file runs on a Mac and, as the server a remote client attaches to, on Linux. Only the
-- interpreter, the clipboard tool and the watcher differ between the two.
local function platform()
	if os.getenv("REX_PLATFORM") then
		return os.getenv("REX_PLATFORM")
	end
	local result = rex.exec({ "uname", "-s" })
	local name = (result and result.ok and result.stdout or ""):match("^%s*(%S+)") or ""
	return name == "Linux" and "linux" or "darwin"
end
local PLATFORM = platform()
-- python3 on a Mac server's PATH is Apple's 3.9; this is the interpreter wezterm/lib/platform.lua
-- names, and lib/python_runtime.py picks the same two (Linux takes the distro's).
local PYTHON = PLATFORM == "linux" and "/usr/bin/python3" or os.getenv("HOME") .. "/.local/bin/python3.12"
-- The checkout this file is linked from, so a worktree's init.lua runs that worktree's helpers.
local resolved = rex.exec({ "realpath", (debug.getinfo(1, "S").source:gsub("^@", "")) })
local REPO = resolved and resolved.ok and resolved.stdout:match("^(.*)/rex/[^/]*%s*$")

-- wsl/rex_commands.py answers what Rex cannot: exact argv, worktree leases, files on disk.
local function helper(arguments, stdin)
	if not REPO then
		error("init.lua is not linked from a dotfiles checkout", 0)
	end
	local argv = { PYTHON, "-B", REPO .. "/wsl/rex_commands.py" } -- link-ok: the helper must be this checkout's copy, so a linked command cannot replace the path
	for _, argument in ipairs(arguments) do
		argv[#argv + 1] = tostring(argument)
	end
	local result, failure = rex.exec(argv, { stdin = stdin, timeout = 25 })
	if result == nil then
		error(failure, 0)
	end
	if not result.ok then
		error((result.stderr:gsub("%s+$", "")), 0)
	end
	local answer = rex.json.decode(result.stdout)
	if answer == nil then
		error("rex_commands.py " .. tostring(arguments[1]) .. " printed no JSON", 0)
	end
	return answer
end

local function terminal(block_id, method, arguments)
	arguments = arguments or {}
	arguments.block_id = block_id
	local result, failure = rex.block.call(TERMINAL, method, arguments)
	if result == nil then
		error(failure, 0)
	end
	return result
end

local function foreground(block_id)
	local process = terminal(block_id, "process")
	if not process.foreground then
		error("the pane has no foreground process", 0)
	end
	return process.foreground
end

-- The tab (a Rex window) holding a pane, and the terminal panes in it.
local function tab_of(block_id)
	for _, window in ipairs(rex.session.view({}).windows) do
		local blocks, here = {}, false
		for _, layer in ipairs(window.layers) do
			for _, block in ipairs(layer.blocks) do
				here = here or block.block_id == block_id
				if block.creator_name == TERMINAL then
					blocks[#blocks + 1] = block.block_id
				end
			end
		end
		if here then
			return window, blocks
		end
	end
	error("the pane is in no tab", 0)
end

-- Split `anchor` and start a fresh copy of the program running as `pid` there, in its own leased
-- worktree (wsl/rex_commands.py plan). Returns the new block and the directory it started in.
local function clone_into(pid, anchor, direction, ratio, focus)
	local plan = helper({ "plan", pid })
	local created, failure = rex.session.new_split({
		anchor_id = anchor,
		direction = direction == "down" and "vertical" or "horizontal",
		side = "after",
		ratio = ratio,
		focus = focus,
		layout = rex.layout.block({ flavor = TERMINAL .. ".shell", options = { cwd = plan.cwd, command = plan.command } }),
	})
	if created == nil then
		if plan.receipt then
			pcall(helper, { "rollback" }, rex.json.encode(plan.receipt))
		end
		error(failure, 0)
	end
	return created.block_ids[1], plan.receipt and plan.cwd
end

-- Return the pool leases of clones whose program has exited, after the launch that triggered it.
local function sweep_leases(directory)
	rex.exec.start({ PYTHON, "-B", REPO .. "/wsl/program_clone_lease.py", "--sweep", directory }, { detach = true, stdout = false, stderr = false }) -- link-ok: this checkout's copy, as above
end

rex.action({
	name = "clone",
	title = "Clone Pane into a New Worktree",
	description = "Split and start a fresh copy of the pane's program in its own git worktree.",
	args = { direction = "string" },
	run = function(ctx, args)
		local _, leased = clone_into(foreground(ctx.block_id).pid, ctx.block_id, args.direction, nil, true)
		if leased then
			sweep_leases(leased)
		end
	end,
})
rex.bind(CMD .. "+e", "clone", { direction = "right" })
rex.bind("shift+" .. CMD .. "+e", "clone", { direction = "down" })

-- Smallest pane worth reading, in cells; the same numbers as wezterm/lib/panes.lua.
local FAN_MIN_COLS, FAN_MIN_ROWS, FAN_MAX_ROWS, FAN_MAX_PANES = 75, 22, 2, 8

rex.action({
	name = "fan_out",
	title = "Fan Out into an Even Grid",
	description = "Fill the pane's space with a grid of clones, each in its own git worktree.",
	run = function(ctx)
		local size = terminal(ctx.block_id, "size")
		local cols = math.max(1, math.floor(size.columns / FAN_MIN_COLS))
		local rows = math.max(1, math.min(FAN_MAX_ROWS, math.floor(size.rows / FAN_MIN_ROWS)))
		while cols * rows > FAN_MAX_PANES and cols > 1 do
			cols = cols - 1
		end
		-- Rex shows an action's error as a large dialog, so "nothing to do" returns quietly.
		if cols * rows <= 1 then
			return
		end
		local pid, leased = foreground(ctx.block_id).pid, nil
		local function split_even(first, count, direction)
			local parts, rest = { first }, first
			for i = 1, count - 1 do
				local directory
				rest, directory = clone_into(pid, rest, direction, 1 / (count - i + 1), false)
				leased = leased or directory
				parts[#parts + 1] = rest
			end
			return parts
		end
		-- A failure stops the grid and keeps what already launched: a started program may hold work.
		local ok, failure = pcall(function()
			for _, column in ipairs(split_even(ctx.block_id, cols, "right")) do
				split_even(column, rows, "down")
			end
		end)
		-- After the grid's own leases, so the sweep never contends with them for the pool.
		if leased then
			sweep_leases(leased)
		end
		if not ok then
			error("fan-out stopped; created panes retained: " .. tostring(failure), 0)
		end
	end,
})
-- Rex's defaults here are Go to Directory and, while find is open, Find Previous.
rex.bind("shift+" .. CMD .. "+g", "fan_out")

-- The tabs of the session, in order.
local function tab_ids()
	local ids = {}
	for _, window in ipairs((rex.session.view({}) or {}).windows or {}) do
		ids[#ids + 1] = window.window_id
	end
	return ids
end

-- After a close: a session left with no tab shows nothing, so it goes too; a tab that went leaves
-- the tab that moved into its place active, or the last one, not the first as the app picks.
local function settle_tabs(session_id, before, window_id)
	local after = tab_ids()
	if #after == 0 then
		-- The sidebar's order is the list's. As for tabs, the session that moves into the gap is shown
		-- next, or the last one; the app shows the first.
		local sessions = ((rex.call("session.list", {})) or {}).sessions or {}
		rex.call("session.destroy", { session_id = session_id })
		for position, listed in ipairs(sessions) do
			if listed.session_id == session_id then
				local target = sessions[position + 1] or sessions[position - 1]
				if target then
					rex.client.queue("session.select", { session_id = target.session_id })
				end
				break
			end
		end
		return
	end
	for _, id in ipairs(after) do
		if id == window_id then
			return
		end
	end
	for position, id in ipairs(before) do
		if id == window_id then
			rex.call("session.focus_window", { session_id = session_id, window_id = after[math.min(position, #after)] })
			return
		end
	end
end

rex.action({
	name = "close_pane",
	title = "Close Pane, Agent Exits First",
	description = "Close the pane at once; Claude, Codex and Devin get their exit command and up to 5 s first.",
	run = function(ctx)
		local block = ctx.block_id
		-- Before the agent goes: a pane that closes with it takes its tab along, and the position is lost.
		local here, window = pcall(tab_of, block)
		local before = tab_ids()
		-- A pane whose process cannot be read still closes.
		local read, agent = pcall(function()
			local pid = foreground(block).pid
			local found = helper({ "agent", pid })
			found.pid = pid
			return found
		end)
		if read and agent.exit then
			-- A pane whose command was the agent closes by itself the moment the agent goes (a clone's
			-- Ctrl+C takes its wrapping shell too), and a write to it then fails: that is the close done.
			pcall(function()
				-- Ctrl+C clears typed input or interrupts a turn.
				terminal(block, "write", { data = "\3" })
				-- A second Ctrl+C on an idle Codex composer quits it; the exit text would then land in the shell.
				if not helper({ "wait-exit", agent.pid, agent.start, 0.3 }).exited and foreground(block).pid == agent.pid then
					terminal(block, "write", { data = agent.exit })
					-- Enter goes separately, or the command arrives as one paste and is not submitted.
					helper({ "wait-exit", agent.pid, agent.start, 0.2 })
					terminal(block, "write", { data = "\r" })
					helper({ "wait-exit", agent.pid, agent.start, 5 })
				end
			end)
		end
		local closed, failure = rex.call("block.close", { session_id = ctx.session_id, block_id = block })
		-- An error is a dialog, so only a pane that is still there is one.
		if closed == nil and pcall(tab_of, block) then
			error(failure, 0)
		end
		-- The last pane takes its tab with it.
		settle_tabs(ctx.session_id, before, here and window.window_id)
	end,
})
-- Rex's default closes the pane at once, which ends an agent mid-turn.
rex.bind(CMD .. "+w", "close_pane")

-- Rex's default for this chord closes the window; this closes the tab the pane is in.
rex.action({
	name = "close_tab",
	title = "Close Tab",
	description = "Close the tab and everything in it, and keep the tab position.",
	run = function(ctx)
		local window = tab_of(ctx.block_id)
		local before = tab_ids()
		local closed, failure = rex.call("session.close_window", { session_id = ctx.session_id, window_id = window.window_id })
		if closed == nil then
			error(failure, 0)
		end
		settle_tabs(ctx.session_id, before, window.window_id)
	end,
})
rex.bind("shift+" .. CMD .. "+w", "close_tab")

rex.action({
	name = "pane_to_window",
	title = "Move Pane to New Window",
	run = function()
		rex.client.queue("pane.move_to_new_tab")
		rex.client.queue("client.tab.move_to_new_window")
	end,
})
-- Cmd+N makes a session here, the unit a project lives in; Rex's default for it opens a window.
rex.bind(CMD .. "+n", "session.new")
rex.bind("shift+" .. CMD .. "+n", "pane_to_window")

rex.action({
	name = "save_scrollback",
	title = "Save Scrollback to Handoff",
	description = "Write the pane's history to .agent-local/handoff/ and copy the file's path.",
	run = function(ctx)
		local part = terminal(ctx.block_id, "format", { format = "text", trim = true })
		local pieces, read = { part.content }, #part.content
		-- A history too large for one reply names the rest by id.
		while part.id do
			local more = terminal(ctx.block_id, "blob_read", { id = part.id, offset = read })
			pieces[#pieces + 1] = more.data
			read = read + #more.data
			if more.eof or #more.data == 0 then
				break
			end
		end
		local process = terminal(ctx.block_id, "process")
		local arguments = { "scrollback", process.foreground and process.foreground.cwd or process.home }
		-- A full-screen program keeps no scrollback, so the history above is one page. Naming the
		-- program lets the helper put an agent's own conversation ahead of it.
		if process.foreground and terminal(ctx.block_id, "modes").screen == "alternate" then
			arguments[3] = process.foreground.pid
		end
		helper(arguments, table.concat(pieces))
	end,
})
-- Rex's default toggles the toolbar layout here.
rex.bind("shift+" .. CMD .. "+s", "save_scrollback")

rex.action({
	name = "toggle_appearance",
	title = "Toggle Light and Dark Mode",
	description = "Flip the shared appearance state the other terminals and the prompt read, and Rex with it.",
	run = function()
		local mode = helper({ "appearance" }).mode
		rex.client.queue("client.appearance.switch_mode", { mode = mode })
	end,
})
rex.bind("shift+" .. CMD .. "+t", "toggle_appearance")

-- Rex keeps themes in its settings and ships no Catppuccin; these files hold the palette's colours
-- in Ghostty's format (tests/repo/palette_test.py pins them). An import also selects the theme, so
-- Mocha goes last for the dark default; Settings > Themes sets one per mode (BOM.md).
rex.action({
	name = "import_themes",
	title = "Import Catppuccin Themes",
	description = "Add this repo's Catppuccin Latte and Mocha to Rex's custom themes.",
	run = function()
		if not REPO then
			error("init.lua is not linked from a dotfiles checkout", 0)
		end
		rex.client.queue("client.theme.import", { path = REPO .. "/rex/themes/catppuccin-latte" })
		rex.client.queue("client.theme.import", { path = REPO .. "/rex/themes/catppuccin-mocha" })
	end,
})

-- Program status records (OSC 7501), which bin/agent-notify.sh writes for the agent hooks.
local ATTENTION = { blocked = 1, error = 2, done = 3 }
local SHELLS = { zsh = true, bash = true, fish = true, sh = true, dash = true }

-- A pane's status records, or none once its program has gone: Rex keeps a record after the process
-- that wrote it exits (checked 2026-11-11, 0.1.0-preview.14), so a bare shell at its prompt, the
-- foreground with no shell above it, holds a leftover. A wrapper script keeps its shell above it.
local function agent_records(block_id)
	local status = rex.block.call(TERMINAL, "program_status", { block_id = block_id })
	local records = status and status.records or {}
	if #records == 0 then
		return records
	end
	local process = rex.block.call(TERMINAL, "process", { block_id = block_id })
	local front = process and process.foreground
	if front and SHELLS[front.name or ""] then
		for _, ancestor in ipairs(process.ancestors or {}) do
			if SHELLS[ancestor.name or ""] then
				return records
			end
		end
		return {}
	end
	return records
end

rex.action({
	name = "jump_agent",
	title = "Jump to the Next Agent That Needs You",
	description = "Focus the next pane whose program is waiting, then failed, then done.",
	run = function(ctx)
		local best, rank
		for _, window in ipairs(rex.session.view({}).windows) do
			for _, layer in ipairs(window.layers) do
				for _, block in ipairs(layer.blocks) do
					local records = block.creator_name == TERMINAL and block.block_id ~= ctx.block_id
						and agent_records(block.block_id)
					for _, record in ipairs(records or {}) do
						local found = ATTENTION[record.state]
						if found and (not rank or found < rank) then
							best, rank = block.block_id, found
						end
					end
				end
			end
		end
		if not best then
			return
		end
		local focused, failure = rex.session.focus_block({ block_id = best })
		if focused == nil then
			error(failure, 0)
		end
	end,
})
-- Palette only: Cmd+Down, its chord in the other terminals, walks the tabs here. Rex's Activity
-- view (Cmd+.) lists the waiting programs of every session.

-- Cmd+K, the clear chord everywhere else, stays Rex's session picker; this one has no Rex default.
rex.bind("ctrl+" .. CMD .. "+k", TERMINAL .. ".clear")

-- Lists: an action cannot wait for a choice (30 s, and Rex has no prompt to ask with), so it opens
-- a floating pane over the tab that runs fzf (wsl/rex_commands.py, POPUPS). The program acts on
-- the choice itself with the rex CLI, which a pane has on its PATH and the server does not, and
-- Rex closes the pane when the program exits. It is told the pane the key was pressed in because
-- focus does not return there by itself.
local function popup(window_id, ...)
	if not REPO then
		error("init.lua is not linked from a dotfiles checkout", 0)
	end
	local created, failure = rex.session.new_layer({
		window_id = window_id,
		bounds = { 0.2, 0.15, 0.6, 0.7 },
		focus = true,
		-- The default shell option gives the command the login shell's PATH, where fzf is.
		layout = rex.layout.block({ flavor = TERMINAL .. ".shell", options = { command = { PYTHON, "-B", REPO .. "/wsl/rex_commands.py", ... } } }), -- link-ok: this checkout's copy, as above
	})
	if created == nil then
		error(failure, 0)
	end
end

rex.action({
	name = "shortcut_help",
	title = "Show the Shortcut List",
	description = "A list to filter of every key this config binds and the Rex defaults it leaves alone.",
	run = function(ctx)
		-- The app's own actions have titles only in the list the pressing client reports.
		popup(nil, "shortcuts", ctx.session_id, ctx.block_id or "", ctx.client_id or "")
	end,
})
-- Rex's default toggles the sidebar here; Toggle Sidebar stays in the palette.
rex.bind(CMD .. "+/", "shortcut_help")

local function pane_picker(mode)
	return function(ctx)
		local window, terminals = tab_of(ctx.block_id)
		-- With no other pane there is nothing to choose, and an error would be a dialog.
		if #terminals > 1 then
			popup(window.window_id, "pick-pane", ctx.session_id, ctx.block_id, mode)
		end
	end
end

rex.action({ name = "pick_pane", title = "Jump to a Pane by Letter", run = pane_picker("jump") })
rex.action({ name = "swap_pane", title = "Swap with a Pane by Letter", run = pane_picker("swap") })
rex.bind(CMD .. "+j", "pick_pane")
rex.bind("shift+" .. CMD .. "+j", "swap_pane")

-- The keyboard form of the other frontends' Cmd+Shift+click on a path: Rex has no mouse bindings.
rex.action({
	name = "open_path",
	title = "Open a Path from the Screen in the Editor",
	description = "List the files the pane's recent output names; the chosen one opens in fresh in a split to the right.",
	run = function(ctx)
		popup(tab_of(ctx.block_id).window_id, "open-path", ctx.session_id, ctx.block_id)
	end,
})
-- No Rex default on this chord.
rex.bind("shift+" .. CMD .. "+o", "open_path")

-- Quick select: copy a path, hash or URL off the screen without the mouse. The chord is WezTerm's.
rex.action({
	name = "quick_copy",
	title = "Copy a Path, Hash or URL from the Screen",
	run = function(ctx)
		popup(tab_of(ctx.block_id).window_id, "quick-select", ctx.session_id, ctx.block_id, "copy")
	end,
})
rex.bind("ctrl+shift+space", "quick_copy")
rex.action({
	name = "open_url",
	title = "Open a URL from the Screen",
	run = function(ctx)
		popup(tab_of(ctx.block_id).window_id, "quick-select", ctx.session_id, ctx.block_id, "url")
	end,
})

-- Herdr walks its agent sidebar in order. Rex has no such list to walk, so an agent here is a
-- pane holding a status record in any state, and the order is the tabs', then the view's.
rex.action({
	name = "previous_agent",
	title = "Go to the Previous Agent",
	description = "Focus the pane with a program status that comes before this one, wrapping around.",
	run = function(ctx)
		-- The other agents, and how many of them precede the pane the key was pressed in.
		local agents, before = {}, 0
		for _, window in ipairs(rex.session.view({}).windows) do
			for _, layer in ipairs(window.layers) do
				for _, block in ipairs(layer.blocks) do
					if block.block_id == ctx.block_id then
						before = #agents
					elseif block.creator_name == TERMINAL then
						if #agent_records(block.block_id) > 0 then
							agents[#agents + 1] = block.block_id
						end
					end
				end
			end
		end
		local target = agents[before] or agents[#agents]
		if not target then
			return
		end
		local focused, failure = rex.session.focus_block({ block_id = target })
		if focused == nil then
			error(failure, 0)
		end
	end,
})
-- Palette only, like jump_agent: Cmd+Up walks the tabs here.

-- A Rex session is what the other frontends call a project workspace; the list adds the
-- directories zoxide knows, and a chosen directory gets one session (wsl/rex_commands.py workspace).
rex.action({
	name = "workspace",
	title = "Switch Project Workspace",
	description = "List the sessions and the directories zoxide knows; a directory opens in a session of its own.",
	run = function(ctx)
		-- Only the app can show another session, so the program is told which client asked.
		popup(nil, "workspace", ctx.session_id, ctx.block_id or "", ctx.client_id or "")
	end,
})

-- reviewr is a Herdr plugin, but its review UI is an ordinary program (wsl/rex_commands.py review).
-- Without Herdr's socket its Send and last-turn scope do nothing; copy comments with `y` instead.
rex.action({
	name = "review",
	title = "Toggle the Diff Review Pane",
	description = "Open reviewr on the pane's git worktree in a split to the right; pressed again, close it.",
	run = function(ctx)
		local _, terminals = tab_of(ctx.block_id)
		-- Pressed again, or from the review pane: the tab's review panes close, unsent comments with them.
		local closed = false
		for _, block in ipairs(terminals) do
			local process = rex.block.call(TERMINAL, "process", { block_id = block })
			if process and process.foreground and process.foreground.name == "herdr-reviewr" then
				rex.call("block.close", { session_id = ctx.session_id, block_id = block })
				closed = true
			end
		end
		if closed then
			return
		end
		local plan = helper({ "review", foreground(ctx.block_id).cwd or "" })
		-- Outside a git worktree there is nothing to review, and an error would be a dialog.
		if not plan.command then
			return
		end
		local created, failure = rex.session.new_split({
			anchor_id = ctx.block_id,
			direction = "horizontal",
			side = "after",
			focus = true,
			layout = rex.layout.block({ flavor = TERMINAL .. ".shell", options = { cwd = plan.cwd, command = plan.command } }),
		})
		if created == nil then
			error(failure, 0)
		end
	end,
})
-- No Rex default on this chord.
rex.bind("shift+" .. CMD .. "+v", "review")

-- Broadcast (tmux's synchronize-panes): while it is on, what you type also goes to every other pane
-- of the tab. Rex has no catch-all key handler, so each key to mirror is bound, as
-- wezterm/lib/broadcast.lua does; keys it does not list reach the focused pane only.
-- The keys are bound to functions for good, not kept in a key mode: entering a mode raises a panel
-- listing its keys, 140 rows over the tab, which Hide Key Sequence Hints does not hide, and a key
-- bound from inside an action never reaches the app (both seen on 0.1.0 build 1925). With
-- broadcast off a function returns false and Rex sends the key to the pane as if it were unbound.
local BADGE = "● BROADCAST · "
local broadcasting = {} -- session id -> the window (tab) being broadcast to

local function stop_broadcast(ctx)
	broadcasting[ctx.session_id] = nil
	-- Whichever tab carries the badge: a config reload forgets which one it was.
	for _, window in ipairs(rex.session.view({}).windows) do
		if (window.label or ""):sub(1, #BADGE) == BADGE then
			rex.session.set_window_label({ window_id = window.window_id, label = window.label:sub(#BADGE + 1) })
		end
	end
end

-- The panes a key goes to, or nil when it is not this pane's tab being broadcast to. After a tab
-- switch the broadcast turns itself off: typing must never leak into another tab.
local function broadcast_targets(ctx)
	local target = broadcasting[ctx.session_id]
	if not target then
		return nil
	end
	local found, window, blocks = pcall(tab_of, ctx.block_id)
	if found and window.window_id == target then
		return blocks
	end
	stop_broadcast(ctx)
	return nil
end

rex.action({
	name = "broadcast",
	title = "Toggle Broadcast to Every Pane in the Tab",
	run = function(ctx)
		local window, blocks = tab_of(ctx.block_id)
		-- A badge with no state is a broadcast a config reload cut short; the press clears it.
		if broadcasting[ctx.session_id] or (window.label or ""):sub(1, #BADGE) == BADGE then
			stop_broadcast(ctx)
			return
		end
		-- With no other pane there is nothing to mirror to; the missing badge is the answer.
		if #blocks < 2 then
			return
		end
		broadcasting[ctx.session_id] = window.window_id
		rex.session.set_window_label({ window_id = window.window_id, label = BADGE .. (window.label or "") })
	end,
})
rex.bind(CMD .. "+b", "broadcast")

-- Cmd+V stays an action: a function on it, even one that returns false, stops the app's paste.
rex.action({
	name = "paste",
	title = "Paste, into Every Pane While Broadcasting",
	run = function(ctx)
		local blocks = broadcast_targets(ctx)
		if not blocks then
			rex.client.queue("pane.paste")
			return
		end
		local text
		if PLATFORM == "linux" then
			-- The pane is on this server; the clipboard is the Windows one, which the helper reads.
			text = helper({ "read-clipboard" }).text
		else
			local clipboard = rex.exec({ "pbpaste" })
			if not (clipboard and clipboard.ok) then
				error("broadcast: cannot read the clipboard", 0)
			end
			text = clipboard.stdout
		end
		for _, block in ipairs(blocks) do
			rex.call("block.event", { session_id = ctx.session_id, block_id = block, event = { type = "paste", payload = { text = text } } })
		end
	end,
})
rex.bind(CMD .. "+v", "paste")

-- `own`: the key has no meaning of its own in a terminal (Rex's default, or this file's, gave it
-- one), so with broadcast off its bytes still go to the pane it was pressed in.
local function mirror(key, data, own)
	rex.bind(key, function(ctx)
		local blocks = broadcast_targets(ctx) or (own and { ctx.block_id })
		if not blocks then
			return false
		end
		for _, block in ipairs(blocks) do
			rex.block.call(TERMINAL, "write", { block_id = block, data = data })
		end
		return true
	end)
end

-- The bytes assume a US-ANSI layout, as the WezTerm table does.
for byte = string.byte("a"), string.byte("z") do
	local letter = string.char(byte)
	mirror(letter, letter)
	mirror("shift+" .. letter, letter:upper())
	mirror("ctrl+" .. letter, string.char(byte - 96))
end
local SHIFTED_DIGITS = ")!@#$%^&*("
for digit = 0, 9 do
	mirror(tostring(digit), tostring(digit))
	mirror("shift+" .. digit, SHIFTED_DIGITS:sub(digit + 1, digit + 1))
end
for _, key in ipairs({
	{ "-", "_" }, { "=", "+" }, { "[", "{" }, { "]", "}" }, { "\\", "|" }, { ";", ":" },
	{ "'", '"' }, { ",", "<" }, { ".", ">" }, { "/", "?" }, { "`", "~" },
}) do
	mirror(key[1], key[1])
	mirror("shift+" .. key[1], key[2])
end
-- Keys that are not text: the bytes a terminal sends for them, so a shell or an agent cannot tell.
for _, key in ipairs({
	{ "space", " " }, { "shift+space", " " }, { "ctrl+space", "\0" },
	{ "enter", "\r" }, { "shift+enter", "\27[13;2u", true },
	{ "tab", "\t" }, { "shift+tab", "\27[Z" },
	{ "backspace", "\127" },
	{ "esc", "\27" }, { "delete", "\27[3~" },
	{ "up", "\27[A" }, { "down", "\27[B" }, { "right", "\27[C" }, { "left", "\27[D" },
	{ "home", "\27[H" }, { "end", "\27[F" }, { "pageup", "\27[5~" }, { "pagedown", "\27[6~" },
}) do
	mirror(key[1], key[2], key[3])
end
-- Natural text editing moves with Cmd: in the Windows client these are Ctrl+Backspace (a word) and
-- Alt+Backspace (to the line start), and word motion is Ctrl+Left/Right; Alt+Left/Right are the tab
-- chords above. The bytes are the same, so the shell and a full-screen program cannot tell.
local EDITING = CMD == "alt"
	and { { "ctrl+left", "\27b", true }, { "ctrl+right", "\27f", true },
		{ "ctrl+backspace", "\27\127", true }, { "alt+backspace", "\21", true } }
	or { { "alt+left", "\27b", true }, { "alt+right", "\27f", true },
		{ "alt+backspace", "\27\127", true }, { "cmd+backspace", "\21", true } }
for _, key in ipairs(EDITING) do
	mirror(key[1], key[2], key[3])
end

-- Watcher: keep this block last. --------------------------------------------------------------
-- rex/watch.lua holds what this file cannot, event handlers and a timer: the notification for a
-- waiting agent and the light/dark state the other terminals share. Each load of this file by a
-- server replaces the running copy, so an edit to watch.lua takes effect on `rex config reload`.
local function start_watcher()
	if not REPO then
		return
	end
	-- What this file runs is a child of whoever loaded it. Only a server may touch the watcher:
	-- `rex config check` and `rex do init.lua --action` load the file in a CLI process.
	local parent = rex.exec({ "sh", "-c", 'ps -o comm= -p "$PPID"; ps -o args= -p "$PPID"; id -u' })
	local binary, command, user = (parent and parent.ok and parent.stdout or ""):match("^([^\n]+)\n([^\n]+)\n(%d+)")
	if not binary or command:sub(1, #binary + 8) ~= binary .. " server " then
		return
	end
	-- The server's PATH has no `rex`, and its own executable is the CLI. A server started by bare
	-- name gets the app's copy on a Mac, or the installed one on Linux; when that is absent the start
	-- below fails and nothing runs.
	if binary:sub(1, 1) ~= "/" then
		if PLATFORM == "linux" then
			binary = os.getenv("HOME") .. "/.local/bin/rex"
		else
			binary = os.getenv("HOME") .. "/Library/Application Support/com.superlogical.rex/RexServer/Versions/Current/Rex Server.app/Contents/MacOS/rex"
		end
	end
	-- One watcher per user, found by its command line and not a pid file: there is no state to go
	-- stale and no recycled pid to end by mistake, and a copy left by another checkout goes too.
	rex.exec({ "pkill", "-U", user, "-f", " do /.*/rex/watch\\.lua --all" })
	-- Detached, or the server stops it when this load returns; its output has nowhere bounded to go.
	-- When the server goes away `rex do` exits by itself ("server went away", status 4, seen on
	-- 0.1.0-preview.14; the docs promise it only for `rex events`). REX_AUTOSTART=0 keeps a watcher
	-- that outlives its server from starting a new one.
	rex.exec.start({ binary, "do", REPO .. "/rex/watch.lua", "--all" },
		{ detach = true, stdout = false, stderr = false, env = { REX_AUTOSTART = "0", REX_PLATFORM = PLATFORM } })
end
start_watcher()
-- End of the watcher block. -------------------------------------------------------------------
