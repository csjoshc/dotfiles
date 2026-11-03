-- Agent status: which panes hold an agent that needs you or has finished, shown as tab colors and
-- icons, a badge, and macOS notifications. wezterm-notify (notify.sh) sets the pane user vars this
-- reads; Cmd+Shift+A jumps to the next one.
local wezterm = require("wezterm")
local platform = require("platform")
local broadcast = require("broadcast")
local tab_colors = require("look").tab_bar
local cwd_path = require("util").cwd_path
local status_files = require("status_files")

local M = {}

-- Agent status in the tab title. wezterm-notify sets the pane user var agent_status to
-- "waiting:<ts>", "error:<ts>" or "done:<ts>"; on Windows notify.ps1 writes the same value to a
-- per-pane file (status_files.lua). The flag shows on background tabs until you have looked at it.
-- GLOBAL needs flat string keys: nested tables can't be updated in place.
-- Tab and status-bar fill: orange needs you, red crashed or failed, green finished unseen.
-- Text is the theme's base color so it stays readable on every fill, active or not.
-- The same three colors live in iterm2/lib/agent.py and the tints in notify.sh.
local KIND_BG = { waiting = "#f5a142", error = "#f38ba8", done = "#a6e3a1" }
-- Most urgent first: jump order, tab fill precedence and badge order all follow it.
local KINDS = { "waiting", "error", "done" }
local RANK = { waiting = 0, error = 1, done = 2 }
local STATUS_FG = "#11111b"
-- Keep workspace and clock muted so agent badges carry the color.
local CONTEXT_FG = "#6c7086"

-- What this pane is telling you, if you have not looked yet: "waiting", "error" or "done" plus
-- the time it was raised, or nil. Only the pane that really has focus counts as seen, so unfocused panes in
-- the visible tab, or in another window, still raise a flag.
-- The pane's flag and the id to clear it with: the user var plus the mux pane id on Unix, the
-- status file plus the GUI pane id on Windows. Raises like get_user_vars() for a dead pane.
local function read_status(p)
	if platform.is_windows then
		local id = p:pane_id()
		return status_files.read(id), id
	end
	local vars = p:get_user_vars()
	return vars.agent_status, vars.agent_pane
end

-- Drop the pane's tint (Unix: wezterm-notify through the mux id) or its status file (Windows).
local function clear_flag(clear_id)
	if not clear_id then
		return
	end
	if platform.is_windows then
		status_files.clear(clear_id)
		require("wsl").clear_status(clear_id)
	else
		wezterm.background_child_process(platform.notify_clear_argv(clear_id))
	end
end

local function unseen_status(p, focused_id)
	local id = p:pane_id()
	-- A pane can vanish mid-pass (pane id not found in mux); one dead pane must not blank the rest.
	local ok, status = pcall(read_status, p)
	status = ok and status
	if not status or id == focused_id or status == wezterm.GLOBAL["seen_" .. id] then
		return nil
	end
	local kind = status:match("^(%a+):")
	if not RANK[kind] then
		return nil
	end
	return kind, tonumber(status:match(":(%d+)$")) or 0
end

-- Unseen panes per kind: { waiting = n, error = n, done = n }.
local function count_unseen(panes, focused_id)
	local counts = { waiting = 0, error = 0, done = 0 }
	for _, p in ipairs(panes) do
		local kind = unseen_status(p, focused_id)
		if kind then
			counts[kind] = counts[kind] + 1
		end
	end
	return counts
end

local function unseen_counts(tab)
	local ok, counts = pcall(function()
		local panes = wezterm.mux.get_tab(tab.tab_id):panes()
		return count_unseen(panes, wezterm.GLOBAL["focus_" .. tab.window_id])
	end)
	return ok and counts or { waiting = 0, error = 0, done = 0 }
end

-- The kind that should color a tab or badge: the most urgent one present, or nil.
local function top_kind(counts)
	for _, kind in ipairs(KINDS) do
		if counts[kind] > 0 then
			return kind
		end
	end
	return nil
end

