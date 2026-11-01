-- Test-only config: the production wezterm.lua on a private mux server, plus a hook that lets
-- the repro script resize the window, change the font size and toggle fullscreen (WezTerm has
-- no CLI for those). Never used outside tests.
local wezterm = require("wezterm")
local dir = assert(os.getenv("SANDBOX_DIR"), "SANDBOX_DIR not set")

local prod = wezterm.config_file:gsub("/tests/resize/[^/]*$", "/wezterm.lua")
package.path = prod:gsub("/[^/]*$", "") .. "/lib/?.lua;" .. package.path -- the lib/ beside the file under test
local config = dofile(prod)

-- A second GUI process shares the first one's server but has its own hook dir.
config.unix_domains = { { name = "unix", socket_path = os.getenv("SANDBOX_MUX_SOCK") or (dir .. "/mux.sock") } }
config.default_gui_startup_args = { "connect", "unix" }
-- A sandbox window left behind by a killed run must close without a click (reap.sh, Cmd+Q).
config.window_close_confirmation = "NeverPrompt"

-- One command per file write, consumed once. Written by repro.py:
--   size WIDTH HEIGHT   window inner size in pixels
--   font POINTS         font size override (cell size changes, window size does not)
--   fullscreen          toggle fullscreen
--   key KEY MODS        press a production key binding (e.g. "key d CMD|SHIFT") on the active pane
--   splitclose SECONDS  press the production Cmd+Shift+D binding, then close the new pane SECONDS later
--                       Uses the production Cmd+W binding without sending confirmation keys.
--                       A stale prompt must fail the check, not be silently answered.
wezterm.on("update-status", function(window)
	local f = io.open(dir .. "/cmd", "r")
	if not f then
		return
	end
	local line = f:read("*l")
	f:close()
	os.remove(dir .. "/cmd")
	local verb, a1, a2 = line:match("^(%S+)%s*(%S*)%s*(%S*)")  -- up to two arguments
	if verb == "size" then
		window:set_inner_size(tonumber(a1), tonumber(a2))
	elseif verb == "font" then
		local overrides = window:get_config_overrides() or {}
		overrides.font_size = tonumber(a1)
		window:set_config_overrides(overrides)
	elseif verb == "fullscreen" then
		window:toggle_fullscreen()
	elseif verb == "splitclose" then
		for _, k in ipairs(config.keys or {}) do
			if k.key == "d" and k.mods == "CMD|SHIFT" then
				window:perform_action(k.action, window:active_pane())
			end
		end
		-- Focus moves to the new pane, so the active pane is the one to close.
		wezterm.time.call_after(tonumber(a1) or 0, function()
			-- Use the production binding so a reintroduced prompt fails the layout test.
			for _, k in ipairs(config.keys or {}) do
				if k.key == "w" and k.mods == "CMD" then
					window:perform_action(k.action, window:active_pane())
				end
			end
		end)
	elseif verb == "key" then
		-- Bindings from our config, plus the WezTerm defaults we rely on and do not redefine.
		local defaults = { ["t CMD"] = wezterm.action.SpawnTab("CurrentPaneDomain") }
		local pressed = false
		for _, k in ipairs(config.keys or {}) do
			if k.key == a1 and k.mods == a2 then
				window:perform_action(k.action, window:active_pane())
				pressed = true
			end
		end
		if not pressed and defaults[a1 .. " " .. a2] then
			window:perform_action(defaults[a1 .. " " .. a2], window:active_pane())
		end
	end
end)

return config
