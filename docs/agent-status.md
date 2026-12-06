---
tags: [agent-status, notifications, wezterm]
---
# Agent status and interaction

Agent notifications flag the calling pane.
Click, drag and selection behavior lives in WezTerm.
Service-mode caveats are [below](#opencode-service-mode).

## Pane notifications

`wezterm-notify waiting|error|done` flags the caller's pane.
Color wiring and setup live in `BOM.md#agent-status-and-hooks`.
Which agent raises which flag is tracked in `PARITY.md#which-agents-flag`.

Hook keys come from `harness/managed.json`; see [hooks](./hooks.md#harness-hooks).
Check them with:

```sh
python3 harness/apply.py --check claude.notify   # see if hooks are installed
```

Other agents call the same notify script from their own hooks.

## WezTerm status backends

Native fallback uses `wezterm/lib/agent_status.lua`; it sends one macOS notification per event when the window is unfocused and the status is under 30 seconds old.

The tmux backend routes through `bin/notify-tmux.sh` using OSC 777 banners.
Priority, focus clearing, and backend differences are in `PARITY.md`.

Removing a kind from its `NOTIFY` table mutes that kind in native fallback only.

## macOS permission

Notification permission cannot be scripted.
Grant it once by hand: allow WezTerm notifications in System Settings > Notifications, add WezTerm to active Focus allowances, and promote the provisional grant in Notification Center to get banners.
Why each step is needed lives in `wezterm/docs/api-gotchas.md#notifications-on-macos`.

## Agent click and select behavior

OMP runs with `tui.mouse=false`; WezTerm handles every click in its pane.

- Click on a link, path, or folder copies the text and shows "Copied link" toast.
- Cmd+click opens URLs in the browser; files or folders open in VS Code.
- Under Herdr, Cmd+Shift+click opens a file in `fresh` beside the focused pane, started in that pane's worktree (see `PARITY.md`, Side-pane file open).
- Click and drag is WezTerm-native selection; double or triple click copies word or line with a toast.

In apps that capture the mouse (e.g., Claude Code fullscreen), the app owns click.
Cmd+click still bypasses to WezTerm; Shift does not.

## OpenCode service mode

The plugin `wezterm/opencode/wezterm-notify.js` is linked per `BOM.md#links`.
Restart it with `opencode service restart` after linking or editing.

The background service (`opencode serve --service`) is shared by every pane, so its `WEZTERM_PANE` is stale.
Each TUI sends the service its environment when a session starts; the plugin runs `echo $WEZTERM_PANE` as a shell owned by that session through `opencode api` and flags the correct pane.

### Service mode caveats

- Only the opencode TUI sends its environment.
  Sessions from IDEs or API clients flag nothing.
- After a service restart, a pane flags again only when its TUI reconnects.
- A session that outlives its TUI exits flags the old pane, which may be gone.
- Question and permission prompts only flag on `form.created` or `permission.asked`; interrupted runs flag nothing.
- Run `node wezterm/opencode/test.mjs` for unit tests; they use a fake opencode, so end-to-end behavior requires a manual check.
- Sub-agent sessions never flag done; their prompts flag the pane of the session that started them.

*See also: [hooks](./hooks.md) · [terminals](./terminals.md) · [Windows differences](./windows/agent-status.md)*
