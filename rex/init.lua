--# selene: allow(undefined_variable)
-- Rex key bindings, migrated on 2026-11-11 from the native actions in wezterm/lib/shortcuts.lua.
-- Only chords that differ from Rex's defaults are bound here; the splits, pane focus, zoom,
-- word and line editing, new tab, find and Cmd+1-9 chords already match and stay Rex's own.
-- Cmd+K stays Rex's session picker. Linked to ~/.config/rex/init.lua (BOM.md).

-- iTerm2's stock Cmd+arrows switch tabs; Rex's defaults here are line start/end and split left/right.
rex.bind("cmd+left", "client.tab.previous")
rex.bind("cmd+right", "client.tab.next")
rex.bind("shift+cmd+left", "client.tab.move", { direction = "backward" })
rex.bind("shift+cmd+right", "client.tab.move", { direction = "forward" })
-- Rex's default closes the window here.
rex.bind("shift+cmd+w", "client.tab.close")

rex.bind("ctrl+cmd+left", "pane.resize", { direction = "left", amount = 5 })
rex.bind("ctrl+cmd+right", "pane.resize", { direction = "right", amount = 5 })
rex.bind("ctrl+cmd+up", "pane.resize", { direction = "up", amount = 3 })
rex.bind("ctrl+cmd+down", "pane.resize", { direction = "down", amount = 3 })

-- Rex's default splits along the longer side here.
rex.bind("cmd+enter", "client.window.fullscreen.toggle")

rex.bind("alt+backspace", "pane.send_key", { key = "alt+backspace" })
