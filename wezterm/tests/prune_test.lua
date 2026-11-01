-- Checks lib/prune.lua: which mux panes are killed on attach. Run via tests/run.sh, or:
--   wezterm --config-file tests/prune_test.lua show-keys 2>&1 | grep -E "PRUNE TEST|FAIL"
local wezterm = require("wezterm")
local here = wezterm.config_file:gsub("\\", "/"):gsub("/tests/[^/]*$", "")
package.path = here .. "/lib/?.lua;" .. package.path
local prune = require("prune")

local passed, failures = 0, {}
local function check(name, ok, detail)
	if ok then passed = passed + 1 else failures[#failures + 1] = name .. (detail and (": " .. tostring(detail)) or "") end
end

local HOME = "/Users/me"
local function e(win, pane, cwd, tty) return { window_id = win, tab_id = win, pane_id = pane, cwd = "file://" .. cwd, tty_name = tty or ("/dev/ttys" .. pane) } end
local busy_ttys = {}
local function idle(tty) return not busy_ttys[tty] end
local function ids(list) table.sort(list); return table.concat(list, ",") end

local work = e(0, 0, "/Users/me/proj")
check("P1 idle tab killed, busy tab kept",
	ids(prune.prunable({ work, e(1, 1, "/Users/me/"), e(1, 2, "/Users/me") }, HOME, idle)) == "1,2")
check("P2 shell in another dir is not idle", ids(prune.prunable({ work, e(1, 1, "/Users/me/proj") }, HOME, idle)) == "")
busy_ttys["/dev/ttys1"] = true
check("P3 a running command (or a pane that is not a shell) keeps its tab", ids(prune.prunable({ work, e(1, 1, "/Users/me/") }, HOME, idle)) == "")
busy_ttys["/dev/ttys1"] = nil
check("P4 one busy pane saves the whole tab",
	ids(prune.prunable({ work, e(1, 1, "/Users/me/"), e(1, 2, "/Users/me/proj") }, HOME, idle)) == "")
check("P5 all idle: first tab stays",
	ids(prune.prunable({ e(1, 1, "/Users/me/"), e(2, 2, "/Users/me/") }, HOME, idle)) == "2")
check("P6 lone idle tab stays", ids(prune.prunable({ e(1, 1, "/Users/me/") }, HOME, idle)) == "")
check("P7 pane without a tty is not idle", ids(prune.prunable({ work, { window_id = 1, tab_id = 1, pane_id = 1, cwd = "file:///Users/me/" } }, HOME, idle)) == "")
check("P8 unknown process count is not idle",
	ids(prune.prunable({ work, e(1, 1, "/Users/me/") }, HOME, function() return false end)) == "")

io.stderr:write(string.format("PRUNE TEST: %d passed, %d failed\n", passed, #failures))
for _, f in ipairs(failures) do io.stderr:write("  FAIL " .. f .. "\n") end
return wezterm.config_builder()
