-- rex/init.lua against a fake `rex` table: what each action asks Rex and the helper for.
-- Run by tests/terminal/rex_test.py as `lua rex_init_test.lua <init.lua>`; prints "ok <count>".
local TERMINAL = "com.superlogical.terminal"
local binds, actions = {}, {}
local world -- reset per case: panes, helper answers and the calls an action made

local function reset()
	world = {
		windows = {
			{ window_id = "w1", label = "one", blocks = { "a", "b" } },
			{ window_id = "w2", label = "two", blocks = { "c" } },
		},
		process = { foreground = { pid = 42, cwd = "/work" }, home = "/home/me" },
		size = { columns = 320, rows = 48 },
		status = {},
		helper = {},
		calls = {},
		splits = 0,
	}
end

local function record(...)
	world.calls[#world.calls + 1] = table.concat({ ... }, " ")
end

local function run_helper(argv, opts)
	local mode = argv[4]
	record("helper", table.concat(argv, " ", 4), opts and opts.stdin or "")
	local answer = world.helper[mode]
	if type(answer) == "table" and answer[1] ~= nil then
		answer = table.remove(answer, 1)
	end
	if answer == nil then
		return { ok = false, stderr = "rex: no answer for " .. mode .. "\n" }
	end
	return { ok = true, stdout = answer }
end

local fake = {
	bind = function(key, action, args)
		binds[key] = { action = action, args = args }
	end,
	action = function(spec)
		actions[spec.name] = spec
	end,
	json = {
		encode = function(value)
			return "json:" .. tostring(value.lease or value)
		end,
		decode = function(value)
			return value
		end,
	},
	layout = {
		block = function(spec)
			return spec
		end,
	},
	client = {
		queue = function(name, args)
			record("queue", name, args and (args.name or args.mode or args.path or args.session_id) or "")
		end,
	},
	session = {
		view = function()
			local windows = {}
			for i, window in ipairs(world.windows) do
				local blocks = {}
				for j, id in ipairs(window.blocks) do
					blocks[j] = { block_id = id, creator_name = TERMINAL }
				end
				windows[i] = { window_id = window.window_id, label = window.label, layers = { { blocks = blocks } } }
			end
			return { windows = windows }
		end,
		new_split = function(args)
			world.splits = world.splits + 1
			if world.fail_split == world.splits then
				return nil, "no room"
			end
			local options = args.layout.options
			record("split", args.anchor_id, args.direction, tostring(args.ratio), tostring(args.focus), tostring(options.cwd), tostring(options.command))
			return { block_ids = { "new" .. world.splits } }
		end,
		set_window_label = function(args)
			for _, window in ipairs(world.windows) do
				if window.window_id == args.window_id then
					window.label = args.label
				end
			end
			return {}
		end,
		focus_block = function(args)
			record("focus", args.block_id)
			return {}
		end,
		new_layer = function(args)
			record("layer", tostring(args.window_id), tostring(args.focus), table.concat(args.layout.options.command, " "))
			return { block_ids = { "popup" } }
		end,
	},
	block = {
		call = function(_, method, args)
			if method == "process" then
				if world.reviewing and world.reviewing[args.block_id] then
					return { foreground = { name = "herdr-reviewr", pid = 7 } }
				end
				if world.prompt and world.prompt[args.block_id] then
					return { foreground = { name = "zsh", pid = 8 }, ancestors = { { name = "login" } } }
				end
				if world.wrapped and world.wrapped[args.block_id] then
					return { foreground = { name = "bash", pid = 9 }, ancestors = { { name = "zsh" }, { name = "login" } } }
				end
				return world.foreground and { foreground = world.foreground() } or world.process
			elseif method == "size" then
				return world.size
			elseif method == "program_status" then
				return { records = world.status[args.block_id] or {} }
			elseif method == "format" then
				return world.whole and { content = "whole" } or { content = "first,", id = 7 }
			elseif method == "blob_read" then
				return args.offset == 6 and { data = "second", eof = true } or { data = "", eof = true }
			elseif method == "modes" then
				return { screen = world.screen or "primary" }
			end
			if world.on_write then
				world.on_write(args)
			end
			record(method, args.block_id, (args.data:gsub("%c", function(c)
				return c == "\127" and "^?" or "^" .. string.char(c:byte() + 64)
			end)))
			return {}
		end,
	},
	call = function(method, args)
		if method == "session.list" then
			return { sessions = world.sessions }
		end
		record(method, args.block_id or args.session_id, args.event and (args.event.type .. ":" .. args.event.payload.text) or args.window_id or "")
		if world.on_call then
			world.on_call(method, args)
		end
		if method == "block.close" and world.gone then
			return nil, "block not found: " .. args.block_id
		end
		return {}
	end,
}
fake.exec = setmetatable({
	start = function(argv, opts)
		if argv[2] == "do" then
			record("watch", table.concat(argv, "|"), tostring(opts.detach), tostring(opts.stdout), tostring(opts.stderr), "REX_AUTOSTART=" .. opts.env.REX_AUTOSTART)
			return {}
		end
		record("start", argv[4], argv[5])
		return {}
	end,
}, {
	__call = function(_, argv, opts)
		if argv[1] == "realpath" then
			return { ok = true, stdout = "/repo/rex/init.lua\n" }
		elseif argv[1] == "uname" then
			-- Darwin/Linux from `uname -s`, the WSL marker from `uname -r`.
			return { ok = true, stdout = (argv[2] == "-r" and world.kernel) or world.uname or "Darwin\n" }
		elseif argv[1] == "pbpaste" then
			return { ok = true, stdout = "clip" }
		elseif argv[1] == "sh" then
			-- The watcher's starter asks who loaded the file: executable, command line, user id.
			return { ok = world.loader ~= nil, stdout = world.loader or "" }
		elseif argv[1] == "pkill" then
			record(table.concat(argv, " "))
			return { ok = false, code = 1 }
		end
		return run_helper(argv, opts)
	end,
})

reset()
-- init.lua reads the global Rex gives every config file.
-- selene: allow(global_usage)
_G.rex = fake
dofile(arg[1])

local count = 0
local function case(name, body)
	reset()
	local ok, failure = pcall(body)
	if not ok then
		io.stderr:write(name .. ": " .. tostring(failure) .. "\n" .. table.concat(world.calls, "\n") .. "\n")
		os.exit(1)
	end
	count = count + 1
end

local function run(name, block, args)
	return actions[name].run({ session_id = "s", block_id = block or "a", client_id = "client" }, args or {})
end

local function same(expected)
	local got = table.concat(world.calls, "\n")
	assert(got == table.concat(expected, "\n"), "calls differ:\n" .. got)
end

local function fails(message, ...)
	local ok, failure = pcall(run, ...)
	assert(not ok and tostring(failure):find(message, 1, true), "expected failure '" .. message .. "', got " .. tostring(failure))
end

case("bindings", function()
	assert(binds["cmd+e"].action == "clone" and binds["cmd+e"].args.direction == "right")
	assert(binds["shift+cmd+e"].args.direction == "down")
	assert(binds["cmd+b"].action == "broadcast" and binds["cmd+v"].action == "paste")
	assert(binds["shift+cmd+b"].action == "pane.move_to_new_tab")
	assert(binds["cmd+k"] == nil, "Cmd+K stays Rex's session picker")
	local mirrored = 0
	for key, bound in pairs(binds) do
		assert(not key:match("^[%w_-]+/."), key .. " is in a key mode, which raises Rex's panel of the mode's keys")
		if type(bound.action) == "function" then
			mirrored = mirrored + 1
		else
			assert(actions[bound.action] or bound.action:find(".", 1, true), key .. " names no action")
		end
	end
	assert(mirrored == 142, "mirrored keys: " .. mirrored)
	-- macOS keeps these for itself.
	for _, key in ipairs({ "cmd+q", "cmd+h", "cmd+m", "cmd+tab", "cmd+space", "shift+cmd+3", "shift+cmd+4", "shift+cmd+5", "ctrl+cmd+q" }) do
		assert(binds[key] == nil, key .. " is a macOS shortcut")
	end
end)

case("clone starts the leased program and sweeps", function()
	world.helper.plan = { cwd = "/lease", command = "argv", receipt = { lease = "/lease" } }
	run("clone", "a", { direction = "right" })
	same({ "helper plan 42 ", "split a horizontal nil true /lease argv", "start --sweep /lease" })
end)

case("clone of a shell is a plain split with no sweep", function()
	world.helper.plan = { cwd = "/work" }
	run("clone", "a", { direction = "down" })
	same({ "helper plan 42 ", "split a vertical nil true /work nil" })
end)

case("a split that fails returns the lease", function()
	world.helper.plan = { cwd = "/lease", command = "argv", receipt = { lease = "/lease" } }
	world.helper.rollback = { returned = true }
	world.fail_split = 1
	fails("no room", "clone", "a", { direction = "right" })
	same({ "helper plan 42 ", "helper rollback json:/lease" })
end)

case("fan-out makes an even 4x2 grid and keeps focus", function()
	world.helper.plan = { cwd = "/work" }
	assert(run("fan_out") == nil, "a result may open a dialog")
	local splits = {}
	for _, call in ipairs(world.calls) do
		if call:find("^split") then
			splits[#splits + 1] = call:match("^split (%S+ %S+ %S+ %S+)")
		end
	end
	assert(table.concat(splits, "|") == "a horizontal 0.25 false|new1 horizontal " .. tostring(1 / 3) .. " false|new2 horizontal 0.5 false|"
		.. "a vertical 0.5 false|new1 vertical 0.5 false|new2 vertical 0.5 false|new3 vertical 0.5 false", table.concat(splits, "|"))
end)

-- Rex shows an action's error as a large dialog, so having nothing to do is not one.
case("fan-out leaves a pane with room for one alone", function()
	world.size = { columns = 80, rows = 24 }
	run("fan_out")
	same({})
end)

case("fan-out keeps what launched when a cell fails", function()
	world.helper.plan = { cwd = "/lease", command = "argv", receipt = { lease = "/lease" } }
	world.helper.rollback = { returned = true }
	world.fail_split = 2
	fails("created panes retained", "fan_out")
	assert(world.calls[#world.calls] == "start --sweep /lease")
end)

case("close asks an agent to exit first", function()
	world.helper.agent = { exit = "/exit", start = "t0" }
	world.helper["wait-exit"] = { { exited = false }, { exited = false }, { exited = true } }
	run("close_pane")
	same({ "helper agent 42 ", "write a ^C", "helper wait-exit 42 t0 0.3 ", "write a /exit", "helper wait-exit 42 t0 0.2 ",
		"write a ^M", "helper wait-exit 42 t0 5 ", "block.close a " })
end)

case("close types no exit text into a pane the agent no longer holds", function()
	world.helper.agent = { exit = "/exit", start = "t0" }
	world.helper["wait-exit"] = { exited = false }
	local calls = 0
	world.foreground = function()
		calls = calls + 1
		return { pid = calls == 1 and 42 or 99 }
	end
	run("close_pane")
	same({ "helper agent 42 ", "write a ^C", "helper wait-exit 42 t0 0.3 ", "block.close a " })
end)

case("close sends no exit text once Ctrl+C ended the agent", function()
	world.helper.agent = { exit = "/quit", start = "t0" }
	world.helper["wait-exit"] = { exited = true }
	run("close_pane")
	same({ "helper agent 42 ", "write a ^C", "helper wait-exit 42 t0 0.3 ", "block.close a " })
end)

case("a pane that closed itself when its agent went is not an error", function()
	world.helper.agent = { exit = "/exit", start = "t0" }
	world.helper["wait-exit"] = { exited = true }
	world.gone = true
	world.windows[1].blocks = { "b" }
	run("close_pane", "a")
	same({ "helper agent 42 ", "write a ^C", "helper wait-exit 42 t0 0.3 ", "block.close a " })
end)

case("closing a session's last pane ends the session", function()
	world.helper.agent = { start = "t0" }
	world.windows = {}
	run("close_pane", "a")
	same({ "helper agent 42 ", "block.close a ", "session.destroy s " })
end)

-- Tabs t1..t4 hold one pane each; a close removes the tab that held the pane or the window.
local function tabs(total)
	world.windows = {}
	for i = 1, total do
		world.windows[i] = { window_id = "t" .. i, blocks = { "p" .. i } }
	end
	world.helper.agent = { start = "t0" }
	world.on_call = function(_, args)
		for i, window in ipairs(world.windows) do
			if window.window_id == args.window_id then
				table.remove(world.windows, i)
				return
			end
			for j, id in ipairs(window.blocks) do
				if id == args.block_id then
					table.remove(window.blocks, j)
					if #window.blocks == 0 then
						table.remove(world.windows, i)
					end
					return
				end
			end
		end
	end
end

case("closing a tab's last pane leaves the tab that took its place active, the last one at the end", function()
	tabs(4)
	run("close_pane", "p2")
	same({ "helper agent 42 ", "block.close p2 ", "session.focus_window s t3" })
	reset()
	tabs(4)
	run("close_pane", "p4")
	same({ "helper agent 42 ", "block.close p4 ", "session.focus_window s t3" })
	reset()
	tabs(4)
	run("close_pane", "p1")
	same({ "helper agent 42 ", "block.close p1 ", "session.focus_window s t2" })
	world.on_call = nil
end)

case("a pane that closes with its agent still leaves the tab in its place active", function()
	tabs(4)
	world.helper.agent = { exit = "/exit", start = "t0" }
	world.helper["wait-exit"] = { exited = true }
	world.gone = true
	world.on_write = function()
		table.remove(world.windows, 2)
	end
	run("close_pane", "p2")
	same({ "helper agent 42 ", "write p2 ^C", "helper wait-exit 42 t0 0.3 ", "block.close p2 ", "session.focus_window s t3" })
	world.on_call, world.on_write = nil, nil
end)

case("closing a pane that leaves its tab open does not move the active tab", function()
	tabs(3)
	world.windows[2].blocks = { "p2", "extra" }
	run("close_pane", "p2")
	same({ "helper agent 42 ", "block.close p2 " })
	world.on_call = nil
end)

case("close tab closes the window and keeps the position", function()
	tabs(3)
	assert(binds["shift+cmd+w"].action == "close_tab")
	run("close_tab", "p2")
	same({ "session.close_window s t2", "session.focus_window s t3" })
	world.on_call = nil
end)

case("Cmd+N makes a session and Cmd+Shift+N moves the pane to a new window", function()
	assert(binds["cmd+n"].action == "session.new")
	assert(binds["shift+cmd+n"].action == "pane_to_window")
end)

case("closing a session's last pane shows the session that moves into its place, or the last", function()
	for order, shown in pairs({ ["s,x,y"] = "x", ["x,s,y"] = "y", ["x,y,s"] = "y" }) do
		reset()
		world.sessions = {}
		for id in order:gmatch("[^,]+") do
			world.sessions[#world.sessions + 1] = { session_id = id }
		end
		world.helper.agent = { start = "t0" }
		world.windows = {}
		run("close_pane", "a")
		same({ "helper agent 42 ", "block.close a ", "session.destroy s ", "queue session.select " .. shown })
	end
	reset()
	world.sessions = { { session_id = "s" } }
	world.helper.agent = { start = "t0" }
	world.windows = {}
	run("close_pane", "a")
	same({ "helper agent 42 ", "block.close a ", "session.destroy s " })
end)

case("a close Rex refuses for a pane that is still there is an error", function()
	world.helper.agent = { start = "t0" }
	world.gone = true
	fails("block not found", "close_pane", "a")
end)

case("close of anything else, or an unreadable pane, is immediate", function()
	world.helper.agent = { start = "t0" }
	run("close_pane")
	same({ "helper agent 42 ", "block.close a " })
	reset()
	world.process = {}
	run("close_pane")
	same({ "block.close a " })
end)

case("scrollback joins a history that arrives in parts", function()
	world.helper.scrollback = { path = "/work/.agent-local/handoff/x.txt" }
	run("save_scrollback")
	same({ "helper scrollback /work first,second" })
	reset()
	world.helper.scrollback = { path = "x" }
	world.whole = true
	run("save_scrollback")
	same({ "helper scrollback /work whole" })
end)

case("scrollback of a full-screen program names it, since its history is one page", function()
	world.helper.scrollback = { path = "x" }
	world.whole = true
	world.screen = "alternate"
	run("save_scrollback")
	same({ "helper scrollback /work 42 whole" })
end)

case("appearance follows the shared state", function()
	world.helper.appearance = { mode = "light" }
	run("toggle_appearance")
	same({ "helper appearance ", "queue client.appearance.switch_mode light" })
end)

case("theme import queues both files from the checkout", function()
	run("import_themes")
	same({ "queue client.theme.import /repo/rex/themes/catppuccin-latte", "queue client.theme.import /repo/rex/themes/catppuccin-mocha" })
end)

case("jump prefers waiting over failed over done, in any tab but its own pane", function()
	world.status = { a = { { state = "blocked" } }, b = { { state = "done" } }, c = { { state = "working" }, { state = "error" } } }
	run("jump_agent", "a")
	same({ "focus c" })
	reset()
	world.status = { b = { { state = "idle" } } }
	run("jump_agent", "a")
	same({})
end)

case("a record left in a pane that is back at its prompt is no agent, one under a wrapper script is", function()
	world.windows = { { window_id = "w1", blocks = { "a", "b", "c", "d" } } }
	world.status = { b = { { state = "blocked" } }, c = { { state = "done" } }, d = { { state = "done" } } }
	world.prompt = { b = true, c = true }
	world.wrapped = { d = true }
	run("jump_agent", "a")
	run("previous_agent", "a")
	same({ "focus d", "focus d" })
	world.prompt, world.wrapped = nil, nil
end)

case("clear, the shortcut list and the pane pickers have keys", function()
	assert(binds["ctrl+cmd+k"].action == TERMINAL .. ".clear")
	assert(binds["cmd+/"].action == "shortcut_help")
	assert(binds["cmd+j"].action == "pick_pane" and binds["shift+cmd+j"].action == "swap_pane")
end)

-- What a popup's pane runs: the tooling interpreter by name, since the server's python3 is 3.9.
local POPUP = os.getenv("HOME") .. "/.local/bin/python3.12 -B /repo/wsl/rex_commands.py "

case("the shortcut list opens in a focused floating pane and is told where focus was", function()
	assert(run("shortcut_help", "a") == nil, "a result may open a dialog")
	same({ "layer nil true " .. POPUP .. "shortcuts s a client" })
end)

case("a pane picker floats over the pane's own tab and names the pane it was opened from", function()
	run("pick_pane", "b")
	run("swap_pane", "a")
	same({ "layer w1 true " .. POPUP .. "pick-pane s b jump", "layer w1 true " .. POPUP .. "pick-pane s a swap" })
end)

case("a pane picker in a tab with one pane does nothing", function()
	run("pick_pane", "c")
	run("swap_pane", "c")
	same({})
end)

case("the path list floats over the pane's own tab and names the pane to read", function()
	assert(binds["shift+cmd+o"].action == "open_path")
	assert(run("open_path", "c") == nil, "a result may open a dialog")
	same({ "layer w2 true " .. POPUP .. "open-path s c" })
end)

-- Panes a..e in two tabs; a, c and d hold a status record, so they are the agents, in that order.
local function agents()
	world.windows = { { window_id = "w1", blocks = { "a", "b", "c" } }, { window_id = "w2", blocks = { "d", "e" } } }
	world.status = { a = { { state = "idle" } }, c = { { state = "working" } }, d = { { state = "blocked" }, { state = "done" } } }
end

case("previous agent walks the panes with a status record backwards, across tabs, and wraps", function()
	-- Up and down walk the tabs, which sit in a column beside the panes; the agent jumps have no key.
	assert(binds["cmd+up"].action == "client.tab.previous" and binds["cmd+down"].action == "client.tab.next")
	for chord, bound in pairs(binds) do
		assert(bound.action ~= "previous_agent" and bound.action ~= "jump_agent", chord)
	end
	agents()
	run("previous_agent", "d")
	run("previous_agent", "c")
	run("previous_agent", "a")
	same({ "focus c", "focus a", "focus d" })
end)

case("previous agent from a pane that is no agent goes to the last one before it, else the last of all", function()
	agents()
	run("previous_agent", "b")
	run("previous_agent", "e")
	world.status.a = nil
	run("previous_agent", "b")
	same({ "focus a", "focus d", "focus d" })
end)

case("previous agent with no other agent does nothing", function()
	world.status = { a = { { state = "working" } } }
	assert(run("previous_agent", "a") == nil, "a result may open a dialog")
	world.status = {}
	run("previous_agent", "b")
	same({})
end)

case("the workspace list is in the palette only and is told which client asked", function()
	for key, bound in pairs(binds) do
		assert(bound.action ~= "workspace", key .. " is bound to the workspace list")
	end
	assert(actions.workspace.title == "Switch Project Workspace")
	run("workspace", "b")
	same({ "layer nil true " .. POPUP .. "workspace s b client" })
end)

case("review opens reviewr on the worktree beside the pane", function()
	world.helper.review = { cwd = "/repo", command = "reviewr-argv" }
	run("review", "a")
	same({ "helper review /work ", "split a horizontal nil true /repo reviewr-argv" })
end)

case("review pressed again closes the tab's review panes and opens nothing", function()
	world.reviewing = { b = true }
	run("review", "a")
	same({ "block.close b " })
end)

case("review outside a git worktree does nothing", function()
	world.helper.review = {}
	run("review", "a")
	same({ "helper review /work " })
end)

case("quick copy and open URL open the picker on the pressed pane", function()
	run("quick_copy", "b")
	run("open_url", "a")
	assert(binds["ctrl+shift+space"].action == "quick_copy" and binds["shift+pageup"].action == "client.scroll.page_up")
	assert(#world.calls == 2 and world.calls[1]:find("quick%-select s b copy") and world.calls[2]:find("quick%-select s a url"), world.calls[1])
end)

case("broadcast in a tab with one pane does nothing", function()
	run("broadcast", "c")
	assert(world.windows[2].label == "two")
	same({})
end)

-- A key bound to a function: what Rex calls when it is pressed in `block`; false leaves it to the pane.
local function press(key, block, session)
	return binds[key].action({ session_id = session or "s", block_id = block, client_id = "client" }, {})
end

case("with broadcast off a typing key is left to the pane, and a key this file gave a meaning still sends it", function()
	assert(press("x", "a") == false and press("enter", "a") == false and press("ctrl+c", "a") == false)
	assert(press("shift+enter", "a") == true and press("alt+backspace", "b") == true and press("cmd+backspace", "a") == true)
	run("paste", "a")
	same({ "write a ^[[13;2u", "write b ^[^?", "write a ^U", "queue pane.paste " })
end)

case("broadcast mirrors typing to the tab until it is turned off", function()
	run("broadcast", "a")
	assert(world.windows[1].label == "● BROADCAST · one")
	assert(press("x", "b") == true and press("ctrl+c", "a") == true and press("shift+1", "a") == true)
	run("paste", "a")
	run("broadcast", "a")
	assert(world.windows[1].label == "one" and press("x", "a") == false)
	same({ "write a x", "write b x", "write a ^C", "write b ^C", "write a !", "write b !",
		"block.event a paste:clip", "block.event b paste:clip" })
end)

case("a key typed in another tab ends the broadcast and is left to its pane", function()
	run("broadcast", "a")
	assert(press("x", "c") == false, "the key must fall through to the focused pane")
	assert(world.windows[1].label == "one" and press("x", "a") == false)
	same({})
end)

case("a key pressed in a session that is not broadcasting falls through", function()
	run("broadcast", "a")
	assert(press("x", "a", "other") == false and world.windows[1].label == "● BROADCAST · one")
	run("broadcast", "a")
	same({})
end)

case("a badge left by a reload is cleared by the next press, which starts nothing", function()
	world.windows[1].label = "● BROADCAST · one"
	run("broadcast", "a")
	assert(world.windows[1].label == "one" and press("x", "a") == false)
	same({})
end)

-- Loading the file again is what `rex config reload` does; `loader` is its parent process.
local function loaded_by(loader)
	world.loader = loader
	dofile(arg[1])
end
local REX = "/Apps/Rex Server.app/Contents/MacOS/rex"

case("a server's load replaces the watcher with one of its own", function()
	loaded_by(REX .. "\n" .. REX .. " server run --listen unix:///run/server.sock\n501\n")
	same({ "pkill -U 501 -f  do /.*/rex/watch\\.lua --all",
		"watch " .. REX .. "|do|/repo/rex/watch.lua|--all true false false REX_AUTOSTART=0" })
end)

case("a server started by bare name runs the app's copy of rex", function()
	loaded_by("rex\nrex server run\n501\n")
	assert(#world.calls == 2 and world.calls[2]:find("^watch /.*/Rex Server%.app/Contents/MacOS/rex|do|/repo/rex/watch%.lua|"), world.calls[2])
end)

case("a check, a trial run or an unreadable parent leaves the watcher alone", function()
	loaded_by(REX .. "\n" .. REX .. " config check /repo/rex/init.lua\n501\n")
	loaded_by(REX .. "\n" .. REX .. " -S unix:///run/server.sock do /repo/rex/init.lua --action clone\n501\n")
	-- A path that merely contains the word.
	loaded_by("/opt/rex server /rex\n/opt/rex server /rex config check\n501\n")
	loaded_by("")
	loaded_by(nil)
	same({})
end)

-- The same file is the server behind a remote client on Linux: the distro interpreter and the
-- installed CLI, not the Mac app's.
case("a Linux server runs the distro interpreter and finds the installed rex for the watcher", function()
	world.uname = "Linux\n"
	loaded_by("rex\nrex server run --listen unix:///run/server.sock\n501\n")
	local watched = "watch " .. os.getenv("HOME") .. "/.local/bin/rex|do|/repo/rex/watch.lua|--all"
	assert(#world.calls == 2 and world.calls[2]:find(watched, 1, true) == 1, world.calls[2])
	run("shortcut_help", "a")
	assert(world.calls[3]:find("/usr/bin/python3 %-B /repo/wsl/rex_commands%.py shortcuts s a client"), world.calls[3])
end)

-- The Windows client has no Cmd: the same file behind it moves the chords to Alt.
case("a WSL server gives the Windows client the Cmd chords on Alt", function()
	world.uname = "Linux\n"
	world.kernel = "5.15.153.1-microsoft-standard-WSL2\n"
	binds = {}
	dofile(arg[1])
	assert(binds["alt+e"].action == "clone" and binds["alt+e"].args.direction == "right")
	assert(binds["shift+alt+w"].action == "close_tab" and binds["alt+w"].action == "close_pane")
	assert(binds["ctrl+alt+k"].action == TERMINAL .. ".clear")
	assert(binds["alt+v"].action == "paste" and binds["alt+b"].action == "broadcast")
	assert(binds["alt+t"].action == "client.tab.new" and binds["alt+1"].action == "client.tab.goto")
	assert(binds["alt+d"].action == "pane.split" and binds["alt+shift+d"].args.direction == "down")
	assert(binds["alt+]"].action == "pane.focus_next" and binds["alt+["].action == "pane.focus_previous")
	assert(binds["alt+k"].action == "session.switch" and binds["alt+f"].action == "client.find.open")
	assert(binds["ctrl+alt+shift+left"].action == "pane.focus.left" and binds["ctrl+alt+shift+down"].action == "pane.focus.down")
	-- The Windows client has no new-tab action, so the break-out chord opens its tab picker.
	assert(binds["alt+shift+b"].action == "pane.move_to_tab")
	-- Alt is Cmd here, so the tab chords stay Alt and editing moves to Ctrl with it.
	assert(binds["alt+left"].action == "client.tab.previous" and binds["alt+right"].action == "client.tab.next")
	assert(press("ctrl+left", "a") == true and press("ctrl+backspace", "a") == true and press("alt+backspace", "a") == true)
	assert(world.calls[#world.calls - 2] == "write a ^[b" and world.calls[#world.calls - 1] == "write a ^[^?"
		and world.calls[#world.calls] == "write a ^U")
	for _, key in ipairs({ "cmd+e", "cmd+w", "cmd+v", "cmd+backspace" }) do
		assert(binds[key] == nil, key .. " would be Ctrl in the Windows client")
	end
	-- Ctrl stays the shell's: only the broadcast mirror holds it, and it passes the key through.
	assert(type(binds["ctrl+e"].action) == "function" and binds["ctrl+e"].action ~= "clone")
end)

print("ok " .. count)
