-- Test-only config: the production wezterm.lua, with WEZTERM_MUX_SOCKET (set by stress.py) keeping the
-- mux socket in a private dir.
-- Unlike tests/resize/sandbox.lua it keeps the production startup path (gui-startup), because
-- that is what the lifecycle tests exercise. Never used outside tests.
local wezterm = require("wezterm")
local dir = assert(os.getenv("SANDBOX_DIR"), "SANDBOX_DIR not set")

local prod = wezterm.config_file:gsub("/tests/lifecycle/[^/]*$", "/wezterm.lua")
package.path = prod:gsub("/[^/]*$", "") .. "/lib/?.lua;" .. package.path
local config = dofile(prod)

assert(os.getenv("WEZTERM_MUX_SOCKET"), "WEZTERM_MUX_SOCKET not set: would use your real mux server")
-- A sandbox window left behind by a killed run must close without a click (reap.sh, Cmd+Q).
config.window_close_confirmation = "NeverPrompt"
return config
