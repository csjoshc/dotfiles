--# selene: allow(undefined_variable)
-- Rex's watcher: the two things rex/init.lua cannot do, because a config file gets no events and no
-- timers. The end of init.lua keeps one copy running as `rex do watch.lua --all`, with its output
-- discarded; run that command by hand in a Rex pane to read what it logs.
-- Rex runs a script as Lua 5.1 in the CLI process: no \x escapes.
--
-- Seams for tests and trial runs: REX_WATCH_NOTIFIER names a program to run with the title and the
-- body in place of osascript, for every notice, and REX_WATCH_APPEARANCE=off stops the appearance follow.
-- REX_PLATFORM is what init.lua passes to the copy it starts; a copy run by hand asks uname.

-- The Mac client gets the desktop notice and follows the shared appearance file. A Linux server
-- serves a client on another machine: that client posts its own notices, and this host's appearance
-- file says nothing about the app's theme, so neither runs here.
local function on_mac()
	if os.getenv("REX_PLATFORM") then
		return os.getenv("REX_PLATFORM") ~= "linux"
	end
	local result = rex.exec({ "uname", "-s" }, { timeout = 5 })
	return not (result and result.ok) or (result.stdout or ""):gsub("%s+$", "") ~= "Linux"
end
if not on_mac() then
	return
end

local NOTIFIER = os.getenv("REX_WATCH_NOTIFIER")
local APP = "com.superlogical.rex"

-- While Rex is behind another app or a locked screen it posts a status report itself, under its own
-- name and with a click that opens the tab (Settings > Notifications > Program Activity). In front it
-- shows only the tab's dot, so that is when this script's notice is the only one. lsappinfo needs no
-- permission; it names loginwindow as bundleID on a locked screen. An answer that cannot be read
-- counts as in front: two notices beat none.
local function rex_in_front()
	local result = rex.exec({ "/bin/sh", "-c", 'lsappinfo info -only bundleid "$(lsappinfo front)"' }, { timeout = 5 })
	local answer = result and result.ok and result.stdout or ""
	local front = answer:match('"CFBundleIdentifier"="([^"]*)"') or answer:match('bundleID="([^"]*)"')
	return not front or front == APP
end

local function notify(title, body)
	-- A record's text is whatever the program in the pane wrote, so it travels as arguments and is
	-- never part of the AppleScript. `--` keeps osascript from reading a leading dash as an option.
	local argv = { "osascript", "-e", "on run argv", "-e", "display notification (item 2 of argv) with title (item 1 of argv)",
		"-e", "end run", "--", title, body }
	if NOTIFIER and NOTIFIER ~= "" then
		argv = { NOTIFIER, title, body }
	elseif not rex_in_front() then
		return
	end
	local result, failure = rex.exec(argv, { timeout = 10, stdout = false })
	if not (result and result.ok) then
		rex.log("warn", "watch: notification not posted: " .. tostring(failure or result.stderr))
	end
end

-- The session and tab holding a pane, as "session / tab". A handler's calls default to the event's session.
local function place(block_id)
	local view = rex.session.view({}) or {}
	local names = { view.label ~= "" and view.label or nil }
	for index, window in ipairs(view.windows or {}) do
		for _, layer in ipairs(window.layers or {}) do
			for _, block in ipairs(layer.blocks or {}) do
				if block.block_id == block_id then
					-- A tab nobody named carries "Window <end of its id>", which the app never shows.
					local unnamed = (window.label or "") == "" or window.label == "Window " .. tostring(window.window_id):sub(-8)
					names[#names + 1] = unnamed and "tab " .. index or window.label
				end
			end
		end
	end
	return table.concat(names, " / ")
end

local NOTICE = { blocked = " is waiting", error = " failed" }
-- Block id -> record id -> the state last reported. Rex keeps at most 64 records per pane and
-- reports each one it drops, so honouring removals bounds this.
local states = {}

rex.on("terminal.program_status_changed", function(ctx, ev)
	local record, id = ev.record or {}, ev.id or ""
	local records = states[ctx.block_id] or {}
	states[ctx.block_id] = records
	local before = records[id]
	records[id] = record.state
	local notice = NOTICE[record.state]
	-- A program repeats its report (a new msg, progress) while the state stays the same.
	if not notice or before == record.state then
		return
	end
	-- Devin reports on the root record itself and its hook writes `agent-hook` (bin/notify-rex.sh): two
	-- records enter the state for one question, and the pane has already been announced.
	for other, state in pairs(records) do
		if other ~= id and state == record.state then
			return
		end
	end
	local app = record.effective_app or record.app
	local detail = { record.state == "blocked" and record.kind or nil }
	detail[#detail + 1] = record.msg
	local body, where = table.concat(detail, ": "), place(ctx.block_id)
	if body ~= "" and where ~= "" then
		body = body .. " (" .. where .. ")"
	end
	notify((app or "A program") .. notice, body ~= "" and body or where)
end)

rex.on("terminal.program_status_removed", function(ctx, ev)
	local records = states[ctx.block_id] or {}
	for _, id in ipairs(ev.ids or {}) do
		records[id] = nil
	end
	if next(records) == nil then
		states[ctx.block_id] = nil
	end
end)

-- Closing a session reports each of its blocks too.
rex.on("block_closed", function(_, ev)
	states[ev.block_id] = nil
end)

-- The word the other terminals share (lib/appearance.py): Rex's own Cmd+Shift+T writes it and
-- switches the app, and this makes the app follow a toggle made anywhere else.
local state_home = os.getenv("XDG_STATE_HOME")
local APPEARANCE = ((state_home and state_home ~= "") and state_home or os.getenv("HOME") .. "/.local/state") .. "/dotfiles/appearance"
local TICK, LONGEST_WAIT = 2, 256 -- seconds between reads; ticks between asks once the app keeps refusing
local applied -- the mode the app last took from here; nil at first, so a new watcher brings the app in line
local refusals, wait = 0, 0 -- asks refused in a row, and ticks to sit out before the next

local function follow_appearance()
	local file = io.open(APPEARANCE)
	local word = file and file:read("*a")
	if file then
		file:close()
	end
	local mode = word and word:match("^%s*(%a+)%s*$")
	if (mode ~= "light" and mode ~= "dark") or mode == applied then
		return
	end
	if wait > 0 then
		wait = wait - 1
		return
	end
	-- From a script this needs the app connected and its Remote Control setting on (off by default);
	-- without them it raises or fails, and that is the steady state on a machine that never turned it on.
	local ok, result, failure = pcall(rex.client.queue, "client.appearance.switch_mode", { mode = mode })
	if ok and (result or failure == nil) then
		applied, refusals = mode, 0
		return
	end
	if refusals == 0 then
		rex.log("warn", "watch: the app did not switch to " .. mode .. " (Settings > Server > Client Info > Remote Control): "
			.. tostring(ok and failure or result))
	end
	refusals = refusals + 1
	wait = math.min(2 ^ refusals, LONGEST_WAIT)
end

if os.getenv("REX_WATCH_APPEARANCE") ~= "off" then
	rex.every(TICK, follow_appearance)
end
