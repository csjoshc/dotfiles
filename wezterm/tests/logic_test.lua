-- Loads the production wezterm.lua with mocked window/pane objects and checks the agent-status
-- logic (seen/unseen, clear calls, tab colors, badge). Run via tests/run.sh, or directly:
--   wezterm --config-file tests/logic_test.lua show-keys 2>&1 | grep -E "LOGIC TEST|FAIL"
-- WEZ_PROD=/path/to/other.lua points it at a different config (used to check the tests can fail).
local wezterm = require("wezterm")
local this_file = wezterm.config_file
if this_file:sub(1, 1) ~= "/" then
	this_file = (os.getenv("PWD") or ".") .. "/" .. this_file -- run with a relative --config-file
end
local PROD = os.getenv("WEZ_PROD") or (this_file:gsub("/tests/[^/]*$", "/wezterm.lua"))
assert(PROD ~= this_file, "cannot locate the production wezterm.lua; set WEZ_PROD")
wezterm.config_dir = PROD:gsub("/[^/]*$", "")

local handlers, clears, splits = {}, {}, {}
local platform, status_files, status_test_dir
local status_ids, real_getenv = {}, os.getenv
local real_on = wezterm.on
wezterm.on = function(name, fn)
	local prev = handlers[name]
	handlers[name] = function(...)
		if prev then prev(...) end
		return fn(...)
	end
end

