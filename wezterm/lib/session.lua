-- Session behavior: what survives closing a window, scrollback, and OS notification handling.
local wezterm = require("wezterm")
local platform = require("platform")

local M = {}

function M.apply(config)
	-- Agent status shows in the tab title instead (see agent_status.lua).
	config.notification_handling = "NeverShow"
	config.window_close_confirmation = "AlwaysPrompt"
	config.skip_close_confirmation_for_processes_named = {}

	-- Panes live in a background mux server, like iTerm2's job server. Closing a mux window detaches
	-- without prompting upstream; processes survive and reopening reattaches. Pane/tab shortcuts
	-- still end their processes immediately. The GUI starts the server on demand.
	if not platform.is_windows then
		-- WEZTERM_MUX_SOCKET moves the server's socket; the lifecycle tests use it to stay off your real one.
		config.unix_domains = { { name = "unix", socket_path = os.getenv("WEZTERM_MUX_SOCKET") } }
		-- Not `connect unix`: that startup path adds a fresh tab on every reopen. Attach ourselves and
		-- spawn a window only when the server has none, so tabs never pile up. A failed attach falls
		-- back to a local window rather than leaving you with no terminal.
		wezterm.on("gui-startup", function(cmd)
			local ok, err = pcall(function()
				local domain = wezterm.mux.get_domain("unix")
				wezterm.mux.set_default_domain(domain)
				domain:attach()
				if #wezterm.mux.all_windows() == 0 then
					wezterm.mux.spawn_window({ domain = { DomainName = "unix" } })
				end
			end)
			if not ok then
				wezterm.log_error("gui-startup: attach failed, opening a local window: " .. tostring(err))
				wezterm.mux.set_default_domain(wezterm.mux.get_domain("local"))
				wezterm.mux.spawn_window(cmd or {})
			elseif require("prune").after_attach then
				require("prune").after_attach()
			end
		end)
	end

	-- Windows opens the WSL login zsh domain; the local maintenance domain uses PowerShell.
	if platform.is_windows then
		config.default_prog = platform.shell_prog()
		require("wsl").configure(config)
	end

	-- Keep the app running after the last window closes, so reopening one reattaches instantly.
	-- Cmd+Q still quits.
	if platform.is_mac then
		config.quit_when_all_windows_are_closed = false
	end

	-- A reopen can create a fresh window before the old tabs attach, and the tabs are resized to it.
	-- At the 80x24 default that crushes split layouts, so open at the size you actually work in.
	config.initial_cols = 160
	config.initial_rows = 44

	-- Zoom once when first seen so a restored mux window is not tiny. Later ticks must not
	-- maximize again: that fights a drag. set_config_overrides is the other fight; do not
	-- bring window-level dimming back.
	if platform.is_mac then
		wezterm.on("update-status", function(window)
			local key = "zoomed_" .. window:window_id()
			if wezterm.GLOBAL[key] then return end
			wezterm.GLOBAL[key] = true
			window:maximize()
		end)
	end

	-- Default is 3500 lines, which agent output overruns quickly.
	config.scrollback_lines = 20000
end

return M
