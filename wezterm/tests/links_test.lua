-- Checks wezterm/lib/links.lua: target parsing, rule table and the open-uri handler. Run via tests/run.sh, or:
--   wezterm --config-file $PWD/tests/links_test.lua show-keys 2>&1 | grep -E "LINKS TEST|FAIL"   (absolute path: lib/ is found from it)
local wezterm = require("wezterm")
local here = wezterm.config_file:gsub("\\", "/"):gsub("/tests/[^/]*$", "")
package.path = here .. "/lib/?.lua;" .. package.path
local platform = require("platform")
local util = require("util")

local handler
wezterm.on = function(name, fn) if name == "open-uri" then handler = fn end end
local spawned = {}
wezterm.background_child_process = function(args) spawned[#spawned + 1] = args end

-- action_callback returns an opaque action in WezTerm; keep the function so the click paths can run.
wezterm.action_callback = function(fn) return { callback = fn } end

local links = require("links")
local config = {}
links.apply(config)

local passed, failures = 0, {}
local function check(name, ok, detail)
	if ok then passed = passed + 1 else failures[#failures + 1] = name .. (detail and (": " .. tostring(detail)) or "") end
end

local p, l, c = links.parse_target("src/a.ts:42:7")
check("L1 path:line:col", p == "src/a.ts" and l == 42 and c == 7, p)
p, l, c = links.parse_target("a.ts:9")
check("L2 path:line", p == "a.ts" and l == 9 and c == nil)
p, l = links.parse_target("src/a.ts")
check("L3 bare path", p == "src/a.ts" and l == nil)

check("L4 default URL rules kept first", #config.hyperlink_rules > 3 and not config.hyperlink_rules[1].format:match("^fileline"))
local formats = {}
for _, r in ipairs(config.hyperlink_rules) do formats[#formats + 1] = r.format end
local joined = table.concat(formats, "\n")
check("L5 file rule present", joined:find("fileline:$0", 1, true) ~= nil)
check("L6 PR rule present", joined:find("github.com/$1/pull/$2", 1, true) ~= nil)

local pane = { get_current_working_dir = function() return nil end }
check("L7 foreign URI left to WezTerm", handler(nil, pane, "https://example.com") == nil)
check("L8 missing file swallowed, nothing spawned", handler(nil, pane, "fileline:/no/such/file.ts:3") == false and #spawned == 0)
check("L9 existing file opens", handler(nil, pane, "fileline:" .. here .. "/wezterm.lua:2") == false and #spawned == 1)
check("L10 line passed to --goto", spawned[1] and spawned[1][#spawned[1]]:match(":2$") ~= nil, spawned[1] and spawned[1][#spawned[1]])

local qs = config.quick_select_patterns or {}
check("L11 quick select adds paths, :line, Jira keys and owner/repo#N", #qs == 4, #qs)
local noncapturing = true
for _, pat in ipairs(qs) do
	-- A bare "(" not followed by "?" is a capture group, which breaks WezTerm's combined regex.
	if pat:gsub("\\.", ""):find("%(%f[^?]") then noncapturing = false end
end
check("L12 quick select patterns have no capture groups", noncapturing)
check("L13 a directory is an existing link target", util.exists(here), here)

-- An empty prefix would turn "and/or" or "10/19" into folder links; \B must guard the bare-slash start.
local dir_rule
for _, r in ipairs(config.hyperlink_rules) do
	if r.regex:sub(-4) == ")+/?" then dir_rule = r.regex end
end
check("L26 folder rule cannot start mid-word", dir_rule ~= nil and dir_rule:sub(1, 8) == "(?:\\B|~|", dir_rule)

-- TODO(e2e): the checks below use a fake window. Nothing proves yet, with real clicks, that Cmd+click
-- opens and a plain click copies, in a plain pane and in a mouse-capturing TUI (Claude Code), or that
-- a real Cmd press reports as SUPER from keyboard_modifiers(). Verified by hand on 2026-10-19 only.
-- Click behavior: Cmd is the mouse-reporting bypass key, so Cmd+click stays in WezTerm even over a TUI.
-- WezTerm strips that key before matching, so the plain-click binding tells Cmd+click from a click.
-- The bypass key itself is set in shortcuts.lua and checked by logic_test V10.
local function left_clicks(cfg)
	local bound = {}
	for _, b in ipairs(cfg.mouse_bindings or {}) do
		local ev = b.event.Up and "Up" or (b.event.Down and "Down")
		local spec = ev and b.event[ev]
		if spec and spec.button == "Left" and spec.streak == 1 then
			bound[ev .. ":" .. b.mods .. ":" .. tostring(b.mouse_reporting == true)] = b
		end
	end
	return bound
end
local bound = left_clicks(config)
local SIDE = platform.open_mod .. "|SHIFT"
check("L14 plain and platform-open clicks are bound", bound["Up:NONE:false"] ~= nil and bound["Up:" .. platform.open_mod .. ":false"] ~= nil)
check("L27 platform-open click Down is Nop so it never reaches a TUI", bound["Down:" .. platform.open_mod .. ":false"] ~= nil and bound["Down:" .. platform.open_mod .. ":false"].action == wezterm.action.Nop)
check("L28 TUI-captured clicks are not intercepted", bound["Down:NONE:true"] == nil and bound["Up:NONE:true"] == nil)
check("L30 focusing a pane does not forward the click", config.swallow_mouse_click_on_pane_focus == true)
check("L31 the side-pane chord is bound with a Nop Down, and bare Shift (the chord as a TUI sees it) is bound too",
	bound["Up:" .. SIDE .. ":false"] ~= nil and bound["Down:" .. SIDE .. ":false"].action == wezterm.action.Nop
	and bound["Up:SHIFT:false"] ~= nil and bound["Down:SHIFT:false"] ~= nil)

-- A fake window whose performed click reaches the open-uri handler for `uri`, as WezTerm does on a link.
-- `binding` is the Up binding WezTerm matched (the plain click by default), `mods` what the keyboard holds.
local function click(mods, uri, binding)
	local win = { copied = nil, toasts = 0 }
	function win:keyboard_modifiers() return mods end
	function win:copy_to_clipboard(text) self.copied = text end
	function win:toast_notification() self.toasts = self.toasts + 1 end
	function win:perform_action(_, target) self.result = handler(self, target, uri) end
	local matched = binding or bound["Up:NONE:false"]
	matched.action.callback(win, pane)
	return win
end

local before = #spawned
local w = click("NONE", "fileline:/tmp/link-demo/notes.txt:4:2")
check("L15 plain click copies the path without the fileline prefix", w.copied == "/tmp/link-demo/notes.txt:4:2", w.copied)
check("L16 plain click opens nothing and tells WezTerm it is handled", #spawned == before and w.result == false)
check("L17 plain click confirms with a toast", w.toasts == 1)
w = click("NONE", "https://example.com/docs")
check("L18 plain click copies a URL as is", w.copied == "https://example.com/docs", w.copied)

w = click(platform.open_mod, "https://example.com/docs")
check("L19 platform-open click leaves a URL to WezTerm's browser opener", w.copied == nil and w.result == nil)
w = click(platform.open_mod, "fileline:" .. here .. "/wezterm.lua:7")
check("L20 platform-open click on a file opens the editor, no copy", w.copied == nil and w.result == false and #spawned == before + 1)
local cmd = spawned[#spawned]
check("L21 editor is VS Code or the system opener, never the Cursor agent shim", not table.concat(cmd, " "):find("cursor"), table.concat(cmd, " "))
check("L22 file:line goes to --goto", table.concat(cmd, " "):find("%-%-goto .*wezterm.lua:7") ~= nil, table.concat(cmd, " "))
w = click(platform.open_mod, "fileline:" .. here)
check("L23 platform-open click on a folder opens it without --goto", w.result == false and #spawned == before + 2 and not table.concat(spawned[#spawned], " "):find("goto"))
w = click(platform.open_mod, "fileline:/no/such/dir")
check("L24 platform-open click on a missing path opens nothing", w.result == false and #spawned == before + 2)
w = click("ALT|" .. platform.open_mod, "fileline:" .. here .. "/wezterm.lua")
check("L25 platform-open modifier with another modifier still opens", w.copied == nil and #spawned == before + 3)

-- Side pane: the chord hands the clicked text, unresolved, to the frontend's side_open along with
-- fresh's path; a frontend without one, or no fresh, falls back to the ordinary open.
local real_find_bin = util.find_bin
util.find_bin = function() return "/opt/homebrew/bin/fresh" end
w = click(SIDE, "fileline:" .. here .. "/wezterm.lua:7", bound["Up:" .. SIDE .. ":false"])
check("L32 without a side_open the chord opens like the platform-open click", w.result == false and #spawned == before + 4
	and table.concat(spawned[#spawned], " "):find("%-%-goto") ~= nil)

local side_calls, side_config = {}, {}
links.apply(side_config, { side_open = function(_, _, editor, target) side_calls[#side_calls + 1] = { editor, target } end })
local side = left_clicks(side_config)
w = click(SIDE, "fileline:src/a.ts:42:7", side["Up:" .. SIDE .. ":false"])
check("L33 the chord sends the raw text and fresh to side_open, spawns nothing and is handled",
	#side_calls == 1 and side_calls[1][1] == "/opt/homebrew/bin/fresh" and side_calls[1][2] == "src/a.ts:42:7"
	and #spawned == before + 4 and w.result == false and w.copied == nil, side_calls[1] and side_calls[1][2])
w = click("SHIFT|" .. platform.open_mod, "fileline:src/a.ts", side["Up:SHIFT:false"])
check("L34 the chord stripped to Shift by a mouse-capturing TUI still goes to the side pane",
	#side_calls == 2 and side_calls[2][2] == "src/a.ts", #side_calls)
w = click("SHIFT", "fileline:" .. here .. "/wezterm.lua", side["Up:SHIFT:false"])
check("L35 a bare Shift click opens the editor as WezTerm's own binding does", #side_calls == 2 and #spawned == before + 5)
w = click(SIDE, "https://example.com/docs", side["Up:" .. SIDE .. ":false"])
check("L36 the chord on a URL is left to WezTerm's browser opener", #side_calls == 2 and w.result == nil)
util.find_bin = function() return nil end
w = click(SIDE, "fileline:" .. here .. "/wezterm.lua", side["Up:" .. SIDE .. ":false"])
check("L37 without fresh the chord opens like the platform-open click", #side_calls == 2 and #spawned == before + 6 and w.result == false)
util.find_bin = real_find_bin
local performed = {}
local down = { keyboard_modifiers = function() return "SHIFT" end, perform_action = function(_, action) performed[#performed + 1] = wezterm.to_string(action) end }
side["Down:SHIFT:false"].action.callback(down, pane)
down.keyboard_modifiers = function() return SIDE end
side["Down:SHIFT:false"].action.callback(down, pane)
check("L38 Shift Down extends the selection only without the open key", #performed == 1 and performed[1]:find("ExtendSelectionToMouseCursor") ~= nil, performed[1])

io.stderr:write(string.format("LINKS TEST: %d passed, %d failed\n", passed, #failures))
for _, f in ipairs(failures) do io.stderr:write("  FAIL " .. f .. "\n") end
return wezterm.config_builder()
