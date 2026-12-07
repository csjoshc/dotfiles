# WezTerm Lua API gotchas

Traps found while building this config, all checked against the installed build (20261010).
Read this before changing `wezterm/lib/`.
WezTerm defaults to Herdr on Mac and Windows; tmux and native remain explicit backups.
See `PARITY.md` for ownership, accepted gaps and incomplete Windows/visual acceptance.
The native fallback still uses WezTerm's pane, tab-bar, session and status APIs described below.

## Calls that fail quietly

On Windows, ConPTY synthesizes OSC 2 process titles. Native WSL agent hooks use
OSC 1 for the tab title so those process updates cannot replace agent status.
WezTerm prefers a non-empty OSC 1 title in `pane:get_title()`; see the
[upstream contract](https://wezterm.org/config/lua/pane/get_title.html).

`window:toast_notification(title, message, url, timeout_ms)` is positional.
Passing a table raises a type error.
That error once sat unseen for hours: the caller wrapped the call in `pcall`, and the test mock accepted a table.
Two rules came out of it.
Mocks must enforce the real signature (see `mock window:toast_notification` in `tests/logic_test.lua`).
A `pcall` must log what it catches.

`wezterm.run_child_process` blocks the config evaluation forever when the program does not exist on Windows.
A bare `python3` froze the whole Windows runtime gate; the call never returned and no error was raised, so neither a `pcall` nor the process exit told anyone.
Name an interpreter per platform (`platform.is_windows and "python" or "python3"`) instead of assuming a Unix name, and give a suite that spawns children a timeout at the gate.

WezTerm's embedded Lua has no `debug` library.
Find `lib/` through `wezterm.config_dir`, appended to `package.path`, so a test can put another copy first.

## Window decorations and the tab bar

`lib/look.lua` uses native title bars above the terminal tabs: `TITLE|RESIZE|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR` on macOS and `TITLE|RESIZE` on Windows.
The tmux backend disables WezTerm's tab bar and draws its own status line; the native tab-bar constraints below apply to the fallback.
Use the native title bar for window movement and its OS-owned buttons for window management; use the terminal tabs for tab selection and status.
Windows keeps its native caption and resize border rather than emulating the Mac traffic-light layout.
Changing `window_decorations` on a live window leaves a stale layout: the tab bar vanishes, or only the title shows.
Open a new window after editing it; a reload alone does not repair the old one.
Do not restore the former `0.6cell` left border or `6.5pt` top border: those offsets aligned tabs with integrated traffic lights and are unnecessary with native decorations.
On the pinned build, `mouse_event_tab_bar` in upstream `wezterm-gui/src/termwindow/mouseevent.rs` still starts window dragging from blank/status areas regardless of `TITLE`.
There is no config switch for disabling that path, so a native title bar separates the controls visually but does not make the tab strip entirely non-draggable.
WezTerm also has no drag-to-reorder for tabs; use the Move tab left/right shortcuts.
`utils/lib/status.sh` holds the build this was checked on (`WEZTERM_KNOWN_GOOD`); `dt` and an opted-in install report `BUILD` when it differs, and `dt` reports drift.
After an upgrade, open a new window, check the tab bar, then move the pin.

## Fancy tab bar (native fallback)

`lib/look.lua` uses the fancy bar for hover and spacing, but `lib/agent_status.lua` still draws the pill caps: without them the fancy bar renders flat squares that touch.
`format-tab-title` Background and Foreground items are honored per tab, so the status fills work unchanged.
The bar defaults to the system UI font and drops the Nerd Font icons; `window_frame.font` reuses the terminal font chain.
Per-tab close buttons are off (`show_close_tab_button_in_tabs`) and `inactive_tab_edge` matches the bar so no divider lines show.
Check the native bar on Mac in an isolated window: `WEZTERM_FRONTEND=native wezterm --config-file wezterm/wezterm.lua start --always-new-process`.

## Renderer (both backends)

`lib/look.lua` caps rendering at 120 fps on Mac and Windows, using `WebGpu` on Mac and the default renderer on Windows.
Fonts and opacity are in `PARITY.md`; Windows translucency remains unverified.

## Do not fight the window from Lua

These failures concern the native fallback's pane and window callbacks, not tmux layout.

On Windows, `window:perform_action(SplitPane(...), pane)` can start the child before
rejecting a split with `No space for split!`. The Lua call returns successfully,
but the child can keep running without a visible pane and retain its worktree lease.
Check space before acquiring a clone lease: two one-cell panes plus their divider
need at least three columns for a right split or three rows for a bottom split.
This avoids the known undersized-pane failure; it does not make other asynchronous
spawn failures observable through `pcall`.

`window:set_config_overrides()` on `window-focus-changed` reloads layout on the GUI thread.
A drag of the tab bar then stretches to the display, snaps back, and stalls every window on the shared mux.
`lib/session.lua` still maximizes once on first `update-status` so a restored window is not tiny; a later tick must not maximize again.
`lib/look.lua` dims unfocused panes only.

A dying window's `is_focused()` raises `receiving from an empty and closed channel`.
`lib/agent_status.lua` pcall-wraps that read so the rest of the tick still runs.
The mux-side panic in `wezterm-client/src/domain.rs` (`process_pane_list`) is WezTerm's; Lua cannot catch it.

## Notifications on macOS

WezTerm uses `UNUserNotificationCenter` and asks for a provisional grant.
Notifications therefore arrive quietly in Notification Center, with no banner, until you promote them there.
Native Lua toasts expire after their `timeout`; `agent_status.lua` keeps them for ten minutes.
When a Focus mode is on, WezTerm must be on that Focus's allowed-apps list or banners are held back.
`notification_handling = "NeverShow"` only affects alerts raised by programs inside the terminal, not Lua toasts.
The tmux backend uses OSC 777 and `notification_handling = "SuppressFromFocusedWindow"`, not `agent_status.lua`.

## Panes, sizes and the mux server (native fallback)

`CloseCurrentPane({ confirm = true })` leaves the neighbouring pane taller than its tab.
The built-in prompt closes through `Tab::kill_pane`, which sizes the survivor from the GUI's stale local layout (50 + 25 + 1 = 76 rows in a 50-row tab), so a Claude prompt ends up below the window.
`lib/panes.lua` closes with `confirm = false`, which goes through the mux and sizes correctly.
The pane shortcut first exits a known agent (Ctrl+C, its exit command, up to 5s wait), then closes.
`tests/resize/README.md` has the full story and the regression scenarios.

Pane and tab shortcuts end in `confirm = false` on both macOS and Windows, including the last pane or tab.
`lib/session.lua` keeps `window_close_confirmation = "AlwaysPrompt"` with an empty process exemption list so native window closes still prompt for live local panes, even idle shells.
Mux-client panes are different: upstream `ClientPane::can_close_without_prompting(CloseReason::Window)` always returns true because closing the window only detaches.
The Mac mux safe-detach exception is intentional; changing the local-process exemption list cannot override it.
Built-in tab mouse/context-menu close paths still request confirmation upstream; the immediate-close policy applies to the configured shortcuts.

Pane ids differ between the GUI (`gui-sock-<pid>`) and the mux server (`WEZTERM_PANE`, the mux socket).
Pass the server's id to `wezterm cli`; `notify.sh` publishes it as the `agent_pane` user var for that reason.

`wezterm.run_child_process` from the GUI inherits `WEZTERM_UNIX_SOCKET` pointing at the GUI's own socket.
`wezterm cli list` then returns the GUI's local pane ids with no `tty_name`.
Run it as `env -u WEZTERM_UNIX_SOCKET wezterm cli --prefer-mux list` to reach the mux server (see `foreground_command` in `lib/panes.lua`).
`get_foreground_process_info()` is nil for mux-server panes, so that lookup is the only way to find a pane's program.

Use the GUI socket for `wezterm cli` operations on a live session.
Moving or resizing panes through the server socket desyncs the GUI's view.

Herdr's outer local PTY does not reliably receive `WEZTERM_UNIX_SOCKET`.
Herdr custom commands execute server-side, so even a captured startup GUI socket cannot identify a later invoking client.
That is why Herdr move-to-window moves the pane to a new space instead of launching a GUI; headless configuration evaluation launches nothing.
Failed or uncertain launches never trigger a source move; their private logs remain available, and a window may have opened.

## Mouse clicks in capturing TUIs

`wezterm/lib/links.lua` Nops Cmd+click Down so the press pairs with the Cmd+click Up binding, and sets `swallow_mouse_click_on_pane_focus` so focusing a pane does not forward the click. Plain clicks remain available to mouse-capturing TUIs.

Over a capturing pane WezTerm removes the bypass key from the modifiers before it looks up a mouse binding (`mouseevent.rs`, `bypass_mouse_reporting_modifiers`), so Cmd+click matches the `NONE` binding and Cmd+Shift+click the `SHIFT` one.
A chord built on the bypass key therefore needs both bindings, and the stripped one reads `window:keyboard_modifiers()` to tell the chord from the bare click.
Herdr's pane under the pointer stays unknown either way: the bypassed click never reaches Herdr, so a Herdr-side action can only use the focused pane.

No Lua API returns the cell a click landed on, so Option+click-to-move-cursor cannot be built in WezTerm.
`window:current_event()` in a mouse binding returns only `{ Up = { streak, button } }`; the coordinates stay in the GUI's private pane state, read only by selection actions, whose result Lua sees as text.
`pane:get_cursor_position()` alone is not enough. The tmux backup does it in tmux instead (`lib/tmux/base.conf`, `M-MouseUp1Pane`), because tmux receives the Option+click with cell coordinates.

## Windows

`platform.detect(triple)` is pure, so `tests/windows_test.lua` loads the config as Windows on a Mac.
Every OS difference goes through `lib/platform.lua` (modifier map, shell, open key, paths); no other module may test `target_triple`.
With Shift in a chord WezTerm matches the shifted character, so punctuation binds by physical key (`phys:LeftBracket`); letters are case-folded and need nothing.
WezTerm's Windows defaults use Ctrl+Shift, so `shortcuts.lua` rebinds the Cmd defaults (new tab, copy, font size) to Alt there; the Mac keeps WezTerm's own.

### Native WSL panes

On Windows the GUI only sees `wsl.exe`, never the Linux program in a pane.
ConPTY reports the host process (`wslhost.exe`) as the pane title, so `agent_status.lua` drops console-host names from the tab label, leaving the folder or `repo@branch` the Mac shows.
`wsl.zsh` writes the pane's cwd and tty to its status record and `wsl_bridge.py` reads the foreground program from that tty; without a record, clone opens a plain shell rather than relaunching `wsl.exe`.
Cloning starts a fresh app session in a leased worktree, preserving the source directory relative to the repository root.
WSLENV carries `WEZTERM_PANE` and translates the status and bridge paths, which assumes the standard `/mnt/<drive>` automount.
For native file access, `/mnt/<drive>/...` resolves directly to the Windows drive; the WSL UNC server can deny access to DrvFS mounts.
ConPTY strips OSC 1337, and a hook has no tty, so user vars cannot carry agent status there; `notify.ps1` writes a file per pane and `wezterm/lib/status_files.lua` reads it.
Pane ids restart from zero with the GUI on Windows (no mux server), so the `gui-startup` handler clears stale status files.
Config loads from the CLI or a reload must not clear them: they belong to live panes.

## Splits and working directories (native fallback)

A mux split accepted a leased `cwd` but launched in the source checkout until the launch command explicitly changed directory.
Check each child process's OS cwd in fan-out acceptance, not only the split options.

## UI details

`InputSelector` shows `description` as its prompt line, not `title`.
Labels may be `wezterm.format(...)` strings and fuzzy filtering still works on them.

A pane's background can be tinted with `OSC 11` and restored with `OSC 111`.
Only programs that paint the default background show it.
