-- rex/watch.lua against a fake `rex` table: which status reports become a notification, what the
-- notifier is handed, and when the app is asked to change appearance.
-- Run by tests/terminal/rex_test.py as `lua rex_watch_test.lua <watch.lua> <state home>`, where
-- <state home>/dotfiles exists; prints "ok <count>".
local script, state_home = arg[1], arg[2]
local APPEARANCE = state_home .. "/dotfiles/appearance"
local env, world, handlers, timers

-- watch.lua reads its seams from the environment as it loads.
-- selene: allow(incorrect_standard_library_use)
os.getenv = function(name)
	return env[name]
end

local fake = {
	on = function(name, handler)
		handlers[name] = handler
	end,
	every = function(seconds, tick)
		timers[#timers + 1] = { seconds = seconds, tick = tick }
	end,
	log = function(level, message)
		world.logs[#world.logs + 1] = level .. " " .. message
	end,
	exec = function(argv, opts)
		assert(opts.timeout, "a notifier that hangs would hold up every later event")
		if argv[1] == "uname" then
			return { ok = true, stdout = world.uname or "Darwin\n" }
		end
		-- The question of which app is in front; everything else is a notifier.
		if argv[1] == "/bin/sh" then
			world.probes = world.probes + 1
			return world.front
		end
		world.execs[#world.execs + 1] = argv
		return world.exec_result
	end,
	session = {
		view = function()
			if not world.view then
				return nil, "no such session"
			end
			return world.view
		end,
	},
	client = {
		queue = function(name, args)
			world.asked[#world.asked + 1] = name .. " " .. args.mode
			if world.client == "raise" then
				error("no client to ask", 0)
			elseif world.client == "fail" then
				return nil, "remote control is off"
			end
			return {}
		end,
	},
}

local function write(word)
	local file = assert(io.open(APPEARANCE, "w"))
	file:write(word)
	file:close()
end

-- A fresh watcher, as a config reload starts one. `seams` replaces environment values; false unsets.
local function load(seams)
	env = { HOME = "/home/me", XDG_STATE_HOME = state_home, REX_WATCH_NOTIFIER = "notifier" }
	for name, value in pairs(seams or {}) do
		env[name] = value or nil
	end
	handlers, timers = {}, {}
	world = {
		execs = {}, logs = {}, asked = {}, exec_result = { ok = true, stderr = "" },
		probes = 0, front = { ok = true, stdout = '"CFBundleIdentifier"="com.superlogical.rex"\n' },
		view = { label = "work", windows = {
			{ window_id = "window:01a1-aaaa1111", label = "agents", layers = { { blocks = { { block_id = "a" }, { block_id = "b" } } } } },
			{ window_id = "window:01a1-bbbb2222", label = "Window bbbb2222", layers = { { blocks = { { block_id = "c" } } } } },
		} },
	}
	os.remove(APPEARANCE)
	-- watch.lua reads the global Rex gives every script.
	-- selene: allow(global_usage)
	_G.rex = fake
	dofile(script)
end

local count = 0
local function case(name, body)
	load()
	local ok, failure = pcall(body)
	if not ok then
		io.stderr:write(name .. ": " .. tostring(failure) .. "\n")
		os.exit(1)
	end
	count = count + 1
end

local function report(block, id, record)
	handlers["terminal.program_status_changed"]({ session_id = "s", block_id = block }, { id = id, record = record, reason = "report" })
end

local function removed(block, ids)
	handlers["terminal.program_status_removed"]({ session_id = "s", block_id = block }, { ids = ids, reason = "clear" })
end

-- Every notifier call so far, one per line, as "title|body".
local function notices()
	local lines = {}
	for index, argv in ipairs(world.execs) do
		assert(argv[1] == "notifier" and #argv == 3, "not a notifier call")
		lines[index] = argv[2] .. "|" .. argv[3]
	end
	return table.concat(lines, "\n")
end

local function same(got, expected)
	assert(got == expected, "expected:\n" .. expected .. "\ngot:\n" .. got)
end

local function tick(times)
	for _ = 1, times or 1 do
		timers[1].tick({ origin = "timer" })
	end
end

case("entering blocked notifies once and says who, what and where", function()
	report("a", "", { state = "working", app = "devin", effective_app = "devin" })
	same(notices(), "")
	report("a", "", { state = "blocked", kind = "question", app = "devin", effective_app = "devin" })
	same(notices(), "devin is waiting|question (work / agents)")
	-- The same state again, as a program sends when only its message changes.
	report("a", "", { state = "blocked", kind = "question", app = "devin", effective_app = "devin", msg = "Pick one" })
	same(notices(), "devin is waiting|question (work / agents)")
end)

case("blocked after idle notifies again", function()
	report("a", "", { state = "blocked", app = "demo", msg = "Pick one", kind = "question" })
	report("a", "", { state = "idle", app = "demo" })
	report("a", "", { state = "blocked", app = "demo", msg = "Pick again", kind = "permission" })
	same(notices(), "demo is waiting|question: Pick one (work / agents)\ndemo is waiting|permission: Pick again (work / agents)")
end)

case("a hook's record has no app, kind or message, and an unnamed tab is named by position", function()
	report("c", "agent-hook", { state = "blocked", id = "agent-hook" })
	same(notices(), "A program is waiting|work / tab 2")
end)

case("an error notifies; working, idle and done do not", function()
	for _, state in ipairs({ "working", "idle", "done" }) do
		report("a", "", { state = state, app = "demo" })
	end
	same(notices(), "")
	-- `kind` belongs to blocked only.
	report("a", "", { state = "error", app = "demo", kind = "question", msg = "rsync failed" })
	report("a", "", { state = "error", app = "demo", msg = "rsync failed" })
	report("b", "agent-hook", { state = "error" })
	same(notices(), "demo failed|rsync failed (work / agents)\nA program failed|work / agents")
end)

case("blocked to error is a new notification", function()
	report("a", "", { state = "blocked", app = "demo" })
	report("a", "", { state = "error", app = "demo" })
	same(notices(), "demo is waiting|work / agents\ndemo failed|work / agents")
end)

case("an agent and its hook both reporting one question notify once per pane", function()
	report("a", "", { state = "blocked", kind = "question", app = "devin", effective_app = "devin" })
	report("a", "agent-hook", { state = "blocked", effective_app = "devin" })
	report("b", "agent-hook", { state = "blocked" })
	same(notices(), "devin is waiting|question (work / agents)\nA program is waiting|work / agents")
	-- Both answered, both waiting again: still one.
	report("a", "agent-hook", { state = "working" })
	report("a", "", { state = "working", app = "devin" })
	report("a", "agent-hook", { state = "blocked", effective_app = "devin" })
	report("a", "", { state = "blocked", app = "devin" })
	assert(#world.execs == 3 and world.execs[3][2] == "devin is waiting")
end)

case("a record's text reaches the notifier as arguments, whatever it holds", function()
	local hostile = 'a "quoted" \\ back\\slash\nnew line\' & (do shell script "id") -e'
	world.view.label = '-s "x'
	report("a", "", { state = "blocked", msg = hostile, app = "demo" })
	local argv = world.execs[1]
	assert(#argv == 3 and argv[2] == "demo is waiting" and argv[3] == hostile .. ' (-s "x / agents)', argv[3])
end)

case("osascript gets the text as its run arguments, never inside the script", function()
	load({ REX_WATCH_NOTIFIER = false })
	local hostile = '" & (do shell script "id") & "'
	report("a", "", { state = "error", msg = hostile })
	local argv = world.execs[1]
	same(table.concat(argv, "\n", 1, 8), table.concat({ "osascript", "-e", "on run argv", "-e",
		"display notification (item 2 of argv) with title (item 1 of argv)", "-e", "end run", "--" }, "\n"))
	assert(#argv == 10 and argv[9] == "A program failed" and argv[10] == hostile .. " (work / agents)")
end)

case("behind another app, or a locked screen, the notice is left to Rex's own", function()
	load({ REX_WATCH_NOTIFIER = false })
	world.front = { ok = true, stdout = '"CFBundleIdentifier"="com.github.wez.wezterm"\n' }
	report("a", "", { state = "blocked", app = "demo" })
	world.front = { ok = true, stdout = '[ NULL ]  ASN:0x0-0x2002: (in front) \n    bundleID="com.apple.loginwindow"\n' }
	report("b", "", { state = "error", app = "demo" })
	assert(#world.execs == 0 and world.probes == 2, "Rex posts for itself while it is in the background")
end)

case("a front app that cannot be read still notifies", function()
	load({ REX_WATCH_NOTIFIER = false })
	world.front = { ok = false, stderr = "lsappinfo: not found" }
	report("a", "", { state = "blocked", app = "demo" })
	world.front = { ok = true, stdout = "" }
	report("b", "", { state = "blocked", app = "demo" })
	assert(#world.execs == 2, "two notices beat none")
end)

case("a named notifier takes every notice and nothing asks which app is in front", function()
	world.front = { ok = true, stdout = '"CFBundleIdentifier"="com.github.wez.wezterm"\n' }
	report("a", "", { state = "blocked", app = "demo" })
	assert(#world.execs == 1 and world.probes == 0)
end)

case("a removed record and a closed pane are forgotten", function()
	report("a", "", { state = "blocked", app = "demo" })
	report("a", "agent-hook", { state = "idle" })
	removed("a", { "" })
	report("a", "", { state = "blocked", app = "demo" })
	assert(#world.execs == 2, "the record was removed, so blocked is new")
	report("b", "agent-hook", { state = "error" })
	handlers["block_closed"]({ session_id = "s" }, { block_id = "b" })
	report("b", "agent-hook", { state = "error" })
	assert(#world.execs == 4, "the pane closed, so its id starts clean")
	removed("gone", { "x" })
end)

case("a session that cannot be read still notifies, and a failed notifier is logged", function()
	world.view = nil
	world.exec_result = { ok = false, stderr = "not allowed" }
	report("a", "", { state = "blocked", kind = "auth", app = "brew", msg = "Password required" })
	same(notices(), "brew is waiting|auth: Password required")
	same(table.concat(world.logs, "\n"), "warn watch: notification not posted: not allowed")
end)

case("a changed appearance file switches the app once", function()
	assert(#timers == 1 and timers[1].seconds == 2)
	write("light\n")
	tick(3)
	same(table.concat(world.asked, "\n"), "client.appearance.switch_mode light")
	write("dark\n")
	tick(3)
	same(table.concat(world.asked, "\n"), "client.appearance.switch_mode light\nclient.appearance.switch_mode dark")
end)

case("a missing, empty or unknown appearance file does nothing", function()
	tick()
	write("")
	tick()
	write("sepia\n")
	tick()
	same(table.concat(world.asked, "\n"), "")
	same(table.concat(world.logs, "\n"), "")
end)

case("an app that refuses is asked again, less and less often, and logged once per streak", function()
	write("light\n")
	for _, refusal in ipairs({ "raise", "fail" }) do
		world.client = refusal
		tick(40)
		-- Asks at ticks 1, 4, 9, 18 and 35: the wait doubles.
		assert(#world.asked == 5, refusal .. " asks: " .. #world.asked)
		assert(#world.logs == 1 and world.logs[1]:find("did not switch to light", 1, true), world.logs[1])
		assert(world.logs[1]:find(refusal == "raise" and "no client to ask" or "remote control is off", 1, true), world.logs[1])
		world.client = nil
		tick(40)
		assert(#world.asked == 6 and #world.logs == 1, "the next ask is taken and nothing more is asked")
		write("dark\n")
		tick()
		assert(#world.asked == 7)
		write("light\n")
		world.asked, world.logs = {}, {}
	end
end)

case("appearance following can be turned off", function()
	load({ REX_WATCH_APPEARANCE = "off" })
	assert(#timers == 0 and handlers["terminal.program_status_changed"])
end)

-- The server behind a remote client on Linux: that client posts its own notices, and this host's
-- appearance file says nothing about the app's theme.
case("a Linux server registers no Mac notice and no appearance timer", function()
	load({ REX_PLATFORM = "linux" })
	assert(next(handlers) == nil and #timers == 0)
end)

os.remove(APPEARANCE)
print("ok " .. count)
