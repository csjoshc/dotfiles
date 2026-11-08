-- Clickable output: file paths (with :line:col) open in the editor, owner/repo#123 opens the PR,
-- and Jira keys open the ticket. WezTerm's own URL rules stay first so they win on overlaps.
-- A plain click copies the link text; Cmd+click (Ctrl+click off the Mac) opens it; Cmd+Shift+click
-- hands a file to the frontend's `side_open` (fresh in a pane beside the clicked one) where it has one.
local wezterm = require("wezterm")
local platform = require("platform")
local util = require("util")
local act = wezterm.action

local M = {}

-- The GUI has a minimal PATH and none of the shell's $EDITOR, so probe the known install spots.
local function find_editor()
	return util.find_bin(platform.editor_candidates())
end

-- Jira lives at the Confluence site root. The GUI never sources work.env, so read the one
-- non-secret key straight from it; no base configured means no ticket rule.
local function jira_base()
	local f = io.open(platform.home .. "/.config/secrets/work.env", "r")
	if not f then
		return nil
	end
	local base
	for line in f:lines() do
		local url = line:match("^CONFLUENCE_URL=(.-)%s*$")
		if url and url ~= "" then
			base = url:gsub("^[\"']", ""):gsub("[\"']$", ""):gsub("/wiki/?$", ""):gsub("/$", "")
		end
	end
	f:close()
	return base
end

-- "src/a.ts:42:7" -> "src/a.ts", 42, 7. Line and column are optional. A Windows drive letter
-- ("C:\x") is not a line number, so the path must have a character before the colon run.
function M.parse_target(text)
	local path, line, col = text:match("^(.-[^:]):(%d+):(%d+)$")
	if not path then
		path, line = text:match("^(.-[^:]):(%d+)$")
	end
	return path or text, tonumber(line), tonumber(col)
end

local function is_absolute(path)
	return path:sub(1, 1) == "/" or path:match("^%a:[/\\]") ~= nil
end

local function absolute(path, cwd)
	if path:sub(1, 2) == "~/" then
		if require("wsl").is_path(cwd) then
			local ok, home = require("wsl").run({ "printenv", "HOME" })
			if ok then return home:gsub("%s+$", "") .. path:sub(2) end
		end
		return platform.home .. path:sub(2)
	elseif is_absolute(path) then
		return path
	end
	return (cwd or platform.home) .. "/" .. path:gsub("^%.[/\\]", "")
end

-- Shared by the click rules and quick select, so both see the same things as one target.
-- Paths with a directory part (optional :line), or a bare name with :line.
local PATH_WITH_DIR = [[(?:~/|\./|\.\./|/)?(?:[\w.@+-]+/)+[\w.@+-]+\.[A-Za-z0-9]{1,8}(?::\d+(?::\d+)?)?]]
-- Directories have no extension, so they need a leading ~/, ./, ../ or / to be told apart from prose.
-- \B keeps the slash from starting mid-word ("and/or"); the regex crate has no lookbehind. Click-only.
local DIR_PATH = [[(?:\B|~|\.{1,2})(?:/[\w.@+-]+)+/?]]
local PATH_WITH_LINE = [[\b[\w.@+-]+\.[A-Za-z0-9]{1,8}:\d+(?::\d+)?\b]]
-- Windows output: a drive-rooted path with either slash, optional :line:col. Click-only, since
-- quick select's alternation would double-match the forward-slash form.
local WIN_PATH = [[\b[A-Za-z]:[\\/](?:[\w.@+ -]+[\\/])*[\w.@+-]+(?:\.[A-Za-z0-9]{1,8})?(?::\d+(?::\d+)?)?]]
-- Also matches look-alikes such as UTF-8 and SHA-256; a rule cannot tell them from tickets.
local JIRA_KEY = [[\b[A-Z][A-Z0-9]{1,9}-\d+\b]]

