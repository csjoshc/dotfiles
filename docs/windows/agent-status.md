# Windows agent status (parity doc)

**Summary:** Notifications route through WSL when using the tmux backend. Details on banner delivery and idle window rules for native fallbacks. See [agent status](./../agent-status.md).

## Notification routing

- **tmux backend:** routes status through `wsl/notify.sh` using OSC 777 banners. Priority, focus clearing, and backend differences are in `PARITY.md`.
- **native fallback:** sends each macOS notification once when the window is unfocused and age is under 30 seconds. Removes a kind from its `NOTIFY` table to mute that kind — applies only to native fallback.

## Idle window behavior

In native fallback mode on Windows, the 30-minute idle window rule counts PowerShell and cmd panes with no child processes as idle. This differs from Mac behavior where other process categories count differently.

## Agent click and select parity

Click, select, and drag behavior matches Mac: Cmd+click opens URLs or VS Code files; double/triple click copies word/line. Mouse capture by full-screen apps (e.g., Claude Code fullscreen) still uses Cmd as the bypass key on Windows too. Shift is not a bypass key on either platform.

---

*See also: [agent status](./../agent-status.md) · [windows setup](./setup.md)*