-- Seams so key actions can be tested: remember the Lua function behind every action_callback
-- (looked up through the action object stored in config.keys) and every InputSelector's arguments.
local callback_of, selectors = {}, {}
local selection_action, selection_action_mode
local send_string_of = {}
local real_action_callback = wezterm.action_callback
wezterm.action_callback = function(fn)
	local action = real_action_callback(fn)
	callback_of[action] = fn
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
		if name == "SendString" then
			return function(value)
				local action = member(value)
				send_string_of[action] = value
				return action
			end
		end
		if name == "CompleteSelectionOrOpenLinkAtMouseCursor" or name == "CompleteSelection" then
			return function(mode)
				selection_action, selection_action_mode = name, mode
				return member(mode)
			end
		end
		if name == "SplitPane" then
			return function(args)
				local action = member(args)
				splits[action] = args
				return action
			end
		end
		return member
	end,
})
wezterm.background_child_process = function(args) clears[#clears + 1] = args end
local globals = {}
wezterm.GLOBAL = globals

local function write_status_file(id, value)
	status_ids[id] = true
	local f = assert(io.open(status_files.dir() .. "/" .. id, "w"))
	f:write(value .. "\n")
	f:close()
end

-- Fake mux: panes keyed by gui id; tabs hold panes.
local panes, tabs = {}, {}
local activated = {}
local function mk_pane(id, vars, opts)
	opts = opts or {}
	vars = vars or {}
	if platform and platform.is_windows then
		local values = {}
		for key, value in pairs(vars) do
			if key ~= "agent_status" then values[key] = value end
		end
		local initial_status = vars.agent_status
		vars = setmetatable({}, {
			__index = function(_, key)
				if key == "agent_status" then return status_files.read(id) end
				return values[key]
			end,
			__newindex = function(_, key, value)
				if key == "agent_status" then
					if value == nil then status_files.clear(id) else write_status_file(id, value) end
				else
					values[key] = value
				end
			end,
		})
		if initial_status then write_status_file(id, initial_status) end
	end
	local p = { id = id, vars = vars or {}, title = opts.title or "zsh", dead = opts.dead }
	function p:pane_id() return self.id end
	function p:get_title() return self.title end
	function p:activate() activated[#activated + 1] = "pane" .. self.id end
	function p:get_user_vars()
		if self.dead then error("pane id " .. self.id .. " not found in mux") end
		return self.vars
	end
	panes[id] = p
	return p
end
local function mk_tab(id, window_id, plist)
	local t = { id = id, window_id = window_id, plist = plist, title = "" }
	function t:panes() return self.plist end
	function t:get_title() return self.title end
	function t:activate() activated[#activated + 1] = "tab" .. self.id end
	function t:tab_id() return self.id end
	tabs[id] = t
	return t
end
-- The idle-window status hook also observes the sole window in each status fixture.
local mux_windows = {}
wezterm.mux = {
	get_tab = function(id) return tabs[id] end,
	all_windows = function() return mux_windows end,
}

local function mk_window(id, focused, tablist)
	local w = { id = id, focused = focused, tablist = tablist, status = nil, toasts = {} }
	mux_windows = { w }
	-- The real method is positional: toast_notification(title, message, url, timeout_ms). It raises a
	-- type error for anything else, so the mock does too (a table argument once slipped through).
	function w:toast_notification(title, message, url, timeout)
		assert(type(title) == "string", "toast_notification: title must be a string, got " .. type(title))
		assert(type(message) == "string", "toast_notification: message must be a string, got " .. type(message))
		assert(url == nil or type(url) == "string", "toast_notification: url must be a string or nil")
		assert(timeout == nil or type(timeout) == "number", "toast_notification: timeout must be a number or nil")
		self.toasts[#self.toasts + 1] = { title = title, message = message, timeout_milliseconds = timeout }
	end
	function w:active_workspace() return self.ws end
	function w:window_id() return self.id end
	function w:is_focused() return self.focused end
	function w:mux_window() return { tabs = function() return self.tablist end } end
	function w:set_right_status(s) self.status = s end
	w.maximized = 0
	function w:maximize() self.maximized = self.maximized + 1 end
	w.override_sets = 0
	function w:get_config_overrides() return self.overrides end
	function w:set_config_overrides(o)
		self.override_sets = self.override_sets + 1
		self.overrides = o
	end
	return w
end

-- Load production config; it registers handlers into `handlers`.
package.path = PROD:gsub("/[^/]*$", "") .. "/lib/?.lua;" .. package.path -- the lib/ beside the file under test
platform = require("platform")
if platform.is_windows then
	local tmp = os.getenv("TEMP") or os.getenv("TMP") or "."
	status_test_dir = tmp .. "\\wez-logic-" .. os.time() .. "-" .. math.random(100000, 999999)
	local created, create_error = platform.mkdir_p(status_test_dir)
	assert(created, create_error)
	os.getenv = function(name)
		if name == "WEZTERM_AGENT_STATUS_DIR" then return status_test_dir end
		return real_getenv(name)
	end
	status_files = require("status_files")
	local real_clear = status_files.clear
	status_files.clear = function(id)
		clears[#clears + 1] = { "status-file", "clear", tostring(id) }
		return real_clear(id)
	end
end
local chunk = assert(loadfile(PROD))
local config = chunk()
wezterm.on = real_on
wezterm.action = real_action
wezterm.action_callback = real_action_callback
local update_status = assert(handlers["update-status"], "no update-status handler")
local format_tab = assert(handlers["format-tab-title"], "no format-tab-title handler")
local focus_changed = handlers["window-focus-changed"]

local failures, passed = {}, 0
local function check(name, cond, detail)
	if cond then passed = passed + 1 else failures[#failures + 1] = name .. (detail and (" :: " .. tostring(detail)) or "") end
end
-- Contract: https://wezterm.org/config/lua/TabInformation.html (panes belong to this tab).
local function tab_info(tab, active_pane, is_active)
	local info_panes = {}
	for _, pane in ipairs(tab.plist) do
		info_panes[#info_panes + 1] = { pane_id = pane.id, title = pane.title, user_vars = pane.vars }
	end
	return { tab_id = tab.id, window_id = tab.window_id, is_active = is_active, tab_index = 0, tab_title = "",
		panes = info_panes, active_pane = { pane_id = active_pane.id, title = "zsh", user_vars = active_pane.vars } }
end
local function title_of(r) -- flatten a format-tab-title result to text + background
	if type(r) == "string" then return r, nil end
	local text, bg = "", nil
	for _, item in ipairs(r) do
		if item.Text then text = text .. item.Text end
		if item.Background and item.Background.Color ~= "#181825" then bg = item.Background.Color end
	end
	return text, bg
end
local function reset()
	clears = {}; activated = {}
	for k in pairs(globals) do globals[k] = nil end
	if status_files then
		for id in pairs(status_ids) do os.remove(status_files.dir() .. "/" .. id) end
		status_ids = {}
	end
end
-- Badge text carries waiting/done counts and broadcast state; clock/workspace are ambient.
local function no_badge(s)
	s = s or ""
	return s:find("waiting", 1, true) == nil and s:find("done", 1, true) == nil and s:find("BROADCAST", 1, true) == nil
end

-- ---- S1: focused pane gets a status -> marked seen once, one clear with the SERVER id
reset()
local A = mk_pane(1, { agent_status = "done:100", agent_pane = "45" })
local B = mk_pane(2, {})
local t1 = mk_tab(10, 0, { A, B })
local w = mk_window(0, true, { t1 })
update_status(w, A)
check("S1 clear called once", #clears == 1, #clears)
local clear_id = platform.is_windows and "1" or "45"
check("S1 clear uses the platform's pane id", clears[1] and clears[1][2] == "clear" and clears[1][3] == clear_id, clears[1] and clears[1][3])
update_status(w, A)
check("S1 no repeat clear on next tick", #clears == 1, #clears)
check("S1 no badge when seen", no_badge(w.status), w.status)
local _, bg = title_of(format_tab(tab_info(t1, A, true), {}, {}, {}, false, 40))
check("S1 seen tab uses its active blue fill", bg == "#89b4fa", bg)

-- ---- S2: window NOT focused -> nothing marked seen, no clear, badge + colored tab appear
reset()
A = mk_pane(1, { agent_status = "done:100", agent_pane = "45" })
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, false, { t1 })
update_status(w, A)
check("S2 no clear while unfocused", #clears == 0, #clears)
check("S2 badge shows 1 done", w.status:find("1 done") ~= nil, w.status)
local txt; txt, bg = title_of(format_tab(tab_info(t1, A, true), {}, {}, {}, false, 40))
check("S2 tab colored green", bg == "#a6e3a1", bg)
check("S2 tab shows the monochrome done icon", txt:find("\u{f00c}", 1, true) ~= nil, txt)
check("S2 tab no longer spells DONE", txt:find("DONE") == nil, txt)

-- ---- S3: A focused, B (same tab) waiting -> orange + badge; focus B -> clears, then plain
reset()
A = mk_pane(1, {})
B = mk_pane(2, { agent_status = "waiting:200", agent_pane = "46" })
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, true, { t1 })
update_status(w, A)
check("S3 badge shows 1 waiting", w.status:find("1 waiting") ~= nil, w.status)
check("S3 no clear for unfocused pane", #clears == 0, #clears)
txt, bg = title_of(format_tab(tab_info(t1, A, true), {}, {}, {}, false, 40))
check("S3 tab orange while B waiting", bg == "#f5a142", bg)
check("S3 tab shows the monochrome bell icon", txt:find("\u{f0f3}", 1, true) ~= nil and txt:find("WAIT") == nil, txt)
update_status(w, B) -- user focuses B
check("S3 clear fires when B focused", #clears == 1 and clears[1][3] == (platform.is_windows and "2" or "46"), #clears)
check("S3 badge gone after focus", no_badge(w.status), w.status)
txt, bg = title_of(format_tab(tab_info(t1, B, true), {}, {}, {}, false, 40))
check("S3 tab returns to active blue after focus", bg == "#89b4fa", bg)

-- ---- S4: four panes, two waiting, one done -> WAIT 2 wins, badges show both
reset()
local P = { mk_pane(1, {}), mk_pane(2, { agent_status = "waiting:1", agent_pane = "2" }),
	mk_pane(3, { agent_status = "waiting:2", agent_pane = "3" }), mk_pane(4, { agent_status = "done:3", agent_pane = "4" }) }
t1 = mk_tab(10, 0, P)
w = mk_window(0, true, { t1 })
update_status(w, P[1])
check("S4 badge 2 waiting", w.status:find("2 waiting") ~= nil, w.status)
check("S4 badge 1 done", w.status:find("1 done") ~= nil, w.status)
txt, bg = title_of(format_tab(tab_info(t1, P[1], true), {}, {}, {}, false, 60))
check("S4 tab shows the monochrome waiting icon with a count", txt:find("\u{f0f3}2", 1, true) ~= nil, txt)
check("S4 tab no longer spells WAIT", txt:find("WAIT") == nil, txt)
check("S4 tab orange", bg == "#f5a142", bg)

-- ---- S4b: a failed agent is red, outranks done, and is outranked by waiting
reset()
P = { mk_pane(1, {}), mk_pane(2, { agent_status = "error:1", agent_pane = "2" }),
	mk_pane(3, { agent_status = "done:2", agent_pane = "3" }) }
t1 = mk_tab(10, 0, P)
w = mk_window(0, true, { t1 })
update_status(w, P[1])
check("S4b badge 1 failed", w.status:find("1 failed") ~= nil, w.status)
check("S4b badge 1 done", w.status:find("1 done") ~= nil, w.status)
txt, bg = title_of(format_tab(tab_info(t1, P[1], true), {}, {}, {}, false, 60))
check("S4b tab red while an agent failed", bg == "#f38ba8", bg)
check("S4b tab shows the warning icon", txt:find("\u{f071}", 1, true) ~= nil, txt)
P[2].vars.agent_status = "waiting:3"
update_status(w, P[1])
txt, bg = title_of(format_tab(tab_info(t1, P[1], true), {}, {}, {}, false, 60))
check("S4b waiting outranks the remaining done", bg == "#f5a142", bg)

-- ---- S5: two windows: other window's active pane is NOT seen; background tab flags too
reset()
local A2 = mk_pane(1, { agent_status = "waiting:9", agent_pane = "7" })
local C = mk_pane(5, {})
local tA = mk_tab(10, 0, { A2 })
local tC = mk_tab(11, 1, { C })
local wA = mk_window(0, false, { tA })
local wC = mk_window(1, true, { tC })
update_status(wA, A2)
update_status(wC, C)
check("S5 unfocused window pane not cleared", #clears == 0, #clears)
txt, bg = title_of(format_tab(tab_info(tA, A2, true), {}, {}, {}, false, 40))
check("S5 other window tab still orange", bg == "#f5a142", bg)
check("S5 other window badge shows waiting", wA.status:find("1 waiting") ~= nil, wA.status)

-- ---- S6: robustness: dead pane and missing agent_pane never error
reset()
local D = mk_pane(1, {}, { dead = true })
t1 = mk_tab(10, 0, { D })
w = mk_window(0, true, { t1 })
check("S6 dead pane update-status does not throw", pcall(update_status, w, D))
check("S6 dead pane tab title does not throw", pcall(format_tab, tab_info(t1, D, true), {}, {}, {}, false, 40))
local N = mk_pane(2, { agent_status = "done:5" }) -- no agent_pane published
t1 = mk_tab(11, 0, { N })
w = mk_window(0, true, { t1 })
check("S6 missing agent_pane does not throw", pcall(update_status, w, N))
check("S6 missing server pane id still clears the platform pane", #clears == (platform.is_windows and 1 or 0), #clears)

-- ---- S7: repeated agent events re-flag: new timestamp on a seen pane flags again
reset()
A = mk_pane(1, { agent_status = "done:100", agent_pane = "45" })
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, true, { t1 })
update_status(w, A)           -- seen
update_status(w, B)           -- look elsewhere
A.vars.agent_status = "waiting:101" -- agent needs you again in A
update_status(w, B)
check("S7 re-flag after new event", w.status:find("1 waiting") ~= nil, w.status)
update_status(w, A)
check("S7 re-focus clears again", #clears == 2 and no_badge(w.status), #clears .. " / " .. tostring(w.status))


-- ---- S8: a status landing on the focused pane between ticks must not flicker the tab or badge
reset()
A = mk_pane(1, {})
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, true, { t1 })
update_status(w, A)                       -- A is now the focused pane
A.vars.agent_status = "done:300"          -- event arrives before the next tick
A.vars.agent_pane = "45"
txt, bg = title_of(format_tab(tab_info(t1, A, true), {}, {}, {}, false, 40))
check("S8 focused pane keeps the active blue fill", bg == "#89b4fa", bg)


-- ---- S9..S13: system notifications. Only for a status that first appears while the window is
-- unfocused, only if fresh, once per status, with a title that says which kind it is.
local function fresh(kind, age) return kind .. ":" .. (os.time() - (age or 0)) end

reset()
A = mk_pane(1, {})
B = mk_pane(2, { agent_status = fresh("waiting"), agent_pane = "9" }, { title = "api-server" })
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, true, { t1 })
update_status(w, A)                 -- window focused when the status shows up
w.focused = false
update_status(w, A)
check("S9 no toast for a status that appeared while the window was focused", #w.toasts == 0, #w.toasts)

reset()
A = mk_pane(1, {})
B = mk_pane(2, {}, { title = "api-server" })
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, false, { t1 })
update_status(w, A)
B.vars.agent_status = fresh("waiting"); B.vars.agent_pane = "9"
update_status(w, A)
check("S10 toast when an agent starts waiting while unfocused", #w.toasts == 1, #w.toasts)
check("S10 toast says waiting", w.toasts[1] and w.toasts[1].title:lower():find("waiting") ~= nil, w.toasts[1] and w.toasts[1].title)
check("S10 toast stays in Notification Center long enough to be found (macOS delivers it quietly)", w.toasts[1] and (w.toasts[1].timeout_milliseconds or 0) >= 300000, w.toasts[1] and w.toasts[1].timeout_milliseconds)
check("S10 toast names the pane", w.toasts[1] and w.toasts[1].message:find("api%-server") ~= nil, w.toasts[1] and w.toasts[1].message)
update_status(w, A); update_status(w, A)
check("S10 same status never toasts twice", #w.toasts == 1, #w.toasts)
B.vars.agent_status = fresh("done")
update_status(w, A)
check("S10 a new status toasts again", #w.toasts == 2, #w.toasts)
check("S10 second toast says finished", w.toasts[2] and w.toasts[2].title:lower():find("finished") ~= nil, w.toasts[2] and w.toasts[2].title)

reset()
A = mk_pane(1, {})
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, false, { t1 })
update_status(w, A)
B.vars.agent_status = fresh("waiting", 120)  -- two minutes old: left over from before
update_status(w, A)
check("S11 stale status does not toast", #w.toasts == 0, #w.toasts)
B.vars.agent_status = fresh("waiting", 120)
update_status(w, A)
check("S11 and is not toasted later either", #w.toasts == 0, #w.toasts)

reset()
A = mk_pane(1, {})
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, true, { t1 })
update_status(w, A)
B.vars.agent_status = fresh("waiting")
update_status(w, A)
check("S12 no toast while the window is focused (the tab and badge already show it)", #w.toasts == 0, #w.toasts)

reset()
local W1 = mk_window(0, false, { mk_tab(10, 0, { mk_pane(1, {}) }) })
local W2tab = mk_tab(11, 1, { mk_pane(5, {}) })
local W2 = mk_window(1, false, { W2tab })
update_status(W1, panes[1]); update_status(W2, panes[5])
panes[5].vars.agent_status = fresh("waiting")
update_status(W1, panes[1]); update_status(W2, panes[5])
check("S13 only the window that owns the pane toasts", #W1.toasts == 0 and #W2.toasts == 1, #W1.toasts .. "/" .. #W2.toasts)

-- S15: an error inside the notification pass is logged, not swallowed.
reset()
local logged = {}
local real_log_error = wezterm.log_error
wezterm.log_error = function(msg) logged[#logged + 1] = msg end
local BROKEN = mk_pane(1, {})
local BT = mk_tab(10, 0, { BROKEN })
w = mk_window(0, false, { BT })
function w:toast_notification() error("boom") end
update_status(w, BROKEN)
BROKEN.vars.agent_status = fresh("waiting")
update_status(w, BROKEN)
wezterm.log_error = real_log_error
check("S15 a failing notification is logged", #logged >= 1 and logged[1]:find("boom") ~= nil, logged[1])

reset()
local DEAD = mk_pane(1, {}, { dead = true })
w = mk_window(0, false, { mk_tab(10, 0, { DEAD }) })
check("S14 a dead pane never breaks the notification pass", pcall(update_status, w, DEAD))


-- ---- J1..J6: jump to the next agent that needs you (Cmd+Down), across tabs
local function key_action(key, mods)
	for _, k in ipairs(config.keys) do
		if k.key == key and k.mods == mods then return callback_of[k.action] end
	end
end
do
	local detach = key_action("n", platform.mods["CMD|SHIFT"])
	local moved, calls = nil, 0
	local pane = {}
	function pane:move_to_new_window(workspace)
		assert(workspace == nil, "detach must preserve the active workspace")
		moved, calls = self, calls + 1
	end
	local ok = detach and pcall(detach, {}, pane)
	check("Cmd+Shift+N moves only the supplied pane into a new window", ok and moved == pane and calls == 1)
end
local jump = key_action("DownArrow", platform.mods["CMD"])
check("J0 Cmd+Down is bound to a callback", jump ~= nil)
check("J0b Cmd+Shift+A is retired and Cmd+Up stays unbound without an agent order",
	key_action("a", platform.mods["CMD|SHIFT"]) == nil and key_action("UpArrow", platform.mods["CMD"]) == nil)

if jump then
	reset()
	A = mk_pane(1, {})
	local P2 = mk_pane(2, { agent_status = "done:" .. (os.time() - 50) })
	local P3 = mk_pane(3, { agent_status = "waiting:" .. (os.time() - 10) })
	local P4 = mk_pane(4, { agent_status = "waiting:" .. (os.time() - 40) })
	local tab_a, tab_b = mk_tab(10, 0, { A, P2 }), mk_tab(11, 0, { P3, P4 })
	w = mk_window(0, true, { tab_a, tab_b })
	jump(w, A)
	check("J1 goes to the oldest waiting pane, switching tabs first", activated[1] == "tab11" and activated[2] == "pane4", table.concat(activated, ","))

	reset()
	A = mk_pane(1, {})
	P2 = mk_pane(2, { agent_status = "done:" .. (os.time() - 50) })
	tab_a = mk_tab(10, 0, { A, P2 })
	w = mk_window(0, true, { tab_a })
	jump(w, A)
	check("J2 falls back to a finished pane when nothing is waiting", activated[2] == "pane2", table.concat(activated, ","))

	reset()
	A = mk_pane(1, {})
	P2 = mk_pane(2, { agent_status = "done:" .. (os.time() - 50) })
	P3 = mk_pane(3, { agent_status = "error:" .. (os.time() - 10) })
	tab_a = mk_tab(10, 0, { A, P2, P3 })
	w = mk_window(0, true, { tab_a })
	jump(w, A)
	check("J2b a failed pane comes before a finished one", activated[2] == "pane3", table.concat(activated, ","))

	reset()
	A = mk_pane(1, { agent_status = "waiting:" .. os.time() })
	P2 = mk_pane(2, { agent_status = "waiting:" .. os.time() })
	globals["seen_2"] = P2.vars.agent_status
	tab_a = mk_tab(10, 0, { A, P2 })
	w = mk_window(0, true, { tab_a })
	jump(w, A)
	check("J3 skips the focused pane and panes already seen", #activated == 0, table.concat(activated, ","))

	reset()
	A = mk_pane(1, {})
	tab_a = mk_tab(10, 0, { A })
	w = mk_window(0, true, { tab_a })
	check("J4 nothing to jump to is a quiet no-op", pcall(jump, w, A) and #activated == 0, #activated)

	reset()
	A = mk_pane(1, {})
	local DEADP = mk_pane(2, {}, { dead = true })
	P3 = mk_pane(3, { agent_status = "waiting:" .. os.time() })
	tab_a = mk_tab(10, 0, { A, DEADP, P3 })
	w = mk_window(0, true, { tab_a })
	pcall(jump, w, A)
	check("J5 a dead pane in the tab does not stop the jump", activated[2] == "pane3", table.concat(activated, ","))

	reset()
	A = mk_pane(1, {})
	P2 = mk_pane(2, { agent_status = "waiting:" .. (os.time() - 5) })
	tab_a = mk_tab(10, 0, { A, P2 })
	w = mk_window(0, true, { tab_a })
	jump(w, A)
	activated = {}
	jump(w, P2)
	check("J6 once visited, the same pane is not offered again", #activated == 0, table.concat(activated, ","))
end

-- ---- H1..H6: the shortcut helper is generated from the same table as the key bindings
local function plain(label) return (label:gsub("\27%[[%d;:]*m", ""):gsub("\27%(B", "")) end
local help
for _, sel in ipairs(selectors) do
	if sel.title == "Shortcuts" then help = sel end
end
check("H0 a Shortcuts selector exists", help ~= nil)
check("H0b the platform shortcut opens it", (function() for _, k in ipairs(config.keys) do if k.key == (platform.phys["/"] or "/") and k.mods == platform.mods.CMD then return true end end end)() == true)
check("H0c Option+Enter never sends prompt submission bytes", (function()
	for _, k in ipairs(config.keys) do
		if k.key == "Enter" and (k.mods == "ALT" or k.mods == "OPT")
			and wezterm.to_string(k.action):find("SendString", 1, true) then return false end
	end
	return true
end)())
check("H0d Shift+Enter preserves its modifier for OMP", (function()
	for _, k in ipairs(config.keys) do
		if k.key == "Enter" and k.mods == "SHIFT" then return send_string_of[k.action] == "\27[13;2u" end
	end
	return false
end)())
if help then
	local lines = {}
	for _, c in ipairs(help.choices) do lines[#lines + 1] = plain(c.label) end
	local function has(...)
		local needles = { ... }
		for _, line in ipairs(lines) do
			local ok = true
			for _, n in ipairs(needles) do
				if not line:find(n, 1, true) then ok = false end
			end
			if ok then return true end
		end
		return false
	end
	check("H1 both split actions are listed", has("Split side by side") and has("Split stacked"), #lines)
	check("H2 the agent jump action is listed", has("waiting"), #lines)
	check("Window creation and pane detachment are listed", has("New window") and has("Move pane to new window"))
	check("H3 the helper lists itself", has("shortcut"), #lines)
	check("H4 pane navigation and OMP newline actions are listed", has("Focus pane to the left") and has("Insert newline in OMP"), #lines)
	check("H5 WezTerm defaults include new-tab and copy-mode actions", has("New tab, in the same directory") and has("Copy mode"), #lines)
	if platform.is_mac then
		-- macOS modifier order: control, option, shift, command.
		check("H6m Mac rows use glyphs in macOS order", has("⇧⌘D", "Split stacked") and has("⌘↓", "waiting")
			and has("⌥⌘←") and has("⇧⌘⏎") and has("⌘T") and has("⌃⇧X"), #lines)
	end
	-- every binding in config.keys must be explained: same count of non-default rows. Windows
	-- rebinds WezTerm defaults to Alt+key; those share the defaults' help rows.
	local rebound_default = "^[tnfcv=%-0-9]$"
	local bound = 0
	for _, key in ipairs(config.keys) do
		local default = platform.is_windows and key.mods == "ALT" and key.key:find(rebound_default)
		if not default and wezterm.to_string(key.action) ~= wezterm.to_string(wezterm.action.DisableDefaultAssignment) then
			bound = bound + 1
		end
	end
	local described = 0
	for _, c in ipairs(help.choices) do
		if c.id and c.id:sub(1, 5) == "bound" then described = described + 1 end
	end
	check("H6 every key binding has a help row", described == bound, described .. " rows for " .. bound .. " keys")
end
local seen_binding, dupes = {}, {}
for _, k in ipairs(config.keys) do
	local id = k.mods .. "+" .. k.key
	if seen_binding[id] then dupes[#dupes + 1] = id end
	seen_binding[id] = true
end
check("H7 no key is bound twice", #dupes == 0, table.concat(dupes, ","))
check("Cmd+Ctrl+N is no longer bound", not seen_binding["CMD|CTRL+n"])

-- ---- T1..T6: tab labels. "<agent> . repo@branch", star prefix stripped, git cached per cwd.
local git_calls, git_out = 0, {}
local real_run = wezterm.run_child_process
local real_wsl_run = require("wsl").run
-- These assertions isolate formatter/cache logic. Native WSL acceptance exercises
-- the process boundary separately using real Git and disposable repositories.
require("wsl").run = function(args) return wezterm.run_child_process(args) end
wezterm.run_child_process = function(args)
	git_calls = git_calls + 1
	local cwd = args[3]
	if args[4] == "rev-parse" and args[5] == "--short" then return true, "abc1234\n", "" end
	local out = git_out[cwd]
	if out then return true, out, "" end
	return false, "", "not a git repository"
end
local function label_for(pane_fields, tab_title)
	local t = mk_tab(10, 0, { A })
	local info = tab_info(t, A, true)
	for k, v in pairs(pane_fields) do info.active_pane[k] = v end
	info.tab_title = tab_title or ""
	-- update-status warms the cache; format-tab-title itself must never run a child process.
	local cwd = info.active_pane.current_working_dir
	if cwd then require("agent_status").refresh_repo_label(cwd) end
	local run = wezterm.run_child_process
	wezterm.run_child_process = function() error("format-tab-title ran a child process") end
	local ok, res = pcall(function() return (title_of(format_tab(info, {}, {}, {}, false, 60))) end)
	wezterm.run_child_process = run
	assert(ok, res)
	return res
end

reset(); git_calls = 0
A = mk_pane(1, {})
git_out["/work/myrepo"] = "/work/myrepo\nmain\n"
local lbl = label_for({ title = "\u{2733} Fix the tab titles", current_working_dir = "/work/myrepo" })
check("T1 Claude shows the star, repo@branch, then the task summary",
	lbl:find("\u{273b} \u{b7} myrepo@main \u{b7} Fix the tab titles", 1, true) ~= nil, lbl)
lbl = label_for({ title = "\u{2733} Claude Code", current_working_dir = "/work/myrepo" })
check("T1 the default Claude title adds no summary", lbl:find("myrepo@main ", 1, true) ~= nil and not lbl:find("Claude Code", 1, true), lbl)
lbl = label_for({ title = "\u{25d1} Cmd+E fix", current_working_dir = "/work/myrepo" })
check("T1 a geometric state glyph still reads as Claude", lbl:find("\u{273b} \u{b7} myrepo@main \u{b7} Cmd+E fix", 1, true) ~= nil, lbl)
lbl = label_for({ title = "OC | Refactor panes", current_working_dir = "/work/myrepo" })
check("T1b opencode title gives agent and summary", lbl:find("opencode \u{b7} myrepo@main \u{b7} Refactor panes", 1, true) ~= nil, lbl)
lbl = label_for({ title = "OpenCode", current_working_dir = "/work/myrepo" })
check("T1b default opencode title adds no summary", lbl:find("opencode \u{b7} myrepo@main ", 1, true) ~= nil and not lbl:find("OpenCode", 1, true), lbl)
lbl = label_for({ title = "pi - Add tests", current_working_dir = "/work/myrepo" })
check("T1b Pi is not a managed WezTerm agent identity", lbl:find("pi - Add tests \u{b7} myrepo@main", 1, true) ~= nil, lbl)
lbl = label_for({ title = "Summarize this repo", foreground_process_name = "/Users/test/.local/bin/omp", current_working_dir = "/work/myrepo" })
check("T1c OMP process identity gives OMP label and cwd", lbl:find("omp \u{b7} myrepo@main \u{b7} Summarize this repo", 1, true) ~= nil, lbl)
lbl = label_for({ title = "OMP | Summarize this repo", current_working_dir = "/work/myrepo" })
check("T1c OMP title gives OMP label and task summary", lbl:find("omp \u{b7} myrepo@main \u{b7} Summarize this repo", 1, true) ~= nil, lbl)
lbl = label_for({ title = "node", foreground_process_name = "/opt/homebrew/bin/opencode", current_working_dir = "/work/myrepo" })
check("T2 agent known from the process name", lbl:find("opencode \u{b7} myrepo@main", 1, true) ~= nil, lbl)
local calls_before = git_calls
for _ = 1, 5 do label_for({ title = "zsh", current_working_dir = "/work/myrepo" }) end
check("T3 git is not re-run on every redraw", git_calls == calls_before, git_calls - calls_before)
lbl = label_for({ title = "zsh", current_working_dir = "/work/myrepo" })
check("T3 a bare shell in a repo shows just repo@branch", lbl:find(" myrepo@main ", 1, true) ~= nil and not lbl:find("zsh", 1, true), lbl)
lbl = label_for({ title = "vim notes.md", current_working_dir = "/work/myrepo" })
check("T3 other programs keep their title", lbl:find("vim notes.md \u{b7} myrepo@main", 1, true) ~= nil, lbl)
-- On Windows ConPTY titles a WSL pane after its host process, not the program the shell runs.
for _, host in ipairs({ "wslhost.exe", "WSL.EXE", "C:\\Windows\\System32\\wslhost.exe" }) do
	lbl = label_for({ title = host, current_working_dir = "/work/myrepo" })
	check("T3b a console host is not a tab name", lbl:find(" 1: myrepo@main ", 1, true) ~= nil and not lbl:lower():find(".exe", 1, true), lbl)
end
lbl = label_for({ title = "wslhost.exe", current_working_dir = "/tmp/elsewhere" })
check("T3b a console host outside a repo is named by its directory", lbl:find(" 1: elsewhere ", 1, true) ~= nil, lbl)
lbl = label_for({ title = "zsh", current_working_dir = "/tmp/elsewhere" })
check("T4 a bare shell outside a repo is named by its directory", lbl:find(" 1: elsewhere ", 1, true) ~= nil and not lbl:find("zsh", 1, true), lbl)
lbl = label_for({ title = "", current_working_dir = "/tmp/elsewhere/" })
check("T4 an untitled shell outside a repo is named by its directory", lbl:find(" 1: elsewhere ", 1, true) ~= nil, lbl)
lbl = label_for({ title = "\u{2733} Claude Code", current_working_dir = "/Users/me/Projects/example-project" })
check("T4b an agent outside a repo is named by its directory, not just its glyph",
	lbl:find("\u{273b} \u{b7} example-project", 1, true) ~= nil, lbl)
lbl = label_for({ title = "\u{2733} Fix titles", current_working_dir = "/Users/me/Projects/example-project" })
check("T4b the task summary still follows the directory", lbl:find("\u{273b} \u{b7} example-project \u{b7} Fix titles", 1, true) ~= nil, lbl)
-- Titles and process names captured from live wrapper-omp and wrapper-opencode panes.
lbl = label_for({ title = "\u{3c0} > example-project", foreground_process_name = "/Users/me/.local/bin/omp", current_working_dir = "/Users/me/Projects/example-project" })
check("T4b OMP outside a repo is named by its directory", lbl:find("omp \u{b7} example-project", 1, true) ~= nil, lbl)
lbl = label_for({ title = "OpenCode", foreground_process_name = "/opt/homebrew/bin/opencode", current_working_dir = "/Users/me/Projects/example-project" })
check("T4b opencode outside a repo is named by its directory", lbl:find("opencode \u{b7} example-project", 1, true) ~= nil, lbl)
git_out["/work/wt"] = "/work/wt\nHEAD\n"
lbl = label_for({ title = "\u{2733} x", current_working_dir = "/work/wt" })
check("T5 detached HEAD shows the short commit", lbl:find("wt@abc1234", 1, true) ~= nil, lbl)
lbl = label_for({ title = "\u{2733} x", current_working_dir = "/work/myrepo" }, "my name")
check("T6 a name set with Cmd+Shift+L wins", lbl:find(" my name ", 1, true) ~= nil and not lbl:find("myrepo", 1, true), lbl)
-- GLOBAL entry expires: an old cached value triggers a fresh lookup.
globals["git_/work/myrepo"] = (os.time() - 3600) .. "\told@branch"
lbl = label_for({ title = "zsh", current_working_dir = "/work/myrepo" })
check("T7 an expired cache entry is refreshed", lbl:find("myrepo@main", 1, true) ~= nil, lbl)
wezterm.run_child_process = real_run
require("wsl").run = real_wsl_run

-- ---- B1..B9: broadcast input mirrors typing to every pane in the tab
local function table_callback(key, mods)
	for _, k in ipairs(config.key_tables.broadcast or {}) do
		if k.key == key and k.mods == mods then return callback_of[k.action] end
	end
end
local function mk_broadcast_window(tab_list, active)
	local win = mk_window(0, true, tab_list)
	win.active, win.performed, win.kt = active, {}, nil
	function win:active_tab() return self.active end
	function win:active_key_table() return self.kt end
	function win:perform_action(a, pane) self.performed[#self.performed + 1] = { a, pane } end
	return win
end
local function with_sink(pane)
	pane.sent = {}
	function pane:send_text(text) self.sent[#self.sent + 1] = text end
	return pane
end
local toggle_b = key_action("b", platform.mods.CMD)
check("B0 the platform broadcast shortcut is bound to a callback", toggle_b ~= nil)
if toggle_b then
	reset()
	local solo = with_sink(mk_pane(1, {}))
	local solo_tab = mk_tab(10, 0, { solo })
	w = mk_broadcast_window({ solo_tab }, solo_tab)
	toggle_b(w, solo)
	check("B1 a lone pane has nothing to broadcast to", globals["broadcast_tab_0"] == nil and #w.performed == 0, tostring(globals["broadcast_tab_0"]))
	check("B1b and says so", (globals.flash_text or ""):find("no other pane", 1, true) ~= nil, globals.flash_text)

	reset()
	local P1, P2 = with_sink(mk_pane(1, {})), with_sink(mk_pane(2, {}))
	local P3 = with_sink(mk_pane(3, {}))
	local bt, other = mk_tab(10, 0, { P1, P2 }), mk_tab(11, 0, { P3 })
	w = mk_broadcast_window({ bt, other }, bt)
	toggle_b(w, P1)
	check("B2 toggle on remembers the tab and starts the key table", globals["broadcast_tab_0"] == 10 and #w.performed == 1, tostring(globals["broadcast_tab_0"]))
	w.kt = "broadcast"

	local typed = table_callback("phys:A", "NONE")
	typed(w, P1)
	check("B3 a typed letter reaches every pane in the tab", P1.sent[1] == "a" and P2.sent[1] == "a" and #P3.sent == 0, P2.sent[1])
	table_callback("phys:A", "SHIFT")(w, P1)
	table_callback("phys:C", "CTRL")(w, P1)
	table_callback("Enter", "NONE")(w, P1)
	table_callback("phys:1", "SHIFT")(w, P1)
	check("B4 shift, ctrl, enter and shifted digits send the right bytes",
		P2.sent[2] == "A" and P2.sent[3] == "\3" and P2.sent[4] == "\r" and P2.sent[5] == "!", table.concat(P2.sent, "|"))
	table_callback("v", platform.mods.CMD)(w, P1)
	check("B4b paste goes to every pane", #w.performed == 3, #w.performed)

	-- Punctuation must keep a fixed registration order: WezTerm names callbacks by that order, and a
	-- pairs() walk reshuffled it on every reload (space typed as "=", "-" as ",").
	local EXPECT = {
		{ "Minus", "-", "_" }, { "Equal", "=", "+" }, { "LeftBracket", "[", "{" }, { "RightBracket", "]", "}" },
		{ "Backslash", "\\", "|" }, { "Semicolon", ";", ":" }, { "Quote", "'", '"' }, { "Comma", ",", "<" },
		{ "Period", ".", ">" }, { "Slash", "/", "?" }, { "Grave", "`", "~" }, { "Space", " ", " " },
	}
	local order, wanted = {}, {}
	for _, e in ipairs(EXPECT) do wanted[#wanted + 1] = "phys:" .. e[1] end
	for _, k in ipairs(config.key_tables.broadcast) do
		for _, e in ipairs(EXPECT) do
			if k.key == "phys:" .. e[1] and k.mods == "NONE" then order[#order + 1] = k.key end
		end
	end
	check("B4c punctuation keys register in a fixed order", table.concat(order, ",") == table.concat(wanted, ","), table.concat(order, ","))
	local saved_target = globals["broadcast_tab_0"]
	local sink = with_sink(mk_pane(9, {}))
	local sink_tab = mk_tab(90, 0, { sink })
	local solo_w = mk_broadcast_window({ sink_tab }, sink_tab)
	local wrong = {}
	for _, e in ipairs(EXPECT) do
		for i, mods in ipairs({ "NONE", "SHIFT" }) do
			sink.sent = {}
			table_callback("phys:" .. e[1], mods)(solo_w, sink)
			if sink.sent[1] ~= e[i + 1] then wrong[#wrong + 1] = e[1] .. "+" .. mods .. "=" .. tostring(sink.sent[1]) end
		end
	end
	check("B4d every punctuation key sends its own character", #wrong == 0, table.concat(wrong, " "))
	globals["broadcast_tab_0"] = saved_target -- the sink window above ends a broadcast it never started

	update_status(w, P1)
	check("B5 the status bar shows a BROADCAST badge", w.status:find("BROADCAST", 1, true) ~= nil, w.status)
	local text = title_of(format_tab(tab_info(bt, P1, true), {}, {}, {}, false, 40))
	check("B5b the broadcasting tab is marked", text:find("\u{f012}", 1, true) ~= nil, text)
	text = title_of(format_tab(tab_info(other, P3, false), {}, {}, {}, false, 40))
	check("B5c other tabs are not", text:find("\u{f012}", 1, true) == nil, text)

	w.active = other
	typed(w, P3)
	check("B6 after switching tabs it stops and types into the focused pane only", #P3.sent == 1 and #P1.sent == 5 and #P2.sent == 5 and globals["broadcast_tab_0"] == -1,
		#P3.sent .. "/" .. #P1.sent .. "/" .. #P2.sent)

	reset()
	P1, P2 = with_sink(mk_pane(1, {})), with_sink(mk_pane(2, {}))
	bt = mk_tab(10, 0, { P1, P2 })
	w = mk_broadcast_window({ bt }, bt)
	toggle_b(w, P1)
	w.kt = "broadcast"
	toggle_b(w, P1)
	update_status(w, P1)
	check("B7 toggling again turns it off and clears the badge", globals["broadcast_tab_0"] == -1 and w.status:find("BROADCAST", 1, true) == nil, w.status)

	reset()
	P1, P2 = with_sink(mk_pane(1, {})), with_sink(mk_pane(2, {}))
	bt = mk_tab(10, 0, { P1, P2 })
	w = mk_broadcast_window({ bt }, bt)
	toggle_b(w, P1)
	w.kt = nil -- config reload popped the table for one tick
	update_status(w, P1)
	check("B8 a lost key table is restored, badge stays", globals["broadcast_tab_0"] == 10 and w.status:find("BROADCAST", 1, true) ~= nil and #w.performed == 2, w.status)
		reset()
		P1, P2 = with_sink(mk_pane(1, {})), with_sink(mk_pane(2, {}))
		bt = mk_tab(10, 0, { P1, P2 })
		w = mk_broadcast_window({ bt }, bt)
		toggle_b(w, P1)
		w.kt = "copy_mode"
		update_status(w, P1)
		check("B8b active copy mode is not overridden by broadcast reconciliation", w.kt == "copy_mode" and #w.performed == 1, w.kt)

	local missing = {}
	for byte = string.byte("a"), string.byte("z") do
		local phys = "phys:" .. string.char(byte):upper()
		for _, mods in ipairs({ "NONE", "SHIFT", "CTRL" }) do
			if not table_callback(phys, mods) then missing[#missing + 1] = phys .. "+" .. mods end
		end
	end
	check("B9 every letter is mirrored plain, shifted and with ctrl", #missing == 0, table.concat(missing, ","))
	reset()
	P1, P2 = with_sink(mk_pane(1, {})), with_sink(mk_pane(2, {}))
	P2.send_text = function() error("pane gone") end
	bt = mk_tab(10, 0, { P1, P2 })
	w = mk_broadcast_window({ bt }, bt)
	toggle_b(w, P1)
	local survived = pcall(table_callback("phys:A", "NONE"), w, P1)
	check("B10 a dead pane does not stop the others getting the key", survived and P1.sent[1] == "a")
end

-- Paths under /work/ are git repos; `treehouse` answers each lease request. Discovery is forced
-- too: on Windows the Mac candidate paths cannot exist, which would tie the test to a local install.
-- Returns the function that restores the real process runner and discovery.
-- The interpreter the config names (platform.lua) and the one this host can actually run the policy
-- with: dt up installs the former, so the suite treats it as present unless a case says otherwise.
local native_python, host_python = platform.python, platform.is_windows and "python" or "python3"
local runtime_missing = false
local function mock_lease_pool(cwd, treehouse)
	local run = wezterm.run_child_process
	local util = require("util")
	local find_bin, exists = util.find_bin, util.exists
	util.find_bin = function(candidates)
		if candidates[1] and candidates[1]:find("treehouse", 1, true) then return candidates[1] end
		return find_bin(candidates)
	end
	util.exists = function(path)
		if path == native_python then return not runtime_missing end
		return exists(path)
	end
	wezterm.run_child_process = function(args)
		local line = table.concat(args, " ")
		if args[3] == "--repository-root" then
			local root = cwd:find("^/work/") and wezterm.json_encode(cwd) or "null"
			if args[5] ~= "--holder" then return true, root, "" end
			-- The lease label comes from the real script, so E3c checks the prefix it owns.
			local ok, holder, err = run({ host_python, args[2], "--holder" })
			check("the lease script prints a holder label", ok, err)
			return true, root .. "\n" .. (holder or ""), ""
		end
		if args[3] == "--native-argv" then
			-- The GUI hangs on an executable that is missing, so the platform python is load-bearing.
			check("native argv uses the platform python", args[1] == native_python, args[1])
			return run({ host_python, args[2], args[3], args[4], args[5] })
		end
		if line:find("rev-parse --is-inside-work-tree", 1, true) then
			if cwd:find("^/work/") then return true, "true\n", "" end
			return false, "", "fatal: not a git repository (or any of the parent directories): .git"
		end
		if line:find("branch --show-current", 1, true) then return true, "main\n", "" end
		if line:find("treehouse", 1, true) then return treehouse(args) end
		return false, "", "unexpected: " .. line
	end
	return function()
		wezterm.run_child_process = run
		util.find_bin, util.exists = find_bin, exists
	end
end

-- Background sweeps of idle pool leases started for `cwd` (wezterm.background_child_process is
-- recorded in `clears`).
local function sweeps(cwd)
	local n = 0
	for _, args in ipairs(clears) do
		if args[3] == "--sweep" and args[4] == cwd then n = n + 1 end
	end
	return n
end

-- The lease label every frontend uses; the sweep returns only leases carrying it.
local function labelled(args)
	for i, arg in ipairs(args) do
		if arg == "--lease-holder" then return (args[i + 1] or ""):find("^bootstrap%-fanout%-%x+$") ~= nil end
	end
	return false
end

-- ---- E1..E3: the clone shortcut starts a worktree; outside a git repo it clones in place and says so
local clone_e = key_action("e", platform.mods.CMD)
check("E0 the platform clone shortcut is bound to a callback", clone_e ~= nil)
if clone_e then
	local lease_args
	local function run_clone(cwd, treehouse_ok, treehouse_out, treehouse_err, dimensions, action, argv)
		local ran_treehouse = false
		lease_args = nil
		local restore = mock_lease_pool(cwd, function(args)
			ran_treehouse = true
			lease_args = args
			return treehouse_ok, treehouse_out, treehouse_err
		end)
		reset()
		local p = mk_pane(1, {})
		function p:get_dimensions() return dimensions or { cols = 160, viewport_rows = 44 } end
		function p:get_foreground_process_info() return { argv = argv or { "claude" } } end
		function p:get_current_working_dir() return { file_path = cwd } end
		local win = mk_window(0, true, {})
		win.performed = {}
		function win:perform_action(a, pane) self.performed[#self.performed + 1] = { a, pane } end
		(action or clone_e)(win, p)
		restore()
		return win, ran_treehouse
	end

	local win, ran = run_clone("/tmp/notes", false, "", "not in a git or jj repository: git rev-parse --show-toplevel: fatal: not a git repository")
	local msg = win.toasts[1] and win.toasts[1].message or ""
	check("E1 outside a git repo it still splits", #win.performed == 1, #win.performed)
	local plain_split = splits[win.performed[1][1]]
	check("E1b and relaunches the program in the same directory", plain_split and plain_split.command
		and plain_split.command.cwd == "/tmp/notes" and plain_split.command.args ~= nil and #win.toasts == 0)
	check("E1c without git's raw error text", msg:find("fatal", 1, true) == nil and msg:find("rev-parse", 1, true) == nil, msg)
	check("E1d and does not ask treehouse for a lease", not ran)
	check("E1e and sweeps no pool", #clears == 0, #clears)

	win = run_clone("/tmp/notes", false, "", "", nil, nil, { "codex", "resume", "source-session" })
	local resumed = splits[win.performed[1][1]]
	check("A plain-directory clone still rejects unsafe saved-session replay", resumed and resumed.command
		and resumed.command.args == nil and #win.toasts == 1)

	win = run_clone("/work/myrepo", false, "", "pool exhausted")
	msg = win.toasts[1] and win.toasts[1].message or ""
	check("E2 a real lease failure inside a repo keeps its reason", msg:find("pool exhausted", 1, true) ~= nil, msg)
	local failed = splits[win.performed[1][1]]
	check("E2b and does not relaunch the agent in the same checkout", failed and failed.command and failed.command.args == nil, failed and failed.command and tostring(failed.command.args))
	check("E2c and still sweeps idle leases, which is what frees an exhausted pool", sweeps("/work/myrepo") == 1, #clears)

	win = run_clone("/work/myrepo", true, "/work/pool/wt1\n", "")
	check("E3 a successful lease splits without a toast", #win.performed == 1 and #win.toasts == 0, #win.toasts)
	local ok_split = splits[win.performed[1][1]]
	check("E3b and relaunches the program in the leased worktree", ok_split and ok_split.command and ok_split.command.args ~= nil and ok_split.command.cwd == "/work/pool/wt1", ok_split and ok_split.command and tostring(ok_split.command.cwd))
	check("E3c the lease carries the clone label the sweep recognises", lease_args and labelled(lease_args), lease_args and table.concat(lease_args, " "))
	check("E3d and one background sweep follows the split", sweeps("/work/myrepo") == 1 and #clears == 1, #clears)
	check("E3e the sweep runs the platform python on the lease policy", clears[1] and clears[1][1] == native_python
		and clears[1][2]:find("program_clone_lease.py", 1, true) ~= nil, clears[1] and table.concat(clears[1], " "))

	if platform.is_mac then
		runtime_missing = true
		win, ran = run_clone("/work/myrepo", true, "/work/pool/wt1\n", "")
		runtime_missing = false
		msg = win.toasts[1] and win.toasts[1].message or ""
		check("E3f without the tooling interpreter a clone opens a shell and says how to install it",
			#win.performed == 1 and not ran and msg:find("dt up python%-tooling") ~= nil, msg)
		local shell_split = splits[win.performed[1][1]]
		check("E3g and never relaunches the agent in the checkout", shell_split and shell_split.command
			and shell_split.command.args == nil and shell_split.command.cwd == "/work/myrepo")
	end

	for _, case in ipairs({
		{ name = "narrow", dims = { cols = 2, viewport_rows = 44 }, action = clone_e },
		{ name = "short", dims = { cols = 160, viewport_rows = 2 }, action = key_action("e", platform.mods["CMD|SHIFT"]) },
	}) do
		win, ran = run_clone("/work/myrepo", true, "/work/pool/wt1\n", "", case.dims, case.action)
		check("clone refuses a " .. case.name .. " pane before acquiring a lease", not ran, tostring(ran))
		check("clone leaves a " .. case.name .. " pane intact", #win.performed == 0, #win.performed)
		check("clone explains insufficient split space", #win.toasts == 1
			and win.toasts[1].message:find("space", 1, true) ~= nil, #win.toasts)
	end

	local wsl = require("wsl")
	local old_is_pane, old_foreground, old_call, old_state = wsl.is_pane, wsl.foreground, wsl.call, wsl.state
	wsl.is_pane = function() return true end
	wsl.foreground = function() return { "omp" } end
	wsl.state = function() return nil end
	local bridge_sweeps = {}
	wsl.call = function(operation, ...)
		if operation == "clone" then
			return true, wezterm.json_encode({ lease = "/work/pool/wt1", cwd = "/work/pool/wt1/src", argv = { "omp" } }), ""
		end
		if operation == "sweep" then bridge_sweeps[#bridge_sweeps + 1] = { ... }; return true, "", "" end
		return false, "", "unexpected"
	end
	win = run_clone("/work/myrepo/src", true, "", "")
	ok_split = splits[win.performed[1][1]]
	local script = ok_split and ok_split.command and ok_split.command.args and ok_split.command.args[3]
	check("WSL clone pins the leased subdirectory before starting the app",
		script and script:find("cd -- " .. wezterm.shell_quote_arg("/work/pool/wt1/src") .. " && ", 1, true) == 1, script)
	check("WSL clone sweeps its Linux pool through the bridge, once, by source pane, never a native python",
		#bridge_sweeps == 1 and bridge_sweeps[1][1] == 1 and #clears == 0, #bridge_sweeps .. " " .. #clears)
	wsl.is_pane, wsl.foreground, wsl.call, wsl.state = old_is_pane, old_foreground, old_call, old_state

	-- E4: On Mac, a mux-server pane reports no process, so recover its program from the tty's
	-- foreground pid. Windows has no mux server, so without direct process info it stays a plain split.
	local function mux_command(procinfo_argv)
		local run = wezterm.run_child_process
		wezterm.run_child_process = function(args)
			local line = table.concat(args, " ")
			if line:find("cli --prefer-mux list", 1, true) then
				return true, '[{"pane_id":45,"tty_name":"/dev/ttys007","title":"claude","cwd":"file:///work/myrepo"}]', ""
			end
			if args[1] == "ps" then return true, "  501  502 zsh\n  502  502 claude --append-system-prompt be terse\n", "" end
			return false, "", "unexpected: " .. line
		end
		local real_info = wezterm.procinfo.get_info_for_pid
		wezterm.procinfo.get_info_for_pid = function(pid)
			if pid == 502 and procinfo_argv then return { argv = procinfo_argv } end
			return nil
		end
		local p = mk_pane(1, { agent_pane = "45" })
		function p:get_foreground_process_info() return nil end
		function p:get_current_working_dir() return { file_path = "/work/myrepo" } end
		local ok, cmd = pcall(require("panes").foreground_command, p)
		wezterm.run_child_process = run
		wezterm.procinfo.get_info_for_pid = real_info
		check("E4 foreground_command runs without error", ok, tostring(cmd))
		return cmd
	end
	if platform.is_mac then
		local exact = mux_command({ "claude", "--append-system-prompt", "be terse" })
		check("E4a the relaunch keeps the exact argv quoting", platform.run_then_shell(exact)[3]
			== "claude --append-system-prompt 'be terse'; exec zsh", wezterm.to_string(exact))
		local fallback = mux_command(nil)
		check("E4b without procinfo the ps text is the fallback", fallback == "claude --append-system-prompt be terse", tostring(fallback))
	else
		local p = mk_pane(1, {})
		function p:get_foreground_process_info() return nil end
		local run = wezterm.run_child_process
		wezterm.run_child_process = function() error("Windows must not query a Unix mux server") end
		local ok, command = pcall(require("panes").foreground_command, p)
		wezterm.run_child_process = run
		check("E4 Windows without direct process info uses a plain split", ok and command == nil, tostring(command))
	end
end

-- ---- F1..F3: the fan-out shortcut copies the focused program and restores focus
local fan = key_action("g", platform.mods["CMD|SHIFT"])
check("F0 the platform fan-out shortcut is bound to a callback", fan ~= nil)
if fan then
	local next_id = 100
	local reject_next_split = false
	local function attach_split(pane)
		pane.splits = pane.splits or {}
		function pane:split(opts)
			if reject_next_split then reject_next_split = false; error("split refused") end
			next_id = next_id + 1
			local child = mk_pane(next_id, {})
			child.opts = opts
			-- A new WSL pane has not published its working directory yet.
			child.get_current_working_dir = function() return nil end
			attach_split(child)
			self.splits[#self.splits + 1] = child
			activated[#activated + 1] = "pane" .. child.id
			return child
		end
	end
	-- pane.fan_out follows the clone contract (E1..E3): an agent never starts a second copy in
	-- the source checkout. iterm2/tests/daemon_test.py FanOutTests asserts the same for iTerm2.
	-- `leases` is how many worktrees the mocked pool hands out before reporting exhaustion.
	local lease_calls = 0
	local function run_fan(cols, rows, argv, cwd, leases, lease_root)
		reset()
		next_id = 100
		lease_calls = 0
		local restore = mock_lease_pool(cwd, function()
			lease_calls = lease_calls + 1
			if lease_calls > (leases or math.huge) then return false, "", "pool exhausted" end
			return true, (lease_root or "/work/pool") .. "/wt" .. lease_calls .. "\n", ""
		end)
		local origin = mk_pane(1, {})
		function origin:get_dimensions() return { cols = cols, viewport_rows = rows } end
		function origin:get_foreground_process_info() return { argv = argv } end
		function origin:get_current_working_dir() return { file_path = cwd } end
		attach_split(origin)
		local win = mk_window(0, true, {})
		local ok, err = pcall(fan, win, origin)
		restore()
		check("F0b fan-out runs without error", ok, tostring(err))
		return origin, win
	end
	local split_opts = {}
	local function collect(pane)
		for _, child in ipairs(pane.splits or {}) do
			split_opts[#split_opts + 1] = child.opts
			collect(child)
		end
	end
	local function count(pred)
		local n = 0
		for _, opts in ipairs(split_opts) do if pred(opts) then n = n + 1 end end
		return n
	end
	local function runs_claude(opts) return opts.args ~= nil and table.concat(opts.args, " "):find("claude", 1, true) ~= nil end

	local origin, win = run_fan(300, 44, { "claude" }, "/work/myrepo")
	split_opts = {}; collect(origin)
	check("F1 fan-out of an agent splits at least once", #split_opts >= 1, #split_opts)
	check("F2 new fan-out panes re-run the focused program", count(runs_claude) == #split_opts, count(runs_claude) .. "/" .. #split_opts)
	local distinct = {}
	for _, opts in ipairs(split_opts) do distinct[opts.cwd or ""] = true end
	local distinct_n = 0
	for _ in pairs(distinct) do distinct_n = distinct_n + 1 end
	check("F4 each agent cell gets its own leased worktree", distinct_n == #split_opts and not distinct["/work/myrepo"], distinct_n .. "/" .. #split_opts)
	check("F4b one lease per new program", lease_calls == #split_opts, lease_calls)
	check("F4c a fully leased fan-out does not toast", #win.toasts == 0, #win.toasts)
	check("F4d one sweep after the whole grid, never one per cell", sweeps("/work/myrepo") == 1 and #clears == 1, #clears)
	check("F3 focus returns to the original pane after the splits", activated[#activated] == "pane1", activated[#activated])

	origin = run_fan(300, 44, { "-zsh" }, "/work/myrepo")
	split_opts = {}; collect(origin)
	check("F5 a bare shell fans out in place without leases", lease_calls == 0 and count(function(o) return o.cwd == "/work/myrepo" and o.args == nil end) == #split_opts, lease_calls)
	check("F5b and without a sweep", #clears == 0, #clears)

	local total = #split_opts
	origin, win = run_fan(300, 44, { "claude" }, "/work/myrepo", 1)
	split_opts = {}; collect(origin)
	check("F6 lease exhaustion keeps the grid", #split_opts == total, #split_opts .. "/" .. total)
	check("F6b only the leased cell runs the agent", count(runs_claude) == 1 and count(function(o) return o.cwd == "/work/pool/wt1" end) == 1, count(runs_claude))
	check("F6c the rest are plain shells in the source folder", count(function(o) return o.cwd == "/work/myrepo" and o.args == nil end) == total - 1)
	check("F6d and the reason is toasted once", #win.toasts == 1 and win.toasts[1].message:find("pool exhausted", 1, true) ~= nil, #win.toasts)
	check("F6e and the exhausted pool gets one sweep", sweeps("/work/myrepo") == 1 and #clears == 1, #clears)

	origin, win = run_fan(300, 44, { "claude" }, "/tmp/notes")
	split_opts = {}; collect(origin)
	check("F7 an agent outside a repo fans out in place without leases", lease_calls == 0
		and count(function(o) return runs_claude(o) and o.cwd == "/tmp/notes" end) == total
		and #split_opts == total and #win.toasts == 0, count(runs_claude) .. " " .. #win.toasts)
	check("F7b and without a sweep", #clears == 0, #clears)
	origin, win = run_fan(300, 44, { "claude" }, nil)
	split_opts = {}; collect(origin)
	check("F8 unknown cwd never relaunches the agent without a lease", #split_opts == total and count(runs_claude) == 0
		and #win.toasts == 1, count(runs_claude) .. " " .. #win.toasts)
	local was_mac, was_windows = platform.is_mac, platform.is_windows
	platform.is_mac, platform.is_windows = true, false
	origin, win = run_fan(300, 44, { "codex", "resume", "source-session" }, "/work/myrepo")
	split_opts = {}; collect(origin)
	check("Native fan-out rejects saved sessions before leasing", lease_calls == 0 and #split_opts == total
		and count(function(o) return o.args == nil end) == total and #win.toasts == 1, lease_calls)
	origin, win = run_fan(300, 44, { "codex", "-C", "/work/myrepo" }, "/work/myrepo")
	platform.is_mac, platform.is_windows = was_mac, was_windows
	split_opts = {}; collect(origin)
	for _, opts in ipairs(split_opts) do
		local command = table.concat(opts.args or {}, " ")
		check("Native fan-out pins explicit Codex cwd to its lease", opts.cwd and command:find(opts.cwd, 1, true)
			and not command:find("/work/myrepo", 1, true), command)
	end
	if platform.is_mac then
		local created, root, err = wezterm.run_child_process({ "python3", "-c",
			"import os,tempfile; root=os.path.realpath(tempfile.mkdtemp(prefix=\"fanout O'Brien \")); os.mkdir(root+'/wt1'); print(root)" })
		root = (root or ""):gsub("%s+$", "")
		check("Native fan-out launch fixture exists", created and root ~= "", err)
		if created and root ~= "" then
			origin = run_fan(150, 22, { "python3", "-c", "import os; print('FANOUT_CWD=' + os.getcwd())" },
				"/work/myrepo", 1, root)
			split_opts = {}; collect(origin)
			check("Native fan-out produces one executable launch", #split_opts == 1 and split_opts[1].args ~= nil)
			if #split_opts == 1 and split_opts[1].args then
				local ok, out, failure = wezterm.run_child_process(split_opts[1].args)
				check("Native fan-out command enters the lease despite an inherited source cwd",
					ok and out:find("FANOUT_CWD=" .. root .. "/wt1", 1, true) ~= nil, out .. failure)
				wezterm.run_child_process({ "python3", "-c", "import os,sys; os.rmdir(sys.argv[1])", root .. "/wt1" })
				local _, missing = wezterm.run_child_process(split_opts[1].args)
				check("Native fan-out never starts the program when its lease directory is missing",
					not missing:find("FANOUT_CWD=", 1, true), missing)
			end
			wezterm.run_child_process({ "python3", "-c",
				"import os,sys; child=sys.argv[1]+'/wt1'; os.path.isdir(child) and os.rmdir(child); os.rmdir(sys.argv[1])", root })
		end
	end
	-- Native split failures may have launched a child, so retain and identify the lease.
	reject_next_split = true
	origin, win = run_fan(300, 44, { "claude" }, "/work/myrepo")
	check("A failed native fan-out reports the retained lease", #origin.splits == 0 and #win.toasts == 1
		and win.toasts[1].message:find("/work/pool/wt1", 1, true) ~= nil, win.toasts[1] and win.toasts[1].message)
	-- Every WSL program subdivision uses the shared owned-lease transaction.
	local wsl = require("wsl")
	local old_is_pane, old_foreground, old_call = wsl.is_pane, wsl.foreground, wsl.call
	local allocations, bridge_sweeps = 0, 0
	wsl.is_pane = function() return true end
	wsl.foreground = function() return { "claude" } end
	wsl.call = function(operation, source)
		assert(source == 1, "each bridge call names the original source pane")
		if operation == "sweep" then
			assert(allocations == 7, "the sweep follows the grid's own leases")
			bridge_sweeps = bridge_sweeps + 1
			return true, "", ""
		end
		assert(operation == "clone", "each lease must come from the original source")
		allocations = allocations + 1
		return true, wezterm.json_encode({ lease = "/work/lease" .. allocations, cwd = "/work/lease" .. allocations .. "/src", argv = { "claude" } })
	end
	origin = run_fan(300, 44, { "claude" }, "/work/notes")
	split_opts = {}; collect(origin)
	local leases = {}
	for _, opts in ipairs(split_opts) do
		check("WSL fan-out pins each owned lease in the Linux launch", opts.args[3]:find("cd -- " .. opts.cwd .. " && ", 1, true) == 1, opts.args[3])
		check("WSL fan-out does not share an agent checkout", not leases[opts.cwd] and opts.cwd ~= "/work/notes", opts.cwd)
		check("WSL fan-out preserves the source subdirectory", opts.cwd:sub(-4) == "/src", opts.cwd)
		leases[opts.cwd] = true
	end
	check("WSL fan-out allocates once per new program", allocations == #split_opts and allocations == 7, allocations)
	check("WSL fan-out sweeps its Linux pool once through the bridge, never a native python", bridge_sweeps == 1 and #clears == 0, bridge_sweeps .. " " .. #clears)
	local returned
	wsl.call = function(operation, payload)
		if operation == "return" then returned = wezterm.json_parse(payload); return true end
		return true, wezterm.json_encode({ lease = "/work/unspawned", cwd = "/work/unspawned/src", argv = { "claude" }, lease_id = "owned", holder = "owner" })
	end
	reject_next_split = true
	origin = run_fan(300, 44, { "claude" }, "/work/notes")
	check("A rejected native split returns only its unspawned allocation", #origin.splits == 0 and returned and returned.lease_id == "owned" and returned.lease == "/work/unspawned")
	check("A failed fan-out still restores source focus", activated[#activated] == "pane1")
	wsl.is_pane, wsl.foreground, wsl.call = old_is_pane, old_foreground, old_call

end

-- ---- U1..U6: the quiet-window context on the right status, and pane counts in the tab title
reset()
A = mk_pane(1, {})
t1 = mk_tab(10, 0, { A })
w = mk_window(0, true, { t1 })
update_status(w, A)
check("U1 no badges in a quiet window", no_badge(w.status), w.status)
check("U1 a quiet window shows a clock", plain(w.status):match("%d%d:%d%d") ~= nil, w.status)
check("U1 the default workspace is not labeled", w.status:find("default", 1, true) == nil, w.status)
w.ws = "/Users/jx/work/ws2"
update_status(w, A)
check("U2 a non-default workspace is labeled by basename", w.status:find("ws2", 1, true) ~= nil, w.status)

reset()
A = mk_pane(1, {})
B = mk_pane(2, { agent_status = "waiting:" .. os.time() })
t1 = mk_tab(10, 0, { A, B })
w = mk_window(0, true, { t1 })
w.ws = "ws2"
update_status(w, A)
local bare = plain(w.status)
check("U4 a waiting badge wins over workspace and clock",
	bare:find("1 waiting") ~= nil and bare:find("ws2", 1, true) == nil
		and bare:match("%d%d:%d%d") == nil, bare)

reset()
A = mk_pane(1, {})
t1 = mk_tab(10, 0, { A })
w = mk_window(0, true, { t1 })
globals.flash_text = "saved"
globals.flash_until = os.time() + 10
update_status(w, A)
check("U5 a flash message also suppresses the clock", plain(w.status):match("%d%d:%d%d") == nil, w.status)
globals.flash_text, globals.flash_until = nil, nil

reset()
A = mk_pane(1, {})
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
txt = title_of(format_tab(tab_info(t1, A, false), {}, { {}, {}, {} }, {}, false, 60))
check("U6 a background tab counts its own panes, not the active tab's", txt:find("\u{b7}2", 1, true) ~= nil
	and txt:find("\u{b7}3", 1, true) == nil, txt)
local solo_tab = mk_tab(11, 0, { A })
txt = title_of(format_tab(tab_info(solo_tab, A, false), {}, { {}, {} }, {}, false, 60))
check("U6 a single-pane background tab shows no pane count", txt:find("\u{b7}", 1, true) == nil, txt)

-- ---- R: rounded tab geometry and state cues survive explicit colors and hover.
reset()
A = mk_pane(1, {})
t1 = mk_tab(10, 0, { A })
local function render_tab(active, hover, width, title)
	local info = tab_info(t1, A, active)
	info.tab_title = title or "repo@main"
	return format_tab(info, {}, {}, config, hover, width or 32)
end
local function underlined_text(items)
	local underline, text = false, ""
	if type(items) == "string" then return text end
	for _, item in ipairs(items) do
		if item == "ResetAttributes" then underline = false
		elseif item.Attribute and item.Attribute.Underline then
			underline = item.Attribute.Underline ~= "None"
		elseif item.Text and underline then text = text .. item.Text end
	end
	return text
end
local rendered = render_tab(true, false)
txt, bg = title_of(rendered)
check("R1 active pills have rounded caps and no trailing gap", txt == "\u{e0b6} 1: repo@main \u{e0b4}", txt)
check("R1 the active pill is blue", bg == "#89b4fa", bg)
check("R1 only the active tab number is underlined", underlined_text(rendered) == "1", underlined_text(rendered))
check("R1 the result is accepted by WezTerm's formatter", pcall(wezterm.format, rendered))
txt, bg = title_of(render_tab(false, false))
check("R2 inactive pills are gray", bg == "#45475a", bg)
check("R2 inactive tab numbers are not underlined", underlined_text(render_tab(false, false)) == "")
txt, bg = title_of(render_tab(false, true))
check("R3 inactive hover lightens the pill", bg == "#585b70", bg)
txt, bg = title_of(render_tab(true, true))
check("R3 active hover stays blue", bg == "#89b4fa", bg)
A.vars.agent_status = "waiting:900"
globals["broadcast_tab_0"] = 10
rendered = render_tab(true, true)
txt, bg = title_of(rendered)
check("R4 waiting wins over active and hover", bg == "#f5a142", bg)
check("R4 broadcast and waiting coexist", txt:find("\u{f012}", 1, true) ~= nil and txt:find("\u{f0f3}", 1, true) ~= nil, txt)
check("R4 an alert still identifies the active tab", underlined_text(rendered) == "1")
A.vars.agent_status = "done:901"
txt, bg = title_of(render_tab(false, true))
check("R5 done wins over inactive hover", bg == "#a6e3a1", bg)
check("R5 broadcast and done coexist", txt:find("\u{f012}", 1, true) ~= nil and txt:find("\u{f00c}", 1, true) ~= nil, txt)

-- ---- W: reserve status and pane-count cells before shortening user titles.
reset()
A = mk_pane(1, { agent_status = "waiting:902" })
B = mk_pane(2, {})
t1 = mk_tab(10, 0, { A, B })
globals["broadcast_tab_0"] = 10
local long_title = "bootstrap@codex/update-skills-on-bootstrap"
txt = title_of(render_tab(true, false, 24, long_title))
check("W1 long titles end with an ellipsis", txt:find("…", 1, true) ~= nil, txt)
check("W1 pane count is reserved before truncating the title", txt:find(" ·2 \u{e0b4}", 1, true) ~= nil, txt)
check("W1 both status icons survive title truncation", txt:find("\u{f012}", 1, true) ~= nil and txt:find("\u{f0f3}", 1, true) ~= nil, txt)
check("W1 the entire decorated title fits", wezterm.column_width(txt) <= 24, wezterm.column_width(txt))
txt = title_of(render_tab(true, false, 12, long_title))
check("W2 narrow tabs drop the pane count before the status icons", txt:find("·2", 1, true) == nil
	and txt:find("\u{f012}", 1, true) ~= nil and txt:find("\u{f0f3}", 1, true) ~= nil, txt)
txt, bg = title_of(render_tab(true, false, 2, long_title))
check("W3 two-cell tabs keep both icons without decoration", txt == "\u{f012}\u{f0f3}", txt)
check("W3 tiny tabs retain the waiting fill", bg == "#f5a142", bg)

reset()
A = mk_pane(1, {})
t1 = mk_tab(10, 0, { A })
txt = title_of(render_tab(true, false, 12, "界界界界"))
check("W4 wide characters are truncated by cells", txt == "\u{e0b6} 1: 界界… \u{e0b4}", txt)
txt = title_of(render_tab(true, false, 12, "e\u{301}e\u{301}e\u{301}e\u{301}"))
check("W4 combining characters fit without unnecessary truncation", txt:find("…", 1, true) == nil, txt)
for _, title in ipairs({ "界界界界界界", "🔔✅📡🔔✅📡", "👩‍💻👩‍💻👩‍💻", long_title, "e\u{301}e\u{301}e\u{301}e\u{301}" }) do
	for width = 0, 32 do
		local result = render_tab(true, false, width, title)
		local text = title_of(result)
		check("W5 bounded Unicode title at width " .. width .. ": " .. title,
			wezterm.column_width(text) <= width and pcall(wezterm.format, result), text)
	end
end
txt = title_of(render_tab(true, false, 32, "x"))
check("W6 short labels do not stretch to the maximum width", txt == "\u{e0b6} 1: x \u{e0b4}", txt)
local two_digit = tab_info(t1, A, true)
two_digit.tab_index, two_digit.tab_title = 11, long_title
rendered = format_tab(two_digit, {}, {}, config, false, 16)
txt = title_of(rendered)
check("W7 multi-digit tab numbers reserve their full width", wezterm.column_width(txt) <= 16
	and underlined_text(rendered) == "12" and txt:find("…", 1, true) ~= nil, txt)

-- ---- V: the fancy bar hosts the rounded pills, with the terminal font and fallbacks below the native window controls.
check("V1 rounded tabs use the fancy bar", config.use_fancy_tab_bar == true)
check("V1b the fancy bar uses the terminal font chain", config.window_frame.font == config.font)
check("V1c tabs drop the per-tab close button", config.show_close_tab_button_in_tabs == false)
check("V1e tab dividers blend into the bar", config.colors.tab_bar.inactive_tab_edge == config.colors.tab_bar.background)
check("V1d the frame rate cap matches a 120Hz display", config.max_fps == 120, config.max_fps)
check("V2 terminal and tabs use 14pt", config.font_size == 14.0, config.font_size)
check("V3 single tabs stay visible", config.hide_tab_bar_if_only_one_tab == false)
check("V4 tab labels have a 32-cell ceiling", config.tab_max_width == 32, config.tab_max_width)
check("V5 active tabs use blue with dark text", config.colors.tab_bar.active_tab.bg_color == "#89b4fa"
	and config.colors.tab_bar.active_tab.fg_color == "#11111b")
check("V6 inactive tabs retain readable light text", config.colors.tab_bar.inactive_tab.bg_color == "#45475a"
	and config.colors.tab_bar.inactive_tab.fg_color == "#a6adc8")
check("V7 the renderer owns tab numbers", config.show_tab_index_in_tab_bar == false)
if require("platform").is_mac then
	check("V8 Mac uses a native resizable title bar",
		config.window_decorations == "TITLE|RESIZE|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR")
	-- Native decorations reserve their own space above the tab strip, so the old traffic-light
	-- offsets must not leave extra space above or to the left of terminal tabs.
	check("V9 the tab strip has no integrated-control top inset", config.window_frame.border_top_height == nil)
	check("V9 the tab strip has no integrated-control left inset", config.window_frame.border_left_width == nil)
	check("V8b Mac renders with WebGpu", config.front_end == "WebGpu", config.front_end)
	check("V8c Mac is translucent over a blur", config.window_background_opacity == 0.95
		and config.macos_window_background_blur == 20, config.window_background_opacity)
	check("V10 Cmd-click bypasses fullscreen mouse capture", config.bypass_mouse_reporting_modifiers == "CMD")
	-- links.lua owns the single click; a later module that replaced config.mouse_bindings would drop it.
	local plain_click, captured, ctrl, multi = {}, {}, {}, {}
	for _, binding in ipairs(config.mouse_bindings or {}) do
		local up = binding.event.Up
		if binding.mouse_reporting or binding.alt_screen then
			captured[#captured + 1] = binding
		elseif binding.mods == "NONE" and up and up.button == "Left" then
			if up.streak == 1 then
				plain_click[#plain_click + 1] = binding
			else
				multi[up.streak] = binding
			end
		end
		if binding.mods == "CTRL" then
			ctrl[#ctrl + 1] = binding
		end
	end
	check("V11 exactly one plain left-click binding", #plain_click == 1, #plain_click)
	check("V12 a mouse-capturing app keeps its clicks and drags", #captured == 0, #captured)
	check("V13 Ctrl+click has no binding", #ctrl == 0, #ctrl)
	local click = plain_click[1] and callback_of[plain_click[1].action]
	check("V14 plain click runs a callback", type(click) == "function")
	if click then
		-- Drives the production open-uri handler the way WezTerm does when the click lands on a link.
		local function click_link(mods)
			local link_win = { toasts = 0 }
			function link_win:keyboard_modifiers() return mods end
			function link_win:perform_action() self.result = handlers["open-uri"](self, {}, "https://example.com/docs") end
			function link_win:copy_to_clipboard(text) self.copied = text end
			function link_win:toast_notification() self.toasts = self.toasts + 1 end
			selection_action, selection_action_mode = nil, nil
			local ok, err = pcall(click, link_win, {})
			check("V14 plain click callback runs without error (" .. mods .. ")", ok, tostring(err))
			return link_win
		end
		local clicked = click_link("NONE")
		check("V15 plain click completes the selection to clipboard and primary",
			selection_action == "CompleteSelectionOrOpenLinkAtMouseCursor" and selection_action_mode == "ClipboardAndPrimarySelection",
			tostring(selection_action) .. " " .. tostring(selection_action_mode))
		check("V16 plain click on a link copies it and opens nothing", clicked.copied == "https://example.com/docs" and clicked.result == false and clicked.toasts == 1,
			tostring(clicked.copied))
		clicked = click_link("SUPER")
		check("V17 Cmd+click on a link leaves it to WezTerm's opener", clicked.copied == nil and clicked.result == nil)
	end
	for _, streak in ipairs({ 2, 3 }) do
		local copy = multi[streak] and callback_of[multi[streak].action]
		check("V18 click streak " .. streak .. " runs a copy callback", type(copy) == "function")
		if copy then
			local selected, toasts = "copied text", {}
			local fake = {
				perform_action = function() end,
				get_selection_text_for_pane = function() return selected end,
				toast_notification = function(_, title, message, _, timeout) toasts[#toasts + 1] = { title, message, timeout } end,
			}
			selection_action, selection_action_mode = nil, nil
			local ok, err = pcall(copy, fake, {})
			check("V18 click streak " .. streak .. " callback runs without error", ok, tostring(err))
			check("V19 click streak " .. streak .. " copies without opening a link",
				selection_action == "CompleteSelection" and selection_action_mode == "ClipboardAndPrimarySelection", tostring(selection_action))
			check("V20 click streak " .. streak .. " confirms with a toast",
				#toasts == 1 and toasts[1][1] == "WezTerm" and toasts[1][2]:find("Copied", 1, true) ~= nil and toasts[1][3] == 1500)
			selected = ""
			copy(fake, {})
			check("V21 click streak " .. streak .. " on nothing shows no toast", #toasts == 1, #toasts)
		end
	end
end

-- Maximize once on Mac when first seen; Windows native window management keeps its current size.
-- A later tick must not maximize again: that fights a drag and stretches the frame.
reset()
A = mk_pane(1, {})
t1 = mk_tab(10, 0, { A })
w = mk_window(0, true, { t1 })
update_status(w, A)
local expected_maximizes = platform.is_mac and 1 or 0
check("Z1 first update-status follows platform zoom behavior", w.maximized == expected_maximizes, w.maximized)
update_status(w, A)
check("Z1 a later tick does not change platform zoom behavior", w.maximized == expected_maximizes, w.maximized)

local override_sets = 0
if focus_changed then
	reset()
	w = mk_window(0, true, {})
	pcall(focus_changed, w)
	w.focused = false
	pcall(focus_changed, w)
	override_sets = w.override_sets
end
check("Z2 focus changes do not rewrite config overrides", override_sets == 0, override_sets)

reset()
A = mk_pane(1, {})
t1 = mk_tab(10, 0, { A })
w = mk_window(0, true, { t1 })
function w:is_focused() error("receiving from an empty and closed channel") end
local closed_logs, prior_log_error = {}, wezterm.log_error
wezterm.log_error = function(message) closed_logs[#closed_logs + 1] = message end
check("Z3 update-status survives a closed window", pcall(update_status, w, A))
wezterm.log_error = prior_log_error
for _, message in ipairs(closed_logs) do
	check("Z3 only the expected closed-window diagnostic is logged",
		message:find("receiving from an empty and closed channel", 1, true) ~= nil, message)
end

check("typing keeps the scroll position", config.scroll_to_bottom_on_input == false)

do
	local save = key_action("s", platform.mods["CMD|SHIFT"])
	check("scrollback shortcut invokes a callback", save ~= nil)
	if save then
		local tmp = os.getenv("TMPDIR") or os.getenv("TEMP") or os.getenv("TMP") or platform.home
		local home = tmp .. "/wez-export-" .. os.time() .. "-" .. math.random(100000, 999999) .. " space café"
		assert(not pcall(wezterm.read_dir, home), "export fixture already exists")
		local old_home = platform.home
		platform.home = home
		local window = mk_window(0, true, {})
		local pane = {}
		function pane:get_current_working_dir() return nil end
		function pane:get_dimensions() return { scrollback_rows = 2 } end
		function pane:get_lines_as_text(count)
			assert(count == 2)
			return "history marker\nvisible marker\n\n"
		end
		function window:copy_to_clipboard(path)
			local file = assert(io.open(path, "r"))
			self.contents = file:read("*a")
			file:close()
			self.copied = path
		end
		local ok, err = pcall(save, window, pane)
		check("scrollback export runs", ok, err)
		local prefix = home .. "/.agent-local/handoff/scrollback-"
		check("scrollback clipboard contains the absolute saved path",
			window.copied and window.copied:sub(1, #prefix) == prefix
				and window.copied:match("scrollback%-%d+%-%d+%.txt$") ~= nil, window.copied)
		check("scrollback file is readable before clipboard publication",
			window.contents == "history marker\nvisible marker\n", window.contents)
		check("scrollback notification reports the copied path",
			#window.toasts == 1 and window.toasts[1].message == "Saved scrollback: " .. (window.copied or ""))
		local open = io.open
		window.copied, window.toasts = nil, {}
		io.open = function(path, mode)
			if mode == "w" then return nil, "disk full" end
			return open(path, mode)
		end
		ok, err = pcall(save, window, pane)
		io.open, platform.home = open, old_home
		check("failed scrollback write leaves the clipboard alone", ok and window.copied == nil, err)
		check("failed scrollback write reports the error",
			#window.toasts == 1 and window.toasts[1].message:find("disk full", 1, true) ~= nil)
		local listed, paths = pcall(wezterm.read_dir, home .. "/.agent-local/handoff")
		if listed then
			for _, path in ipairs(paths) do os.remove(path) end
		end
		if platform.is_windows then
			wezterm.run_child_process({ "cmd.exe", "/c", "rmdir", "/s", "/q", home })
		else
			wezterm.run_child_process({ "rmdir", home .. "/.agent-local/handoff", home .. "/.agent-local", home })
		end
	end
end

-- ---- G1..G4: closing an agent pane asks the agent to exit first; other panes close at once
do
	local panes_mod = require("panes")
	check("G1 claude, codex, npm codex and devin are agents",
		panes_mod.agent_exit_command({ "claude", "--resume" }) == "/exit"
		and panes_mod.agent_exit_command({ "/opt/homebrew/bin/codex" }) == "/quit"
		and panes_mod.agent_exit_command({ "node", "/usr/lib/node_modules/@openai/codex/bin/codex.js" }) == "/quit"
		and panes_mod.agent_exit_command({ "devin" }) == "/exit"
		and panes_mod.agent_exit_command("claude --append-system-prompt be terse") == "/exit")
	check("G2 shells, other programs and devin acp are not agents",
		panes_mod.agent_exit_command({ "zsh" }) == nil and panes_mod.agent_exit_command(nil) == nil
		and panes_mod.agent_exit_command({ "devin", "acp" }) == nil
		and panes_mod.agent_exit_command({ "devin", "acp", "--agent-type", "codemap" }) == nil
		and panes_mod.agent_exit_command({ "vim", "claude" }) == nil)
	local close = key_action("w", platform.mods.CMD)
	check("G3 the close shortcut is a callback", close ~= nil)
	if close then
		local function run_close(argv_after, gone_at)
			local argv = { "claude" }
			local p = mk_pane(7, {})
			function p:get_foreground_process_info() return { argv = argv } end
			local win = { performed = {} }
			function win:perform_action(a) self.performed[#self.performed + 1] = a end
			local sleep, slept = wezterm.sleep_ms, 0
			wezterm.sleep_ms = function(ms)
				slept = slept + ms
				if slept >= (gone_at or 1000) then argv = argv_after end
			end
			local ok, err = pcall(close, win, p)
			wezterm.sleep_ms = sleep
			return ok, err, win.performed, slept
		end
		local ok, err, performed, slept = run_close({ "zsh" })
		check("G3 an agent pane gets Ctrl+C, its exit command and Enter, then closes", ok and #performed == 4
			and send_string_of[performed[2]] == "/exit"
			and wezterm.to_string(performed[4]) == wezterm.to_string(wezterm.action.CloseCurrentPane({ confirm = false })),
			tostring(err))
		check("G3 the close waits only until the agent is gone", slept < 2000, tostring(slept))
		ok, err, performed, slept = run_close({ "claude" })
		check("G4 an agent that never exits is closed after the wait", ok and #performed == 4 and slept >= 5000,
			tostring(err) .. " " .. tostring(slept))
		-- The agent quits on the Ctrl+C itself: nothing more may be typed into the shell behind it.
		ok, err, performed = run_close({ "zsh" }, 300)
		check("G4 an agent gone after Ctrl+C gets no exit string, then closes", ok and #performed == 2
			and wezterm.to_string(performed[2]) == wezterm.to_string(wezterm.action.CloseCurrentPane({ confirm = false })),
			tostring(err) .. " " .. tostring(performed and #performed))
		local p = mk_pane(8, {})
		function p:get_foreground_process_info() return { argv = { "zsh" } } end
		local win = { performed = {} }
		function win:perform_action(a) self.performed[#self.performed + 1] = a end
		ok, err = pcall(close, win, p)
		check("G4 a shell pane closes at once without a prompt", ok and #win.performed == 1
			and wezterm.to_string(win.performed[1]) == wezterm.to_string(wezterm.action.CloseCurrentPane({ confirm = false })),
			tostring(err))
	end
end

-- ---- L1..L5: light mode (Cmd+Shift+T) flips the appearance file and the next load reads it.
-- Only under tests/run.sh, which points XDG_STATE_HOME at a temp dir: never write your real file.
if platform.is_mac and real_getenv("XDG_STATE_HOME") then
	local look = require("look")
	check("L1 dark without an appearance file", look.mode() == "dark" and config.color_scheme == "Catppuccin Mocha", config.color_scheme)
	local toggle = key_action("t", platform.mods["CMD|SHIFT"])
	check("L2 Cmd+Shift+T is bound to the toggle", toggle ~= nil)
	if toggle then
		local real_reload = wezterm.reload_configuration
		local reloads = 0
		wezterm.reload_configuration = function() reloads = reloads + 1 end
		toggle()
		check("L3 the toggle writes light and reloads", look.mode() == "light" and reloads == 1, look.mode())
		package.loaded.look = nil
		local light = require("look")
		check("L4 a light file gives Latte and a light bar",
			light.theme.scheme == "Catppuccin Latte Ink" and light.tab_bar.background == "#e6e9ef", light.theme.scheme)
		local paper = {}
		light.apply(paper)
		local ink = paper.color_schemes and paper.color_schemes["Catppuccin Latte Ink"]
		check("L6 light mode is opaque with darkened accents in both ANSI rows and a grey cursor",
			paper.window_background_opacity == 1.0 and ink and ink.background == "#eff1f5"
			and ink.ansi[4] == "#996114" and ink.brights[6] == "#8839ef" and ink.cursor_bg == "#7c7f93",
			ink and ink.ansi[4])
		toggle()
		check("L5 a second press goes back to dark", look.mode() == "dark" and reloads == 2, look.mode())
		wezterm.reload_configuration = real_reload
		package.loaded.look = look
	end
end

io.stderr:write(string.format("LOGIC TEST: %d passed, %d failed\n", passed, #failures))
for _, f in ipairs(failures) do io.stderr:write("  FAIL " .. f .. "\n") end
return wezterm.config_builder()