-- Tab label: "<agent> . repo@branch" instead of the program's raw title (Claude puts a changing
-- symbol and task summary there). Agents are recognised by process name, or by the title when
-- the pane lives in the mux server and reports no process.
-- U+273B has no emoji form so it takes the tab color; U+2733 renders as a green color emoji.
local AGENT_LABEL = { claude = "\u{273b}", codex = "codex", opencode = "opencode", omp = "omp" }
local SHELLS = { zsh = true, bash = true, sh = true, fish = true }
-- ConPTY titles a WSL pane after its Windows host process, not the Linux program inside it.
local CONSOLE_HOSTS = { wslhost = true, wsl = true, conhost = true, openconsole = true }
-- Branch lookups shell out to git, so each cwd is cached. format-tab-title cannot run child
-- processes at all (it is not allowed to yield), so only update-status fills the cache.
local GIT_TTL = 30

-- "repo@branch" for the repo containing `cwd`, "" outside one. Results (including "not a repo")
-- are cached for GIT_TTL seconds. Detached HEADs show the short commit. With `refresh` false it
-- only reads the cache (stale entries included), which is all a tab redraw may do.
local function repo_label(cwd, refresh)
	if not cwd or cwd == "" then
		return ""
	end
	local key = "git_" .. cwd
	local cached = wezterm.GLOBAL[key]
	local ts, label
	if cached then
		ts, label = cached:match("^(%d+)\t(.*)$")
	end
	if not refresh then
		return label or ""
	end
	if ts and os.time() - tonumber(ts) < GIT_TTL then
		return label
	end
	label = ""
	local function git(...)
		local argv = { "git", "-C", cwd, ... }
		if require("wsl").is_path(cwd) then return require("wsl").run(argv, cwd) end
		return wezterm.run_child_process(argv)
	end
	local ok, out = git("rev-parse", "--show-toplevel", "--abbrev-ref", "HEAD")
	if ok then
		local top, branch = out:match("^([^\n]+)\n([^\n]+)")
		if top then
			if branch == "HEAD" then
				local sok, sha = git("rev-parse", "--short", "HEAD")
				branch = sok and sha:gsub("%s+$", "") or "detached"
			end
			label = top:gsub("^.*[/\\]", "") .. "@" .. branch
		end
	end
	wezterm.GLOBAL[key] = os.time() .. "\t" .. label
	return label
end

local function agent_name(pane_info)
	local proc = (pane_info.foreground_process_name or ""):gsub("^.*[/\\]", ""):gsub("%.exe$", "")
	if AGENT_LABEL[proc] then
		return proc
	end
	local title = pane_info.title or ""
	-- Claude Code leads its title with a star (U+2700 block), a braille spinner (U+2800 block) or
	-- a geometric state glyph such as a half circle (U+25xx).
	if title:find("^\226\156") or title:find("^\226[\160-\163]") or title:find("^\226\151")
		or title:lower():find("claude") then
		return "claude"
	end
	-- opencode titles read "OpenCode" or "OC | <session>"; OMP leads with its name.
	local lower = title:lower()
	if lower:find("^opencode") or lower:find("^oc |") then
		return "opencode"
	end
	if lower:find("^omp%f[%W]") then
		return "omp"
	end
	return nil
end

-- Drop leading symbols and spaces (non-ASCII bytes) so a spinner or star never reaches the tab.
local function plain_title(title)
	return (title:gsub("^[\128-\255%s]+", ""))
end

-- True when the title is the Windows console host ConPTY substitutes for a program's own title.
local function console_host_title(title)
	local name = title:lower():gsub("^.*[/\\]", ""):gsub("%.exe$", "")
	return CONSOLE_HOSTS[name] == true
end

-- The task summary an agent put in its title, minus the agent's own name and default titles.
local function task_summary(agent, title)
	local text = plain_title(title)
	text = text:gsub("^[Oo][Cc]%s*|%s*", "")
	text = text:gsub("^[Oo][Mm][Pp]%s*|%s*", "")
	local lower = text:lower()
	if lower == "claude code" or lower == "claude" or lower == "codex" or lower == "opencode" then
		return ""
	end
	return text
end

-- Last path component of cwd, tolerating trailing slashes and either separator; nil when empty.
local function dir_name(cwd)
	return ((cwd or ""):gsub("[/\\]+$", "")):match("([^/\\]+)$")