-- options.side_open(window, pane, editor, target) opens the clicked text in `editor` beside the pane;
-- a frontend that cannot leaves it nil and Cmd+Shift+click opens like Cmd+click.
function M.apply(config, options)
	local side_open = options and options.side_open
	local rules = wezterm.default_hyperlink_rules()
	table.insert(rules, { regex = PATH_WITH_DIR, format = "fileline:$0" })
	table.insert(rules, { regex = PATH_WITH_LINE, format = "fileline:$0" })
	table.insert(rules, { regex = DIR_PATH, format = "fileline:$0" })
	if platform.is_windows then
		table.insert(rules, { regex = WIN_PATH, format = "fileline:$0" })
	end
	-- Only the explicit owner/repo#N form: a bare #N has no repo to point at.
	table.insert(rules, { regex = [[\b([\w.-]+/[\w.-]+)#(\d+)\b]], format = "https://github.com/$1/pull/$2" })
	local base = jira_base()
	if base then
		table.insert(rules, { regex = JIRA_KEY, format = base .. "/browse/$0" })
	end
	config.hyperlink_rules = rules

	-- Quick select (Ctrl+Shift+Space) copies instead of opening. Patterns are
	-- joined into one alternation, so they must not have capture groups. WezTerm's own (hashes,
	-- URLs, UUIDs, ...) stay on.
	config.quick_select_patterns = {
		PATH_WITH_DIR,
		PATH_WITH_LINE,
		JIRA_KEY,
		[[\b[\w.-]+/[\w.-]+#\d+\b]],
	}

	-- The open-uri event is the only place a click exposes the link under the cursor, so the click
	-- bindings set these flags and the handler copies, or opens beside the pane, instead of opening.
	local copy_only, to_side = false, false
	local function complete(window, pane)
		window:perform_action(act.CompleteSelectionOrOpenLinkAtMouseCursor("ClipboardAndPrimarySelection"), pane)
	end
	local function holds_open_mod(window)
		return window:keyboard_modifiers():find(platform.open_mod) ~= nil
	end
	-- TUIs cannot report the open key, so it bypasses mouse reporting and the NONE binding checks
	-- for it. Pair its Down with its Up binding; swallow focus clicks rather than forwarding them.
	config.swallow_mouse_click_on_pane_focus = true
	config.mouse_bindings = {
		{
			event = { Up = { streak = 1, button = "Left" } },
			mods = "NONE",
			action = wezterm.action_callback(function(window, pane)
				copy_only = not holds_open_mod(window)
				complete(window, pane)
				copy_only = false
			end),
		},
		{
			event = { Up = { streak = 1, button = "Left" } },
			mods = platform.open_mod,
			action = act.CompleteSelectionOrOpenLinkAtMouseCursor("ClipboardAndPrimarySelection"),
		},
		{
			event = { Down = { streak = 1, button = "Left" } },
			mods = platform.open_mod,
			action = act.Nop,
		},
		{
			event = { Up = { streak = 1, button = "Left" } },
			mods = platform.open_mod .. "|SHIFT",
			action = wezterm.action_callback(function(window, pane)
				to_side = true
				complete(window, pane)
				to_side = false
			end),
		},
		{
			event = { Down = { streak = 1, button = "Left" } },
			mods = platform.open_mod .. "|SHIFT",
			action = act.Nop,
		},
		-- Over a mouse-capturing TUI (Herdr) WezTerm strips the open key before matching, so the
		-- side-pane chord arrives as a bare Shift click; without the key held these keep WezTerm's
		-- own Shift+click, which extends the selection and then completes or opens it.
		{
			event = { Up = { streak = 1, button = "Left" } },
			mods = "SHIFT",
			action = wezterm.action_callback(function(window, pane)
				to_side = holds_open_mod(window)
				complete(window, pane)
				to_side = false
			end),
		},
		{
			event = { Down = { streak = 1, button = "Left" } },
			mods = "SHIFT",
			action = wezterm.action_callback(function(window, pane)
				if not holds_open_mod(window) then
					window:perform_action(act.ExtendSelectionToMouseCursor("Cell"), pane)
				end
			end),
		},
	}

	wezterm.on("open-uri", function(window, pane, uri)
		if copy_only then
			window:copy_to_clipboard((uri:gsub("^fileline:", "")), "ClipboardAndPrimarySelection")
			window:toast_notification("WezTerm", "Copied link", nil, 1000)
			return false
		end
		local target = uri:match("^fileline:(.*)$")
		if not target then
			return nil -- not ours: let WezTerm open it
		end
		if to_side then
			-- The raw text goes across: under Herdr this pane's cwd is the client's, not the clicked
			-- pane's, so the frontend resolves relative paths against the pane it knows.
			local editor = util.find_bin(platform.bin_candidates("fresh"))
			if side_open and editor then
				side_open(window, pane, editor, target)
				return false
			end
			wezterm.log_info("links: no side pane here (" .. (editor and "frontend" or "fresh missing") .. "); opening normally")
		end
		local path, line, col = M.parse_target(target)
		path = absolute(path, util.pane_cwd(pane))
		-- Host:port look-alikes such as example.com:8080 match the path rule; drop those quietly.
		if not util.exists(path) then
			wezterm.log_info("links: no such file " .. path)
			return false
		end
		local editor = find_editor()
		if editor then
			local args = { editor }
			if require("wsl").is_path(path) then
				args[#args + 1] = "--remote"; args[#args + 1] = "wsl+" .. require("wsl").distribution
			end
			if line then args[#args + 1] = "--goto" end
			args[#args + 1] = path .. (line and (":" .. line .. (col and (":" .. col) or "")) or "")
			wezterm.background_child_process(args)
		else
			wezterm.background_child_process(platform.open_file_argv(require("wsl").native_path(path)))
		end
		return false
	end)
end

return M
