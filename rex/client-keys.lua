--# selene: allow(undefined_variable)
-- The Windows Rex client's keymap. bootstrap.ps1 copies this to %APPDATA%\rex\init.lua.
-- The client asks its own Windows server for the keymap and ignores the one the WSL server serves,
-- so rex/init.lua never reaches it, and only actions the client provides can be bound here: a chord
-- bound to one it lacks (clone, fan_out, review, ...) is dead, and the client warns "unknown action"
-- when it loads this file. Those stay on the WSL
-- server, where rex/init.lua runs (PARITY.md, "Rex keys"). No Cmd exists on Windows, so every chord
-- rex/init.lua moves to Alt is Alt here too; three of its config actions have a client equivalent
-- (close pane, close tab, paste) and are bound to that instead.
rex.bind("alt+left", "client.tab.previous")
rex.bind("alt+right", "client.tab.next")
rex.bind("alt+up", "client.tab.previous")
rex.bind("alt+down", "client.tab.next")
rex.bind("alt+shift+left", "client.tab.move", { direction = "backward" })
rex.bind("alt+shift+right", "client.tab.move", { direction = "forward" })
rex.bind("alt+shift+l", "client.tab.rename")
for index = 1, 9 do
  rex.bind("alt+" .. index, "client.tab.goto", { index = index })
end
rex.bind("alt+t", "client.tab.new")
rex.bind("alt+shift+w", "client.tab.close")

rex.bind("alt+d", "pane.split", { direction = "right" })
rex.bind("alt+shift+d", "pane.split", { direction = "down" })
rex.bind("alt+[", "pane.focus_previous")
rex.bind("alt+]", "pane.focus_next")
-- WezTerm's Windows map: Ctrl+Alt+Shift, since Ctrl+Alt is the resize chord.
rex.bind("ctrl+alt+shift+left", "pane.focus.left")
rex.bind("ctrl+alt+shift+right", "pane.focus.right")
rex.bind("ctrl+alt+shift+up", "pane.focus.up")
rex.bind("ctrl+alt+shift+down", "pane.focus.down")
rex.bind("ctrl+alt+left", "pane.resize", { direction = "left", amount = 5 })
rex.bind("ctrl+alt+right", "pane.resize", { direction = "right", amount = 5 })
rex.bind("ctrl+alt+up", "pane.resize", { direction = "up", amount = 3 })
rex.bind("ctrl+alt+down", "pane.resize", { direction = "down", amount = 3 })
rex.bind("alt+shift+enter", "pane.zoom")
-- No Move Pane to New Tab in this client; the picker is the nearest action it provides.
rex.bind("alt+shift+b", "pane.move_to_tab")
rex.bind("alt+w", "pane.close")

rex.bind("alt+n", "session.new")
rex.bind("alt+k", "session.switch")
rex.bind("alt+shift+up", "session.previous")
rex.bind("alt+shift+down", "session.next")

rex.bind("alt+c", "pane.copy")
rex.bind("alt+v", "pane.paste")
rex.bind("alt+shift+a", "pane.select_all")
rex.bind("alt+f", "client.find.open")
rex.bind("alt+p", "pane.go_to")
rex.bind("alt+shift+p", "client.palette.toggle")
rex.bind("ctrl+alt+k", "com.superlogical.terminal.clear")

-- The scroll keys the other frontends have; Rex binds none by default.
rex.bind("shift+pageup", "client.scroll.page_up")
rex.bind("shift+pagedown", "client.scroll.page_down")

rex.bind("alt+enter", "client.window.fullscreen.toggle")
-- Opt+Backspace is delete word in the shell: forward it rather than leave it to Rex.
rex.bind("alt+backspace", "client.key.forward")