end

-- "<agent> . repo@branch . task summary"; the summary last, so truncation drops it first.
local function tab_label(pane_info)
	local agent = agent_name(pane_info)
	local state = platform.is_windows and require("wsl").state_for_id(pane_info.pane_id)
	local cwd = state and state.cwd or cwd_path(pane_info.current_working_dir)
	local repo = repo_label(cwd, false)
	local title = plain_title(pane_info.title or "")
	if console_host_title(title) then
		title = ""
	end
	local parts = {}
	if agent then
		parts[1] = AGENT_LABEL[agent]
	elseif title ~= "" and not SHELLS[title] then
		parts[1] = title
	end
	if repo ~= "" then
		parts[#parts + 1] = repo
	elseif agent then
		-- Outside a repo the glyph alone (Claude's star) says nothing about where the agent runs.
		local dir = dir_name(cwd)
		if dir then parts[#parts + 1] = dir end
	end
	if agent then
		local summary = task_summary(agent, pane_info.title or "")
		if summary ~= "" then
			parts[#parts + 1] = summary
		end
	end
	if #parts == 0 then
		-- A bare shell name says nothing and some shells set no title at all: use the directory.
		return dir_name(cwd) or title
	end
	return table.concat(parts, " \u{b7} ")
end

-- Hide the default workspace; project workspaces use their basename to save tab space.
local function context_items(window)
	local items = {}
	local ok, ws = pcall(function()
		return window:active_workspace()
	end)
	if ok and ws and ws ~= "" and ws ~= "default" then
		items[#items + 1] = { Foreground = { Color = CONTEXT_FG } }
		items[#items + 1] = { Text = ws:gsub("^.*/", "") .. "  " }
	end
	items[#items + 1] = { Foreground = { Color = CONTEXT_FG } }
	items[#items + 1] = { Text = wezterm.strftime("%H:%M") .. " " }
	return items
end

-- Whole-window summary for the right of the tab bar, so a waiting agent is visible even from a
-- single-tab fan-out.
local BADGE_TEXT = { waiting = "waiting", error = "failed", done = "done" }

local function status_summary(window, focused_id)
	local ok, counts = pcall(function()
		local panes = {}
		for _, tab in ipairs(window:mux_window():tabs()) do
			for _, p in ipairs(tab:panes()) do
				panes[#panes + 1] = p
			end
		end
		return count_unseen(panes, focused_id)
	end)
	-- A failed count must not hide the broadcast badge, so fall back to zero instead of returning.
	if not ok then
		counts = { waiting = 0, error = 0, done = 0 }
	end
	local items = broadcast.badge_items(window)
	local flash = wezterm.GLOBAL.flash_text
	-- A short-lived message from other modules (e.g. "saved scrollback"); toasts alone are silent.
	local flash_showing = flash and os.time() < (wezterm.GLOBAL.flash_until or 0)
	if flash_showing then
		items[#items + 1] = { Text = flash .. "  " }
	end
	local function badge(bg, text)
		items[#items + 1] = { Background = { Color = bg } }
		items[#items + 1] = { Foreground = { Color = STATUS_FG } }
		items[#items + 1] = { Attribute = { Intensity = "Bold" } }
		items[#items + 1] = { Text = text }
		items[#items + 1] = "ResetAttributes"
		items[#items + 1] = { Text = " " }
	end
	for _, kind in ipairs(KINDS) do
		if counts[kind] > 0 then
			badge(KIND_BG[kind], string.format(" %d %s ", counts[kind], BADGE_TEXT[kind]))
		end
	end
	-- Context is decoration, so it only appears when nothing needs your attention.
	if not top_kind(counts) and not flash_showing then
		for _, item in ipairs(context_items(window)) do
			items[#items + 1] = item
		end
	end
	return wezterm.format(items)
end

-- System notifications: macOS banners for agent events, so a waiting agent reaches you while
-- another app is in front. Only a status that first shows up while the window is unfocused
-- notifies (a focused window already shows it), only if it is fresh (so restarts and old
-- statuses stay quiet), and each status notifies once.
local NOTIFY = { waiting = "Agent is waiting", error = "Agent failed", done = "Agent finished" } -- drop a key to mute it
local NOTIFY_MAX_AGE_SECONDS = 30
-- WezTerm asks macOS for a provisional permission, so its notifications arrive quietly in
-- Notification Center, without a banner, until you promote them there. WezTerm deletes each one
-- after this long, so keep it long enough to find them. Ten minutes also clears old ones.
local NOTIFY_KEEP_MS = 10 * 60 * 1000

local function announce_new_statuses(window, announce)
	local ok, err = pcall(function()
		for _, tab in ipairs(window:mux_window():tabs()) do
			for _, p in ipairs(tab:panes()) do
				local id = p:pane_id()
				-- A pane can vanish mid-pass; skip it rather than failing the whole pass.
				local alive, status = pcall(read_status, p)
				status = alive and status
				if status and status ~= wezterm.GLOBAL["notified_" .. id] then
					wezterm.GLOBAL["notified_" .. id] = status
					local kind, ts = status:match("^(%a+):(%d+)$")
					if announce and NOTIFY[kind] and os.time() - tonumber(ts) <= NOTIFY_MAX_AGE_SECONDS then
						local name = tab:get_title()
						if name == "" then
							name = p:get_title()
						end
						wezterm.log_info("notify: " .. NOTIFY[kind] .. " - " .. name)
						-- Positional on purpose: toast_notification(title, message, url, timeout_ms).
						window:toast_notification(NOTIFY[kind], name, nil, NOTIFY_KEEP_MS)
					end
				end
			end
		end
	end)
	if not ok then
		-- Never let a failing notification pass go silent: that is how a bad call once hid for hours.
		wezterm.log_error("agent_status: notification pass failed: " .. tostring(err))
	end
end

-- Jump to the agent that most needs you: the longest-waiting pane, else the oldest failure, else
-- the longest-finished one, switching tabs if needed. Visiting a pane marks it seen, so pressing
-- again moves to the next.
local jump_to_next_agent = wezterm.action_callback(function(window, pane)
	pcall(function()
		local focused_id = pane:pane_id()
		local best
		for _, tab in ipairs(window:mux_window():tabs()) do
			for _, p in ipairs(tab:panes()) do
				local kind, ts = unseen_status(p, focused_id)
				if kind then
					local rank = RANK[kind]
					if not best or rank < best.rank or (rank == best.rank and ts < best.ts) then
						best = { tab = tab, pane = p, rank = rank, ts = ts }
					end
				end
			end
		end
		if best then
			best.tab:activate()
			best.pane:activate()
			-- Seen now, not on the next update-status, so a second press moves on.
			local ok, status, clear_id = pcall(read_status, best.pane)
			if ok and status then
				wezterm.GLOBAL["seen_" .. best.pane:pane_id()] = status
				clear_flag(clear_id)
			end
		end
	end)
end)
M.jump_to_next_agent = jump_to_next_agent

-- Warm the git cache for every tab's active pane, where child processes are allowed.
local function refresh_repo_labels(window)
	pcall(function()
		for _, tab in ipairs(window:mux_window():tabs()) do
			repo_label(require("util").pane_cwd(tab:active_pane()), true)
		end
	end)
end
M.refresh_repo_label = function(cwd)
	repo_label(cwd, true)
end

function M.apply()
	-- Only a new GUI owns pane-id reset. CLI config loads and GUI reloads must never
	-- erase records belonging to running WSL shells or their long-running agents.
	if platform.is_windows then
		wezterm.on("gui-startup", function()
			if not wezterm.GLOBAL.status_files_reset then
				wezterm.GLOBAL.status_files_reset = true
				status_files.clear_all()
			end
		end)
	end
	wezterm.on("update-status", function(window, pane)
		-- A dying window's is_focused() raises "empty and closed channel" and used to abort the
		-- rest of this tick. Keep the GUI thread moving.
		local focused = false
		pcall(function()
			focused = window:is_focused()
		end)
		refresh_repo_labels(window)
		broadcast.sync(window, pane)
		-- Looked at means the focused pane of a focused window. An active pane in an unfocused window
		-- is not in front of you, so the tab title needs to know which pane really has focus.
		local focus_key = "focus_" .. window:window_id()
		local focused_id = -1
		if focused then
			focused_id = pane:pane_id()
			-- The pane can already be gone (pane id not found in mux) on startup and while closing.
			local ok, status, clear_id = pcall(read_status, pane)
			if ok and status and status ~= wezterm.GLOBAL["seen_" .. focused_id] then
				wezterm.GLOBAL["seen_" .. focused_id] = status
				-- Looking at the pane drops its tint. The CLI wants the mux server's pane id, which
				-- the script publishes; pane:pane_id() is the GUI's own and does not match.
				clear_flag(clear_id)
			end
		end
		wezterm.GLOBAL[focus_key] = focused_id
		announce_new_statuses(window, not focused)
		pcall(function()
			window:set_right_status(status_summary(window, focused_id))
		end)
	end)

	local TAB_ICON = {
		waiting = wezterm.nerdfonts.fa_bell,
		error = wezterm.nerdfonts.fa_exclamation_triangle,
		done = wezterm.nerdfonts.fa_check,
	}
	wezterm.on("format-tab-title", function(tab, _, _, _, hover, max_width)
		local pane = tab.active_pane
		local counts = unseen_counts(tab)
		local style = tab.is_active and tab_colors.active_tab
			or (hover and tab_colors.inactive_tab_hover or tab_colors.inactive_tab)
		local flag, bg, fg = "", style.bg_color, style.fg_color
		if broadcast.marks_tab(tab.window_id, tab.tab_id) then
			flag = wezterm.nerdfonts.fa_signal .. " "
		end
		-- Monochrome icons keep a one-cell footprint; alert fills take precedence over hover.
		local kind = top_kind(counts)
		if kind then
			local n = counts[kind]
			flag = flag .. TAB_ICON[kind] .. (n > 1 and n or "") .. " "
			bg, fg = KIND_BG[kind], STATUS_FG
		end
		-- A name set with Cmd+Shift+L wins over the running program's title.
		local title = tab.tab_title ~= "" and tab.tab_title or tab_label(pane)
		-- Fan-out grids read by the count; a lone pane needs no plate.
		local count = tab.panes and #tab.panes > 1 and string.format(" \u{b7}%d", #tab.panes) or ""
		local index = tostring(tab.tab_index + 1)
		-- Two caps and two inner spaces cost four cells before the label; the curved caps leave the gap.
		local fixed_width = 4 + wezterm.column_width(index .. ": " .. flag)
		if fixed_width + wezterm.column_width(count) >= max_width then count = "" end
		if fixed_width >= max_width then
			-- In a crowded bar, keep the state before decoration or a partial title.
			local icons = wezterm.truncate_right(flag:gsub("%s", ""), max_width)
			local gap = icons ~= "" and " " or ""
			local room = math.max(0, max_width - wezterm.column_width(icons .. gap))
			index = wezterm.truncate_right(index, room)
			return {
				"ResetAttributes",
				{ Background = { Color = bg } },
				{ Foreground = { Color = fg } },
				{ Text = icons .. (index ~= "" and gap or "") },
				{ Attribute = { Underline = tab.is_active and "Single" or "None" } },
				{ Text = index },
				"ResetAttributes",
			}
		end
		local title_width = max_width - fixed_width - wezterm.column_width(count)
		if wezterm.column_width(title) > title_width then
			title = wezterm.truncate_right(title, title_width - 1) .. "…"
		end
		local text = ": " .. flag .. title .. count
		return {
			"ResetAttributes",
			{ Background = { Color = tab_colors.background } },
			{ Foreground = { Color = bg } },
			{ Text = wezterm.nerdfonts.ple_left_half_circle_thick },
			{ Background = { Color = bg } },
			{ Foreground = { Color = fg } },
			{ Text = " " },
			{ Attribute = { Underline = tab.is_active and "Single" or "None" } },
			{ Text = index },
			{ Attribute = { Underline = "None" } },
			{ Text = text .. " " },
			{ Background = { Color = tab_colors.background } },
			{ Foreground = { Color = bg } },
			{ Text = wezterm.nerdfonts.ple_right_half_circle_thick },
			"ResetAttributes",
		}
	end)
end

return M
