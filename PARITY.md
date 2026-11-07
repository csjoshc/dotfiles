# Terminal parity

iTerm2 and WezTerm must behave the same; Warp (opt-in, Mac) matches where it can, and every behavior it cannot express is a Warp row under Gaps.
This experimental branch defaults WezTerm to Herdr on Mac and Windows; Windows runs the server inside WSL.
Explicit `WEZTERM_FRONTEND=tmux|native` backups and the persistent `frontend` file remain available; the old `native` marker is honored when no selector file exists.
Restart WezTerm after switching; never terminate servers holding work.
Herdr owns detection, attention ordering and notifications, not the custom tint/error/age policy of the backups.
The accepted differences and incomplete cross-platform acceptance are recorded below.
The [generated keybinding reference](docs/terminal-bindings.md) maps iTerm2 (Mac), WezTerm (Mac/Windows), Warp (Mac) and versioned Windows Terminal defaults. Native definitions in `iterm2/lib/iterm_profile.py`, `wezterm/lib/shortcuts.lua` and `warp/lib/warp_config.py` own configured shortcuts and their stable behavior IDs; `Cmd+/` (Alt+/ on Windows) shows the configured helper. Run `python tools/terminal_bindings.py --check` to reject stale output. Inherited defaults and unverified mappings are labeled explicitly.
This table records the retained tmux/native backups, not claims about Herdr's presentation.
The Herdr implementation and accepted gaps are tracked in the Herdr section below.
A change to one column is not done until the other columns are updated or a gap row is added.

| Behavior | iTerm2 | WezTerm (Mac and Windows, explicit tmux backup) | WezTerm (Mac, native backup) | WezTerm (Windows, native backup) | Warp (Mac) |
|---|---|---|---|---|---|
| Catppuccin Mocha, or Latte with accents darkened to 4.5:1 (`latte_ink` in `theme/palette.json`, enforced by `tests/repo/palette_test.py`); 14pt font, 160x44 | `profile()` in `iterm_profile.py`: JetBrainsMonoNF, opaque, 20k scrollback | `look.lua`: platform fonts and opacity as in native columns; tmux history 100k (`wsl/tmux.conf`) | `look.lua`: JetBrains Mono, 0.95 opacity with blur in dark mode, opaque in light mode; 20k scrollback | `look.lua`: JetBrainsMono Nerd Font, opaque; 20k scrollback | `PALETTE` and `SETTINGS` in `warp_config.py`: JetBrainsMono Nerd Font, Mocha mantle background `#181825`; per-block scrollback at Warp's default |
| Inactive panes dim | `PREFERENCES` whole-pane overcast 0.28, also on background windows; daemon deepens to 0.36 while another app is in front | tmux `window-style`: opaque `#11111b` background and dim default text against the translucent active pane (`bg=terminal`); colored text keeps full brightness (gap below) | `look.lua` `inactive_pane_hsb` brightness 0.45, saturation 0.7, panes only | same | `should_dim_inactive_panes`, Warp's one fixed strength (no amount setting), panes only |
| Light mode: Cmd+Shift+T flips every terminal, its tab bar, agent pane tints and the prompt between Mocha and Latte; one word in `~/.local/state/dotfiles/appearance` (`XDG_STATE_HOME`) is the shared state, so either terminal's toggle reaches the other | daemon RPC `bootstrap_toggle_appearance` rewrites the Dynamic Profile through the generator `install.sh` uses, sets the tab style and repaints tints; it catches up with a WezTerm toggle when iTerm2 gains focus | `look.lua` toggle and reload; `tmux_frontend.lua` re-sources `wezterm/tmux/theme-light.conf` or `theme-dark.conf`, which `tmux.conf` also picks at server start; `wsl/notify.sh` takes the tint from the theme | `look.lua`, watching the state file | `look.lua`, polling the WSL state; bridge notifications use the matching tint | gap |
| Tab bar dark (light in light mode), no native window tabs | `PREFERENCES` (`TabStyleWithAutomaticOption` via `preferences()`, `AppleWindowTabbingMode`) | tmux status line at the top: plain tmux formats draw the same pills, colors, icons and `·N` pane count (`@bar_` options in `wezterm/tmux/tmux.conf`); no hover color; `wezterm/tmux/bar.py` sets the `repo@branch` label, so a cd or branch switch shows on the next 5 s tick (tmux has no cwd event); each pill is a tmux window range, so stock tmux status bindings also apply: click selects, scroll switches tabs, Ctrl+click swaps a tab with the current one, and right-click opens tmux's window menu, whose Kill skips `close-pane.sh`'s graceful agent exit | `look.lua` `use_fancy_tab_bar=true` | same | Warp's own tab bar in the theme's colors |
| Native title bar and resizable frame above terminal tabs | profile `Window Type=0`, dark non-compact theme | `look.lua`; title from tmux `set-titles` (program · folder) | `look.lua` `TITLE\|RESIZE\|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR`, no traffic-light offsets | `look.lua` `TITLE\|RESIZE`, OS-owned caption buttons | Warp's own window chrome |
| Left Option sends Esc+, right Option types symbols | profile `Option Key Sends 2`, `Right Option Key Sends 0` | WezTerm defaults; tmux `escape-time 10` | WezTerm defaults | Alt handles Cmd actions; Ctrl supplies word editing | `extra_meta_keys` left Option only |
| OSC 52 clipboard writes allowed | `PREFERENCES` `AllowClipboardAccess` | tmux `set-clipboard on` | default | default | `osc52_clipboard_access = "write_only"` |
| Split, clone into a new worktree, fan out to a grid, zoom, break out | key map + daemon RPCs `bootstrap_clone_*`, `bootstrap_fan_out` | `tmux_frontend.lua` key map to tmux; clone and fan-out run `wsl/clone.sh`, `wsl/fanout.sh` (process facts via `wsl/procinfo.py`) | `panes.lua`, `shortcuts.lua` | Alt variants, see `shortcuts.lua` | split and zoom are Warp defaults; the rest is a gap |
| Move the active pane into a new window, keeping its session | native `Move Session to Window` menu action | `wezterm/tmux/move-to-window.sh`: the pane moves to a new tmux session and a new WezTerm window attaches to it | `pane:move_to_new_window()`, also in the command palette | same | gap (drag only) |
| Pane/tab close shortcuts | stock iTerm2 confirmation behavior | `wezterm/tmux/close-pane.sh`: immediate; Claude gets Ctrl+C then `/exit`, Codex `/quit`, up to 5 s | `panes.lua`, `shortcuts.lua`: immediate, including the last pane/tab; a Claude or Codex pane gets Ctrl+C, `/exit` or `/quit` and up to 5 s to exit first | same, translated shortcuts | Cmd+W Warp default, Cmd+Shift+W `BINDINGS`; Warp's own confirmation |
| Native window close confirmation | stock iTerm2 behavior | no prompt: closing a window detaches its tmux session | `session.lua`: prompts for live local panes; mux windows safely detach without prompting | `session.lua`: prompts, including idle shells | Warp's own confirmation |
| Broadcast typing to every pane in the tab | native menu action | tmux `synchronize-panes`; BROADCAST badge from `@bar_seg_broadcast`, tab signal icon from `@bar_flag` (`wezterm/tmux/tmux.conf`) | `broadcast.lua` | same | Warp's input sync on Cmd+B (`BINDINGS`) |
| Agent waiting (orange) / failed (red) / done (green): pane tint, tab color, badge, notification | `notify.sh` OSC 11 + Session Status + datagram to daemon | `notify.sh` tmux route over `wsl/notify.sh` pane options: pane tint (`window-style`), tab pill and right badges (`@bar_` formats), cleared on pane focus, OSC 777 banner only when no window is in front | `notify.sh` OSC 11 + SetUserVar; `agent_status.lua` | WezTerm WSL panes: `notify.sh` hands off to `wsl_bridge.py` (status file + tint); PowerShell panes: `notify.ps1` status files, no tint. Windows Terminal WSL panes: native title + OSC 9;4 taskbar progress; no dynamic tab tint/color or badge | Warp's own agent hooks: needs-attention and task-completed toasts plus the tab activity dot (`SETTINGS` pins them on) for Claude Code, Codex and Gemini; `notify.sh` OSC 777 toast for everything else; no tint, no red, no badge (gap) |
| Jump to the next agent that needs you: waiting, then failed, then done | daemon RPC `bootstrap_jump_agent` | `wsl/jump-agent.py` | `agent_status.lua` | Alt+Shift+A | Cmd+Shift+A opens Warp's agent panel, a picker listing each CLI agent session and whether it is blocked (`BINDINGS`); Ctrl+Tab walks the tab bar in order (`SETTINGS`). No status-ordered jump (gap) |
| Save pane scrollback to `.handoff/` and copy its absolute path | `bootstrap_save_scrollback` on Cmd+Shift+S sends OSC 52; managed `AllowClipboardAccess` must be enabled | `wsl/scrollback.py` | `export.lua` on Cmd+Shift+S uses the GUI clipboard API | Alt+Shift+S; clipboard contains the pane filesystem's path, including Linux paths for WSL | gap |
| Shortcut help | daemon RPC `bootstrap_shortcut_help` on Cmd+/ | `shortcuts.lua` palette on Cmd+/ (same list) | `shortcuts.lua` palette on Cmd+/ | Alt+/ | Warp's keyboard shortcuts panel on Cmd+/, in Warp's action names |
| Panes survive closing the window | n/a (iTerm2 keeps sessions) | tmux server `-L wezterm`, one session per window; `wezterm/tmux/attach.sh` reattaches the latest detached session | mux server, `session.lua`; idle tabs pruned on attach by `prune.lua` | no mux persistence; confirming a window close terminates its panes | not managed |
| Idle shells left behind get cleaned up | n/a | `attach.sh`: tabs of idle shells in `$HOME` in detached sessions pruned before attach | `prune.lua`: bare shells in `$HOME` killed on attach | `idle_windows.lua`: an unfocused window of bare shells (WSL zsh at its prompt per `wsl.zsh`'s `busy` record; PowerShell/cmd with no child), idle 30 min without a break, closes itself; never the last window | n/a |
| Clickable file paths and URLs | stock Semantic History | `links.lua`, Cmd+click on Mac and Alt+click on Windows; relative paths resolve against the directory sent on pane focus (OSC 7) | `links.lua`, Cmd+click | `links.lua`, Alt+click; Linux files use Code WSL remote paths | Warp built-in, not managed |
| Option+click on the cursor row moves the cursor there with arrow keys | `PREFERENCES` `OptionClickMovesCursor`; iTerm2 skips it while the app reports mouse clicks | Mac: `wsl/tmux.conf` `M-MouseUp1Pane` sends Left/Right to the clicked cell; other rows, copy mode and mouse-reporting apps are left alone; Windows: gap | gap | gap | Warp's input editor places the cursor on a plain click (built in); full-screen apps: gap |
| Word-wise editing (Opt+arrows, Opt+Backspace, Cmd+Backspace) | key map `_escape("b")`, `_escape("f")`, hex sends | `shortcuts.lua` sends bytes through tmux; Windows uses the Ctrl and Alt bindings listed for native fallback | `shortcuts.lua` | Ctrl+arrows in WSL zsh; Ctrl+Backspace; Alt+Backspace | Warp's input editor; full-screen apps get Warp's encodings (gap) |
| Shift+Enter inserts a newline in OMP | key map CSI-u `[13;2u` | `shortcuts.lua` CSI-u, kept by tmux `extended-keys` | `shortcuts.lua` | same | `CSI 13;2u` only once the app enables the kitty keyboard protocol |

## Opt-in frontends: keep or remove

Every frontend adds a column here, a target in the binding reference and a test suite, so an opt-in one carries a review date.
iTerm2 and WezTerm are the supported pair and have none; Wave was removed on 2026-11-02 (`docs/decisions.md`).

| Frontend | Review by | Keep only if, at that date | Otherwise |
|---|---|---|---|
| Herdr (experimental branch default; Mac normal launch verified) | 2026-12-06 | finish the remaining Windows and visual gates with the accepted differences below | review the experiment; retain explicit tmux/native backups rather than silently substituting one |
| Orca (stock settings only) | 2027-02-01 | desktop/phone use warrants the preference preset; no custom runtime or shortcut parity is promised | remove `orca/`, its `dt` registration and test coverage |
| Warp (Mac) | 2027-02-01 | it was the daily terminal for at least four of the previous eight weeks; its gap rows above did not grow since 2026-11-02; and its native agent toasts and panel replaced something `wezterm-notify` cannot show | remove `warp/`, its `Brewfile`/`BOM.md` lines, the `warp-mac` binding target and gap records, and its rows here, in one change |

A kept frontend gets the next review date six months later.
A new frontend starts with a row in this table, not in the parity table above.

## Scrollback export verification

The clipboard receives the raw absolute filename, not shell-quoted text or the transcript.
Exports go to the Git root's `.handoff/`, or the home directory's `.handoff/` outside a repository.

| Consumer | Automated coverage | Remaining native acceptance |
|---|---|---|
| iTerm2 daemon and shortcut help | `iterm2/tests/daemon_test.py` `ScrollbackTests`: repository/nested cwd and home fallback, history plus visible lines, spaces/Unicode, decoded OSC 52 path, no copy after write failure | Run the updated daemon and press Cmd+Shift+S; paste the path and open the transcript. The installer snapshots the daemon, so editing the checkout alone does not update the running copy. |
| WezTerm Mac and Windows shortcuts | `wezterm/tests/logic_test.lua`: invoke the bound save callback, read the file at clipboard publication, check the notification and write-failure behavior; `windows_test.lua` checks platform shortcut parity | Verify the real GUI clipboard on each OS; the Windows WSL crossing still requires `wezterm/tests/run.ps1` on Windows. |
| Generated mapping and help descriptions | `tests/terminal_bindings_test.py`: `scrollback.save_handoff` descriptions/chords, iTerm2 RPC and clipboard preference, all five targets and their gaps | Mapping status is configuration evidence, not GUI acceptance. |
| Warp | Explicit unsupported mapping: Copy Command Output copies one block, not a saved file path | No equivalent export action. |
| Windows Terminal | The generated map describes upstream defaults only and remains unverified; configured WSL/tmux export is covered separately by `wsl/tests/test_tmux_shortcuts.py` | Verify native clipboard delivery through the configured WSL/tmux session on Windows. |

## Which agents flag in tmux/native backups

These custom flags go through `wezterm-notify waiting|error|done` (`notify.ps1` on Windows), so the terminal side is the same for every agent; what differs is which agent events are wired.
Herdr owns its own detection and attention instead; these hooks yield there.
In Warp the script only posts a desktop notification (OSC 777), subject to Warp's Notifications setting.
A missing cell is a known gap, not a bug in the terminal half.
Warp adds its own layer on top: it installs hooks into Claude Code, Codex and Gemini itself and raises needs-attention (waiting) and task-completed (done) toasts and a tab activity dot from them. There is no failed event, and opencode and OMP are outside that list.

| Agent | waiting (orange) | error (red) | done (green) | Wired by |
|---|---|---|---|---|
| Claude Code | `Notification` hook (permission, elicitation and agent-input prompts; not `idle_prompt`) | `StopFailure` hook | `Stop` hook | `harness/apply.py claude.notify` (Mac, WSL), `install.ps1 -AgentHooks` (Windows); both read `harness/managed.json` |
| opencode TUI | `permission.asked`, `form.created` | `session.execution.failed` | `session.execution.succeeded`, top-level session only | `wezterm/opencode/wezterm-notify.js`; `opencode run`, IDE sessions and interrupted runs flag nothing |
| Codex | none: `notify` has no approval event | none: no failure event | `agent-turn-complete` | `wezterm-notify-codex` in `~/.codex/config.toml` `notify`; secondary client, done only |
| OMP | `tool_approval_requested`, `plan_review_requested`, `ask` tool start | `agent_end` with an error stop | `agent_end` that settles the turn (aborted and continuing turns flag nothing) | `wezterm/omp/wezterm-notify.js`, linked by `harness/apply.py omp.notify` (Mac); WSL uses `wsl/omp/bootstrap-notify.js` |
| Gemini, Cursor | none | none | none | not wired |

Nothing flashes: a flag is a static fill until the pane is focused in a focused window.
Claude's idle notification is not wired: it fires about a minute after the agent stops and does not request input, so a plain question stays green (done) rather than flagging orange late.

## Gaps

| Behavior | Missing in | Why |
|---|---|---|
| Automatic host setup from `dt` | Native Windows | Native `dt` checks host and WSL setup. WezTerm has a separate apply step. Host provisioning still runs explicitly through `bootstrap.ps1`. |
| Agent merge gate and destructive-command guard | Native Windows agents | The managed guard hooks run in WSL. Native WezTerm setup wires notification hooks only. |
| Windows-key tab chords | WezTerm Windows | Windows may intercept Windows+T, Windows+W and Windows+1–9 before WezTerm receives them. Their availability is not a parity requirement; use the working Ctrl and Alt shortcuts for tabs and panes. |
| Inactive panes dim colored text (`inactive_pane_hsb`) | WezTerm tmux backup | WezTerm sees one pane, so its HSB never applies; tmux restyles only default colors, so colored output stays bright in inactive panes |
| Border along the window edge around the active pane | WezTerm tmux backup | tmux draws borders only between panes; the active pane is marked by its lighter background, blue label and blue shared edges |
| Active-pane label in the tab pill caps on the bottom pane edge | iTerm2, Warp, Windows Terminal | the WezTerm tmux config draws it with `pane-border-format`; iTerm2 keeps its own pane title placement, and parity is not required for this look |
| Hover color on tabs | WezTerm tmux backup | the tmux status line has no hover state |
| Light mode (Cmd+Shift+T) | Warp; Windows Terminal full-screen apps | Warp has no built-in theme toggle. Windows Terminal sends Alt+Shift+T to the WSL shell or tmux; a full-screen app receives it instead. |
| Live light-mode switch from WezTerm to iTerm2 | iTerm2 | the daemon reads the state file when iTerm2 gains focus, not on every write; an unfocused iTerm2 window keeps the old colors until then |
| Relative Cmd/Alt+click paths after `cd` without refocusing | WezTerm tmux backup | tmux does not pass a pane's own OSC 7 through; the frontend sends the pane directory on focus only |
| OpenCode resumed-session clone and fan-out | WezTerm Mac tmux backup (unverified) | ported through `wsl/procinfo.py` but not run live on Mac; macOS hides the environment of Apple platform binaries, so the service-home check fails closed there |
| WezTerm tmux presentation | iTerm2, Warp, Windows Terminal | WezTerm translates its shortcuts to tmux user keys and renders the shared tmux status line. Windows Terminal has its own native presentation and uses the shared WSL macros. |
| Background windows dim | WezTerm tmux backup | same as the native WezTerm gap above |
| Pick a pane by letter (Cmd+J), swap with a pane by letter (Cmd+Shift+J) | iTerm2 | no such action in iTerm2; `GAPS` in `iterm_profile.py` |
| Previous/next space (Cmd+Up/Down, Alt+Up/Down on Windows) | iTerm2, Warp, WezTerm tmux backup, Windows Terminal | only Herdr spaces (prefix+( and )) and native WezTerm workspaces (`SwitchWorkspaceRelative`) exist; iTerm2 keeps its stock scroll-one-line keys; tmux leaves the chord unbound because `switch-client -p/-n` would put two windows on one session and leave the old one detached for `attach.sh` to prune |
| Open terminal-browser in its own tab (Cmd+Shift+O, Alt+Shift+O on Windows) | WezTerm tmux and native backups, iTerm2, Warp, Windows Terminal; Herdr in WSL | Herdr-first by request: the backups leave the chord unbound (`false` in `tmux_frontend.lua` and `wezterm.lua`) and iTerm2 keeps ⇧⌘O as Open Quickly. terminal-browser itself works in iTerm2 and plain WezTerm when run by hand (`terminal-browser open --split right`) through its own adapters; not verified here. The cask is Mac only and upstream offers WSL only a curl installer, so WSL install is unresolved and the Windows chord reports it missing |
| Diff review pane, reviewr (Cmd+Shift+V, Alt+Shift+V on Windows) | iTerm2, Warp, WezTerm tmux and native backups, Windows Terminal | reviewr (https://github.com/persiyanov/herdr-reviewr) is a Herdr plugin, so only Herdr can host it; by request it is not ported to tmux, whose frontend leaves the chord unbound (`review.toggle = false` in `tmux_frontend.lua`), as does the native backup |
| Clone, fan-out, jump, save scrollback, help | iTerm2 until the Python runtime is installed | the daemon provides them; one-time GUI install |
| Background windows dim, and dimming deepens while another app is in front | WezTerm | window-level dimming needed `set_config_overrides`, which reloads the config and stalled the GUI (see `look.lua`) |
| Window movement only from the native title bar | WezTerm | blank/status areas of its tab strip still start a window drag upstream, even with `TITLE`; no config switch disables that path |
| Drag tabs to reorder them | WezTerm | use Move tab left/right shortcuts instead; iTerm2 supports tab dragging |
| Move a whole split tab into a new window, or drag a tab out | WezTerm | no direct whole-tab move API or tab tear-off; move the active pane instead; iTerm2 has `Move Tab to New Window` |
| Immediate pane/tab close shortcuts | iTerm2 | this policy change is WezTerm-only by request; iTerm2 retains its confirmation behavior |
| Tab label `<agent> · repo@branch · task`, or `<agent> · <folder> · task` outside a repo | iTerm2 | iTerm2 shows its own session title; the label is built in `agent_status.lua` from the pane's process, cwd and Git |
| Agent exits before its pane closes | iTerm2, Warp, WezTerm tab and window close | iTerm2 would need Cmd+W bound to a daemon RPC, and a stopped daemon (the RPC keys do nothing until it starts) would leave Cmd+W dead; its native close still asks first when a job runs. WezTerm covers the pane shortcut only |
| Immediate tab close through mouse/context menus | WezTerm | built-in paths still request confirmation upstream; use the configured close shortcuts |
| Option+click moves the cursor | WezTerm Herdr default, native backups, Windows tmux backup | WezTerm's Lua API exposes no clicked cell (`wezterm/docs/api-gotchas.md`, https://github.com/wezterm/wezterm/issues/1175). Herdr 0.9.5 takes the click as its own and has no click-to-move or mouse bindings. On Windows, Alt+click is WezTerm's open and bypass chord, so tmux never sees it. Windows Terminal with WSL tmux has the binding but is unverified. Wide characters between cursor and click make the tmux arrow count overshoot |
| Dynamic per-tab agent tint, tab color and badge | Windows Terminal | A native `setTabColor` action and color picker can change a tab, but applications cannot set its color through escape sequences. Agent status uses native title and OSC 9;4 progress instead; there is no per-agent tab color, pane tint or badge ([actions](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/actions), [Terminal tips](https://learn.microsoft.com/en-us/windows/terminal/tips-and-tricks)) |
| Cmd+Option arrow pane focus as one modifier swap | Windows | Alt+Ctrl+Shift, because Alt+Ctrl is resize (Cmd+Ctrl) |
| Left/right Option distinction and Option text symbols | Windows | Alt does Cmd's job; Ctrl does word editing |
| zsh and TUI Meta keys Alt+F/D/T/W/C (word forward, kill word, transpose, copy, fzf cd) | Windows | Alt+letter runs the Cmd action; use Ctrl+arrows, Ctrl+Backspace, and Ctrl+Alt+C for fzf cd |
| Panes survive closing the window | WezTerm Windows native fallback | Native WSL panes run over ConPTY without a mux server. The tmux backend detaches and reattaches within a running distro. |
| `side-pane.sh stage` from a native WezTerm WSL pane | WezTerm Windows native fallback | There is no `wezterm` CLI on the WSL `PATH`, and the interop `wezterm.exe` cannot reach the mux-less GUI, so the script prints the command and exits 1 instead of opening a pane. The tmux backend opens the pane normally. |
| Clone into a worktree, fan out, pick or swap a pane by letter, break a pane out to a tab or window | Warp | keys bind only to built-in actions and there is no pick/swap action; panes move by dragging. Warp Control (`warpctrl`, Settings > Scripting) can split panes and stage input from the shell, but it is a per-account server feature flag and by design never submits input or splits into a cwd, so clone and fan-out would still need one Enter per pane; revisit when https://github.com/warpdotdev/warp/issues/14838 or https://github.com/warpdotdev/warp/issues/16111 lands |
| Agent tint, tab color and badge; status-ordered jump; red failed state; save scrollback to `.handoff/` | Warp | no OSC 11 tint, no OSC 1337 SetUserVar and no pane API; Warp's own hooks give toasts, a tab dot and the agent panel (Cmd+Shift+A) for Claude Code, Codex and Gemini, with no failure event; `notify.sh` adds an OSC 777 toast for the rest |
| zsh line-editor keys: `^F` autosuggest-accept (`zsh/zshrc`), fzf `^R`/`⌥C`, any ZLE widget | Warp | Warp's input editor replaces ZLE at the prompt and has its own history and autosuggestions; widgets run only inside full-screen apps |
| Cmd+Shift+W closes the tab | Warp, after upgrades | the chord also belongs to macOS's fixed Close menu item; `install.sh --check` cannot see which wins, so press it once after a Warp upgrade |
| Send-text key macros (`ESC b`/`ESC f`, `^U`, CSI-u Shift+Enter) in full-screen apps | Warp | `keybindings.yaml` only maps keys to built-in actions; local/repository YAML Workflows insert searchable commands but cannot emit text from a key |
| Cmd+Enter fullscreen | Warp | Warp's input owns Cmd+Enter; use Ctrl+Cmd+F |
| Cmd+Left/Right as Home/End in Warp's input | Warp | given to tab switching; Ctrl+A and Ctrl+E still work |
| Selection color, keyboard copy mode, quick select | Warp | Warp derives selection colors and has neither mode; double-click smart-selects paths and URLs |
| `agent-browser --profile <name>` reusing Windows Chrome authentication | Windows (WSL) | WSL has a separate Linux Chrome and profile store. Public-page automation and `--headed` through WSLg are verified. SSO uses an owner-authenticated private Linux profile with `--headed --profile <path>`; a Windows Chrome login is not imported. |
| `agent-browser --profile <name>` copying a native Windows Chrome profile | Windows native | Public-page automation is verified on 0.41.0, but named-profile copying timed out on the reference machine. Native Windows SSO reuse is unverified; do not automatically export cookies or enable remote debugging to work around it. |

## Windows frontend acceptance

Windows Terminal uses `windows/terminal.json` with WSL/tmux macros.
This branch uses `wezterm/herdr/` in WezTerm's WSL domain by default, with explicit tmux and native backups.
The existing Windows acceptance evidence below predates Herdr and does not verify the new default.
Both use `wsl/` for Linux process identity, leases and session guards.

Run `pwsh -File windows/tests/run.ps1 -AllFrontends` for the combined offline
gate. Shared Linux contracts run once; native transport contracts run for each
frontend. The opt-in [desktop probe](tests/terminal/README.md) runs the same scenarios with independent PTY receipts and owned-window screenshots for Windows Terminal and native WezTerm.
The opt-in tmux GUI test exercises a real WezTerm window moving a live WSL pane into a new window, with the same pane ID and shell PID.
Physical keyboard and clipboard delivery and an authenticated agent's full approval lifecycle still need interactive verification.

| Remaining difference | Current behavior |
|---|---|
| Resumed OpenCode clone/fan-out | WSL/tmux has the owned session-fork transaction. Native WezTerm rejects direct resumed-session replay; its fresh-program leases do not establish resumed-session parity. |
| Fan-out worktree ownership | In a Git repository, every supported frontend leases one worktree per program cell. Outside Git, clone and fan-out launch fresh programs in the source directory without creating a repository or lease. Git inspection and lease failures still refuse same-checkout program launches. iTerm2 `FanOutTests`, WezTerm `logic_test.lua` F1..F7 and shared tmux tests cover the contract; Warp retains the clone/fan-out gap above. |
| Later fan-out allocation failure | Mac (both frontends) keeps the grid: a cell the pool cannot serve opens a plain shell in the source folder and the reason is shown once; no cell ever relaunches the agent in the checkout. Native Windows WezTerm retains already launched children and returns the unspawned owned allocation. tmux attempts rollback of its owned transaction. |
| Processing status | The shared hook's observed processing title passes in both native desktop sequences. WezTerm uses OSC 1 tab titles to survive ConPTY's synthetic process-title updates, but a native console title command can replace the title until the bridge republishes it. This verifies hook projection; real-agent lifecycle acceptance remains separate. |
| Background waiting attention | Focused WezTerm panes acknowledge waiting immediately. The Windows desktop probe exercises a background waiting hook on both frontends and captures the app/taskbar. Windows Terminal exposes title/progress and has no dynamic tint/badge; inspect screenshots for native appearance. |
| Rename chord | Solved on 2026-10-27: the tab rename chord moved to Cmd/Alt+Shift+L because the NVIDIA overlay registers Alt+R and Alt+Shift+R globally (RegisterHotKey wins before WezTerm; the identical binding opens the renamer on every unclaimed key). Rename on WezTerm stays chord-only: the native tab bar dispatches no mouse events, so iTerm2's double-click rename has no equivalent (upstream wezterm#4795); the tmux bar could bind `DoubleClick1Status` but does not. |
| Diagram preview | Production SIXEL image transport reaches both native renderers. The installed `/diagram` skill's side-pane preview remains macOS-specific. |
| Image appearance | Balanced-quadrant screenshot checks reject clipped output. Resizable tmux preview is verified with Windows Terminal plus tmux 3.6a and with WezTerm; direct native image presentation and `/diagram` integration need separate acceptance. |

## tmux backend

What owns what, so an agent can tell which file to change:

| Concern | Owner |
|---|---|
| Panes, tabs, layout, sizes | the tmux server `-L wezterm`; WezTerm draws one pane per window, so the GUI/mux size desyncs of the native setup cannot happen |
| Agent status | `wsl/notify.sh` owns tmux pane state. The WezTerm server projects tint and badges, clears them on focus and uses OSC 777 for banners. |
| Keys | `wezterm/lib/shortcuts.lua` chords and behavior ids; `tmux_frontend.lua` maps each to a tmux user key (`ESC [ 9000+n ~`) bound in `wezterm/tmux/tmux.conf`; WezTerm keeps unclaimed Meta input available to programs, while Windows Terminal keeps its root Alt macros; WezTerm's own tab and pane chords (Ctrl+Tab, Cmd+Shift+[ ], Ctrl+Shift+T, Ctrl+Alt+" and %) go to the same user keys (`tmux_frontend.lua` `NATIVE_DEFAULTS`, plus `WINDOWS_DEFAULTS` on Windows) |
| Tab bar and badges | tab pills: the `@bar_` formats in `wezterm/tmux/tmux.conf`, so a tab open, close or switch never waits on a job; `repo@branch` labels and the right-side badges: `wezterm/tmux/bar.py`; both ported from `agent_status.lua`, and a tab rule change lands in both |
| Sessions | `wezterm/tmux/attach.sh`: one session per window, reattach on reopen, idle pruning |
| Switch | `frontend` file in the WezTerm config directory or `WEZTERM_FRONTEND=tmux`; `frontend.lua` owns selection, including the legacy `native` marker. Restart WezTerm to switch. |

Tests: `wezterm/tests/tmux_frontend_test.py` (switch, key map agreement, tab bar rules, sessions) and `wezterm/tests/tmux_route_test.py` (notify route).
The native Windows runner also calls `wezterm/tests/windows_tmux_test.py` and `wezterm/tests/tmux_wsl_test.py`. The native mux suites pin `WEZTERM_FRONTEND=native`.

## Herdr replacement feasibility

### Accepted implementation decisions

The experimental branch uses Herdr as the default and retains explicit tmux/native selection.
Herdr owns agent detection, attention ordering, blocked/done state and notifications; the custom tmux error/tint/age policy will not be recreated there.
The user accepted documented gaps for failed-pane retention and Windows Terminal inline images; typing broadcast is a popup relay.
The user also selected native Herdr multi-window semantics: native navigation is client-local, but public API focus operations can redirect all attached clients.
Do not replace these decisions with a parallel custom attention system or an upstream fork.
The implementation is integrated and focused Mac/runtime checks pass; cross-platform acceptance is incomplete.
For live migration, a pre-Herdr GUI's cached tmux/native choice is promoted once into the new selector so reload cannot change its pane shortcuts.
Fresh GUI processes default to Herdr.
Remove this legacy-cache promotion and its migration-only test after every pre-Herdr GUI has restarted.

| Concern | Experimental implementation / accepted difference |
|---|---|
| Selection and setup | `wezterm/lib/frontend.lua`; `WEZTERM_FRONTEND` overrides the `frontend` file, then the legacy `native` marker, then the platform default; no missing-binary fallback |
| Runtime and appearance | `wezterm/herdr/attach.py` and `config.py`; private generated config, shared manual palette, refresh without starting an absent server |
| Active pane and tabs | Herdr has no border width, inactive-pane dimming or tab shape setting; `config.py` marks the active pane with a sky accent (border, label, active tab) against inactive borders in mantle, the palette colour nearest the pane background. Tab pills are not reproducible |
| Chords and macros | `wezterm/herdr/bindings.json`, `wezterm/lib/herdr_frontend.lua`, `wsl/herdr_commands.py`; existing behavior IDs, Herdr prefix transport and native actions |
| Agent attention | Installed Herdr 0.9.5 and interactive OpenCode 2.2.3 passed native-only idle, working, permission-blocked, unseen done and native attention-jump acknowledgement. The fixture used a local model, no integration installer or synthetic state reports. Other agents, shared-service attention and comparative multi-agent priority remain unverified; custom error/tint/age equivalence is intentionally not claimed |
| Shared-service hooks | OpenCode queries each root session's environment; Herdr returns no custom target; stale service Herdr identity is cleared so native/tmux sessions still notify |
| Agent worktree | Herdr only: `herdr-worktree` (`wsl/herdr_worktree.py`) shows a pane's claimed worktree as `$worktree`, `<dir>@<branch> +N`, on a third agent row; clone/fanout report their lease. An agent's cwd stays at the repository root, so claims are explicit; the `review` macro reviews the first claim. Labels go on server restart; a removed worktree drops out at the pane's next report, but a returned treehouse slot still exists, so it needs `--release` |
| OMP and shell metadata | Herdr 0.9.5 identifies `omp` but has no OMP screen manifest, ignores a local `agent-detection/omp.toml` and cannot alias `omp` to the `pi` manifest, so OMP alone read idle forever. `wezterm/omp/herdr-state.js` (`harness/apply.py omp.herdr`, Mac) reports working, blocked and idle as `dotfiles:omp`; Herdr derives unseen done, and an error settles to idle. Isolated Herdr 0.9.5 with OMP 18.12.2 at its idle UI took the extension's report; working, blocked and done were shown only through CLI reports, with no model call. WSL is unwired until Windows Herdr is verified. The notify extensions register no lifecycle/focus hooks in Herdr; shell/native helpers do not publish to an inherited outer pane |
| Typing broadcast | Herdr has no synchronize-panes, so the chord opens a full-width 8-row popup running `wsl/herdr_broadcast.py`. It pins the focused tab and its panes at launch and relays each key: text via `pane.send_text`, named keys via `pane.send_keys` and pastes via `pane.send_input`, so Herdr encodes cursor keys and bracketed paste per pane. The chord or Ctrl-] ends it. Herdr hands every prefix chord to an open popup, so the relay ignores the others: no keyboard tab or pane switching until it ends, which stands in for tmux's tab-switch auto-disable. Ctrl-B Ctrl-B sends one Ctrl-B. The popup covers the middle rows of the tab. Panes added later are not included; panes that close or move are dropped. Home/End/Delete/PageUp and other unnamed sequences pass through in the popup's encoding. Isolated server: byte-exact delivery, nothing in other tabs, about 7 ms per key to 2 panes and 11 ms to 8. Untested in the WezTerm GUI and on Windows/WSL |
| Diff review (reviewr) | Cmd+Shift+V (Alt+Shift+V on Windows; R is the NVIDIA overlay's there) runs the `review` macro. reviewr's own toggle reviews the focused pane's live cwd, which is the primary checkout for an agent that only claimed a worktree, so the macro picks the repo itself: the focused pane's first `herdr-worktree` claim (what `$worktree` names), else its live cwd's worktree. It opens reviewr's `pane` entrypoint split right beside that pane with that cwd; pressed again, or from the review pane, it closes the space's reviewr panes, and on a pane with another target it replaces them. Panes are found by process argv, as reviewr's toggle and close find them, so those still close ours; closing drops unsent comments, as reviewr's toggle does. A claim never retargets an open pane, and reviewr's `W` switches worktrees inside it. Without the plugin the macro raises a Herdr notification pointing at BOM.md, since Herdr's own `plugin_action` key does nothing then and `config check` accepts it. reviewr also opens itself when Herdr creates or opens a worktree (`worktree.created`/`worktree.opened`, its `auto_open`), in a new space with no agent, where Send and last turn have nothing to follow; clone and fan-out leases are not Herdr worktrees, and `new_worktree` stays unbound because `[worktrees] directory` is one global root (`<dir>/<repo>/<branch>`), not each repo's `.worktrees`. Send pastes the comments, headed by the worktree path, into the agent of the review pane's space, or offers a picker for several, and refuses one at a permission prompt; upstream names Claude Code, Codex, OpenCode and Pi. Last turn follows the agents whose cwd is in the reviewed worktree, else every agent in the review pane's space, so a root-cwd agent's turns count only in its own space. OMP is listed through its `dotfiles:omp` reports, so Send should reach it, but that is unverified. `attach.py` writes `reviewr.toml` with the Herdr theme name on every refresh, and reviewr's config link follows it live. Isolated Herdr 0.9.5 with reviewr v0.49.0 on Mac: toggle open and close, the missing-plugin notification and a live dark/light repaint of a visible pane passed; on 2026-11-07 the claimed-worktree open, toggle off, replace, close from the review pane, Send to one agent and the picker for two, and last turn in the same space but not another passed with fake agents (`REVIEWR_HERDR_TEST_PLUGIN` runs the open and close in `tests/terminal/herdr_test.py`); Windows/WSL is unverified |
| Failed-pane retention | Unsupported and accepted; exited panes disappear, including nonzero exits. Native attention is not durable failed-process diagnostics; no retention wrapper is added |
| Image transport | Kitty adapter requests transport only for an explicit WezTerm host. Installed Herdr 0.9.5 and Chafa 1.18.3 rendered actual Mac one-shot/watch images and redrew after split/resize. Capability negotiation across mixed-host attachments remains unverified |
| Image acceptance caveats | One-shot was initially blank and displayed in a later capture after a pane snapshot read and another three-second wait; unproved under Herdr, but Chafa 1.18.3 writes nothing until its terminal probe gets a DA1 reply or times out after 5 s, so an unanswered probe would explain it. Ctrl-C in one-shot or watch exits 130 without a traceback and restores the tty, including when Chafa is interrupted mid-probe |
| Windows Terminal inline images | Unsupported and accepted; an external viewer is not inline-image parity |
| Multi-client focus | Native navigation is client-local; public API focus can redirect every attached client, accepted without a custom focus layer |
| Move-to-window | Cmd+Shift+N moves the pane into a new Herdr space in the same window, not a new GUI window: every window attaches to the same server and native navigation is per window, so open another window (Cmd+N) and switch to the space to see it separately. Cmd+Shift+B still breaks a pane out into a tab. Accepted difference from iTerm2 and the tmux/native backups |
| Embedded browser | Cmd+Shift+O (prefix+o) opens `terminal-browser` in its own tab of the focused pane's space and directory, launched with exact argv through the runtime plugin (`Client.open_tab` in `wsl/herdr_backend.py`, called from `wsl/herdr_commands.py`); Cmd+Shift+B still turns any pane into a tab. The upstream Herdr plugin is not used because it installs through a download script. The generated config states `kitty_graphics = true`, Herdr's default, because terminal-browser's Herdr adapter otherwise rewrites the config and reloads it. A missing binary exits 1 naming the Brewfile cask. Isolated Herdr 0.9.5: the tab launch keeps argv and cwd and focuses the new tab; the earlier split launch with terminal-browser 0.15.3 left the config untouched. Frame rate is the next row |
| Embedded browser frame rate | Accepted gap, measured 2026-11-07 with terminal-browser 0.15.3, Herdr 0.9.5 and WezTerm `20261010-083911-e2a98e1b` on an M4 Max, a full-window page animating every frame, isolated servers and config. Outside Herdr, terminal-browser picks file transport and writes 88-108 frames/s to WezTerm (WezTerm about 100% CPU). Inside Herdr it picks shared memory into Herdr, but Herdr re-sends the images to WezTerm as raw, uncompressed base64 (its client's temp-file path is allowlisted for local Ghostty only, `src/client/image_files.rs`); a pty relay in front of the Herdr client saw one file transfer at startup, then only inline images, 3.7-4.0 full images/s at about 75 MB/s, with WezTerm at about 120% CPU. Every terminal-browser setting lands there: through the relay, fps 15/20/30/60/display give 4.0/4.0/4.0/3.9/3.7 images/s (one earlier default run saw 0.4 at 8 MB/s); in Herdr's own counters, file and shared transport and the full, patched and animation presenters match auto at 4-5 frames/s sent, and inline transport caps terminal-browser itself at 5 frames/s. render.fps 30 only cuts terminal-browser CPU from about 145% to 38% (`BOM.md`). Without the relay, Herdr's server counters show about 45 frames/s for the first 8-10 s, then 4-5 for good; relayed runs did not reproduce that burst, so whether it reaches the screen is unverified. Not measured: iTerm2 (launching it starts the repo daemon) and Ghostty or kitty (not installed). Closing the gap needs a Herdr file or shared-memory path to WezTerm (WezTerm read and deleted all 467 synthetic full-window `t=t` temp-file frames), or opening the browser outside Herdr |
| Acceptance | Normal Mac app launch with the approved live links starts themed Herdr. Restarting the old GUI preserved all three tmux pane PIDs and process generations. Isolated dark/light rendering passed. Native Windows/WSL remains unverified |

### Original audit

Assessed 2026-11-06 against release v0.9.5, source commit `2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01`.
This historical assessment predates the accepted experimental default above; its gate list is not a claim of completed verification.
The scope is the functionality this repository uses from tmux, not every feature tmux offers.

**Verdict: a Herdr-default experimental branch is feasible; a complete parity-preserving cutover is not yet established.**
Core navigation and much of the scripting surface exist.
The difficult work is preserving process/worktree ownership, notification semantics, live-window behavior, terminal protocols and diagnostic retention, not writing TOML.
Typing broadcast and failed-process retention need upstream support or an explicitly accepted behavioral change.
Image transport through Windows Terminal and exact presentation remain additional gates.
Keeping tmux as the user's requested explicit backup is intentional; silently falling back to it would hide defects and route helpers to the wrong server.

### Evidence and limits

The downloaded macOS arm64 v0.9.5 binary matched the release asset's SHA-256:
`fb77c2232a05a8035421382c894392f4174e4e38a18e48af3dd0290157c3a7e2`.
The bundled JSON API reports protocol 22.
Source and schema inspection was pinned to that release, rather than assuming current website documentation describes the installed version.
During this original audit, no global package, agent integration, terminal configuration or live session was changed.

Disposable headless servers used a private HOME/config/state, `/bin/bash`, disabled update checks, no agent credentials and only synthetic commands.
All owned probe servers were stopped.

| Probe | Observed result |
|---|---|
| Config validation | accepted a direct keybinding, background shell command, popup command with percentage dimensions and Catppuccin theme; actual GUI key delivery was not tested |
| Split and staging | cwd with spaces/Unicode preserved; `focus=false` retained the original focus; `pane.send_text` did not execute the staged command; a separate Enter did |
| Process-preserving move | `pane.move` to a new workspace retained terminal ID and shell PID but changed the workspace-qualified pane ID |
| Exact argv launch | a locally linked plugin split launched a fixed Python entrypoint which exec'd an argv array supplied through request environment; spaces, Unicode, semicolon and literal `$()` survived without shell evaluation or focus theft |
| Attention metadata | a custom `result=error` token was retained; native `state=error` was rejected |
| Scrollback | `pane.read` capped a requested 100,000 lines at 1,000; `pane.selection.read` retrieved all 1,500 synthetic output rows from settled history without changing focus |
| Scrollback revision | `pane.read` returned revision 0; using that as selection `content_revision` returned `stale_content`; an atomic/concurrent-output export is not proven |
| Failed child retention | `exit 7` in a test shell removed its pane; later `pane.get` returned `pane_not_found`, unlike our tmux `remain-on-exit failed` policy |

These are API/process probes, not acceptance of WezTerm rendering, real agent status, terminal detach/reattach, clipboard, mouse, physical keys or Windows/WSL.
The plugin experiment proves an exact-argv mechanism, not production lease rollback, agent resume or plugin lifecycle safety.
No throughput, memory or multi-client performance claim was tested.

### Configuration and extension knobs

| Current mechanism | Herdr surface | Port consequence |
|---|---|---|
| `tmux.conf`, themes and `source-file` | TOML config, `HERDR_CONFIG_PATH`, XDG directories, `config check`, `server reload-config`; client-local presentation/key settings versus server-owned runtime settings | generate from existing palette and behavior owners; test client and server reload separately; do not assume unknown settings are rejected |
| `bind-key`, user keys and help | `[keys]` action fields, multiple bindings, prefix/direct/indexed chords, custom command descriptions | preserve behavior IDs from `shortcuts.lua`; replace the tmux-specific `ESC[9000+n~` transport, including WezTerm inherited shortcuts and WT macros |
| `run-shell` macros | `[[keys.command]]` with `type="shell"` for detached scripts, `"popup"` for modal commands, `"pane"` for temporary zoomed panes, or `"plugin_action"` | reuse Python/bash helpers rather than inventing a new macro language; scripts get socket, active pane/tab/workspace IDs and cwd |
| `display-menu` / `display-popup` | popup commands with cell/percentage geometry; plugin actions and help | fzf-backed selectors are portable; a popup has no pane ID, so use `HERDR_ACTIVE_PANE_ID` or plugin invocation context, never the currently focused pane after a delay |
| `set-hook` | locally linked plugin manifest with startup and lifecycle event commands; socket event APIs | use existing scripts as argv entrypoints; startup hooks are one-shot, not supervised daemons; distinguish plugin lifecycle events from the narrower stream subscriptions |
| Pane options / status formats | pane/workspace metadata tokens, sidebar token rules, tab renaming, window-title templates and `ui.tab_bar_right` command entries | enough for custom labels and attention metadata; not a general per-pane style API or an exact tmux status-format replacement |
| `split-window ... argv` | ordinary `pane.split` accepts cwd/env/focus/ratio, not argv; `plugin.pane.open` executes a manifest argv entrypoint with per-request env/cwd and split placement | use one audited launcher with owned launch receipts; `pane run` is text plus Enter into an existing shell and is not an acceptable replacement |
| `capture-pane`, `send-keys`, pane/process queries | JSON CLI/socket methods for read/selection, send-text/keys/input, layout, process info, focus, resize, move and close | reuse policy above narrow backend operations; explicit server plus terminal identity must survive pane-ID changes |
| General Lua-like callbacks / arbitrary input filters | no equivalent generic scripting runtime or per-keystroke broadcast hook found in v0.9.5's config, public API or plugin contract | plugins can call exposed operations, not add missing core input/rendering behavior |

A plugin launcher can keep arbitrary arguments out of the shell, but production must validate and consume its own launch receipt, preserve the requested cwd and verify the new process generation.
The probe's raw environment argv is not a production ownership protocol.
Plugin split creation currently starts at a half split; apply and validate the requested geometry afterward rather than assuming the normal split ratio parameter exists there.

### Base parity table coverage

The following rows cover the 21 behaviors in the main table, in the same order.
**Config** means exposed controls exist; **adapter** means repository code must change; **gap** means the current contract lacks an established equivalent; **verify** names a live acceptance gate.
None means implemented.

| Existing behavior | Candidate Herdr implementation | Assessment |
|---|---|---|
| Catppuccin theme, font, initial size and history | host retains font/frame/160x44; Herdr supports Catppuccin/custom colors and a byte-budgeted scrollback buffer | config + verify; the default 10 MB budget is not equivalent to tmux's 100,000-line limit |
| Inactive-pane dimming | active/inactive borders and theme surfaces exist, but no equivalent whole-pane/default-text dimming setting was found | gap; verify rendered behavior before accepting any substitution |
| Shared light/dark toggle | existing appearance file remains authoritative; Herdr custom light/dark themes, host appearance signals and reload | adapter + verify; update `wsl/appearance.py` and frontend reload routing without a second appearance store |
| Tab bar, pills, labels, badges and mouse behavior | top tab bar, rename/move, sidebar tokens and right-side commands | adapter + visual gaps; exact pill shapes, per-tab error fills, counts and stock tmux status mouse actions are not established by those APIs |
| Native title bar and resizable frame | keep WezTerm/WT host configuration; set a Herdr window-title template | config + verify |
| Left/right Option distinction | retain host mapping and pass ordinary Meta input through Herdr | host-owned + physical-key verification |
| OSC 52 clipboard writes | Herdr has clipboard handling; preserve the explicit host permission policy | verify on Mac and both Windows hosts; headless text staging does not prove clipboard delivery |
| Split, clone, fan-out, zoom and break-out | native split/layout/zoom/move plus the exact-argv plugin launcher; retain treehouse allocation/session-ownership rules | high adapter work; failures must never launch agents in the source checkout or reclaim adopted/dirty worktrees |
| Move a live pane to a new native window | move within a Herdr server is proven; launch a host window attached to the intended session/workspace | high-risk adapter; independent client focus, new ID resolution, failed host launch and existing-client behavior need proof; moving to another named server is not `pane.move` |
| Pane/tab close shortcuts | script graceful Claude/Codex exit, bounded wait and explicit close; retain host-specific confirmation policy | adapter + verify; native close alone does not implement the graceful-exit contract |
| Native window close detaches | Herdr server outlives its client | documented capability + live lifecycle verification |
| Broadcast typing | no synchronize-panes setting, broadcast method or equivalent raw-input plugin hook found | gap; a script that sends one prompt to multiple agents is not typing broadcast or its tab-switch auto-disable policy. Superseded by the popup relay under Accepted implementation decisions |
| Waiting/error/done tint, tab color, badge and notification | lifecycle reports plus custom error metadata, styling rules and existing notification hooks | high adapter work + presentation gaps; native states are idle/working/blocked/unknown, with done derived from unseen idle; do not mislabel errors as done |
| Jump waiting, then failed, then done | existing ordering policy over explicit metadata and pane focus APIs; Herdr has agent views and priority sorting | adapter; prove original age, source ownership and focus acknowledgement instead of trusting built-in priority to mean the same thing |
| Save full scrollback and copy `.handoff/` path | reuse destination/write/clipboard policy; selection API for history rather than capped `pane.read` | adapter + API gap; prove complete concurrent-output capture, final partial line and unchanged viewport/focus; settled-history probe is insufficient |
| Shortcut help | native help includes configured command descriptions; retain generated binding reference and host palette | config + tooling adapter; account for every existing behavior ID |
| Persistence and correct session reattach | named sessions/server persistence; repository attach policy picks the correct detached session/window | adapter + verify; process survival on client detach is distinct from layout/conversation restoration after server restart |
| Prune detached idle home shells | process/cwd queries and explicit close | adapter; must establish client attachment and idle ownership before pruning, not infer safety from a shell process name |
| Clickable files and URLs | host links, Herdr link activation/handlers, existing safe WSL openers | adapter + verify; resolve the actual inner pane cwd, not the outer shell's inherited cwd |
| Word-wise editing | retain host escape mappings; Herdr forwards input | physical-key and TUI verification on Mac/WSL |
| Shift+Enter in OMP | retain CSI-u host mapping and Herdr key decoding | real OMP and Windows host verification |

### Additional tmux contracts not represented by a single base row

| Contract / current owner | Port and acceptance requirement |
|---|---|
| All `User0` through `User45` routes in `wezterm/tmux/tmux.conf` | cover new/select/last/previous/next/reorder/rename/close tabs; pane focus/cycle/resize/pick/swap/split/clone/fan-out/zoom/break-out; broadcast; clear/search/page/copy/quick-select/export; agent jump; keep Cmd+9 meaning last tab, not simply ninth |
| Letter-based pane pick/swap, `wsl/select-pane.py` | native directional swap is insufficient; popup selector must pin originating client/pane and reject stale context; `q` remains cancel |
| Macro menu, file/URL/image pickers and zoxide workspace picker | port `wsl/quick-select.py` and `wsl/workspace.py` onto popup/context/list/focus APIs; retain candidate validation, safe openers and originating-client checks |
| Copy mode, search, paging, history clear and mouse selection | Herdr exposes copy/search/scroll/clear primitives; test actual key dispatch, scrollback capacity and the no-empty-selection clipboard regression |
| Failed command diagnostics, `wsl/tmux.conf` | `remain-on-exit failed` has no equivalent config found and the runtime probe removed the failed pane; upstream retention or a deliberately approved replacement is required |
| SIXEL preview, `wsl/inline-image.py` | Herdr documents Kitty graphics, including WSL/WezTerm; no supported SIXEL forwarding/rendering path was established; Windows Terminal does not expose that Kitty path; external viewing is not inline-preview parity |
| `skills/shared/scripts/side-pane.sh` | choose the actual inner backend before inherited WEZTERM/TMUX identity; preserve cwd, no-focus split, no-Enter staging, multiline rejection and safe close; runtime probe validates only the primitive operations |
| OpenCode resumed clone/fan-out | port `wsl/opencode_session_{owner,clone,fanout}.py` and `program_clone_lease.py` together; retain owner UID, process generation/TTY, service-home, session fork and lease rollback checks |
| Agent hooks and shared-service routing | update `wezterm/notify.sh`, `wsl/notify.sh`, `wsl/opencode/bootstrap-notify.js`, Codex/OMP routes and shell terminal-target publication; resolve each event's actual server/terminal, never a service's startup pane |
| Hook/config ownership | `harness/managed.json` and `harness/apply.py` remain the sole writers for owned agent config; Herdr's integration installer must not become a competing writer; distinguish session-resume hooks from status authority |
| Native WT title/taskbar/toast and focus freshness | reuse `wsl/toast_*`, `native-notify.py` and terminal identity policy where applicable; Herdr's toast alone does not prove host attention/acknowledgement parity |
| Setup, drift and activation | update Brewfile/WSL package facts, links, frontend selection, Windows profile macros, `components.json`, `dt`, binding generator/gap records and test-scope maps; no bootstrap or live link switch during the assessment |

### Intended branch architecture and lift

Use one selected multiplexer per host window, not nested Herdr/tmux.
Keep iTerm2 native behavior, Warp's existing scope and WezTerm's native escape hatch unchanged.
Herdr runs on macOS or inside WSL; a native Windows Herdr/PowerShell port is not needed for this migration.
Keep tmux installed/configured as an explicit backup with its existing tests.

Policy remains shared: palette, behavior IDs, agent-event meaning, worktree leases, process/session ownership, safe file opening and handoff destination.
Backend-specific code owns pane IDs, socket context, lifecycle operations, layouts, reads/input and client targeting.
Extract only those operations the two real backends need; do not create a general terminal framework or duplicate clone/notification implementations.
Retire the replaced default-selection and direct-call dispatch paths in the same slices that migrate their consumers; retain the tmux adapter, not a hidden fallback chain.
New skills: zero.

This touches more than 40 existing runtime/config/helper consumers plus installation, generated mappings and tests.
That is the existing dependency surface, not a claim that all those files need rewriting.
The 46 user-key routes are mostly mechanical; the ownership and lifecycle slices dominate the work.

| Implementation slice | Relative lift | Required exit evidence |
|---|---|---|
| Capability gates | blocking | decide or implement broadcast, failed-pane retention, image transport and exact status/presentation contracts before promising full parity |
| Backend selector, isolated attach and packaging | medium | explicit `herdr`/`tmux`/`native` selection; migrate persistent selector/legacy marker coherently; no live-session termination or silent backend substitution; missing Herdr leaves an actionable error and explicit backup launch |
| Keys, basic layout, themes and macro surface | medium | all 46 routes plus WSL prefix/Alt macros mapped; no accidental outer-host panes; generated references agree; popup context and reload tested |
| Identity, exact-argv launch, clone/fan-out and resumed sessions | high | real process/lease receipts; argv/cwd fidelity; stable terminal identity across moves; no same-checkout fallback; rollback preserves dirty/adopted resources; Mac and Linux process contracts |
| Hook routing, attention state and presentation | high | waiting/error/done ordering and clearing; stale/shared-service events rejected; managed integrations preserved; real agent approval/interruption/failure cycles |
| Selection, scrollback, safe openers, preview and side-pane helpers | medium to high | full-history export under output, clipboard only after successful write, literal staging, no focus theft, validated picker targets, image acceptance on both Windows hosts |
| Native window lifecycle, reattach, prune and multi-client behavior | high | moved pane retains process; windows navigate independently as intended; host launch failure preserves source; detached work survives; pruning never closes work |
| Cross-platform acceptance and default flip | high | Mac strict gate; WSL contracts; native Windows PowerShell/desktop verification; explicit tmux backup tested; change the branch default only after gaps are resolved or accepted |

Do not estimate this as a settings-only change or promise a calendar duration from the API inventory.
A basic Herdr-default navigation branch is much smaller than the requested parity-complete branch.
Keeping the backup does not satisfy missing behavior in the default.

### Verification to carry into implementation

Reuse `wezterm/tests/tmux_frontend_test.py` and `tmux_route_test.py` as contracts, while keeping their tmux coverage.
Add Herdr cases for the same behaviors rather than mocks which merely accept invented APIs.
Reuse `wsl/tests/test_program_clone_lease.py`, `test_fanout.py`, the OpenCode clone/session-fanout suites, `test_scrollback.py`, `test_quick_select.py`, `test_tmux_shortcuts.py`, `test_tmux_reattach.py`, `test_tmux_exit.py`, `test_tmux_style.py`, notification and appearance tests at their existing policy seams.
Carry `tests/skills_shared/side_pane_test.py`, `tests/terminal_bindings_test.py`, palette and suite-map checks through the migration.
Record new Herdr runtime suites in the scope map.

Use `tests/run.sh --changed` per slice and `tests/run.sh --strict` at integration.
Windows acceptance still requires `pwsh -File wezterm/tests/run.ps1` and the desktop probes on Windows; Mac tests cannot establish the `wsl.exe` boundary.
Physical keys, clipboard, mouse, images, theme rendering, independent native windows and real authenticated agent lifecycles remain separate interactive gates.

### Upstream evidence

Release and pinned API/config/plugin contracts:

- https://github.com/herdrdev/herdr/releases/tag/v0.9.5
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/src/config/model.rs
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/src/api/schema/panes.rs
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/src/api/schema/plugins.rs
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/src/app/api_helpers.rs
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/src/app/api/panes.rs
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/src/app/api.rs
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/docs/preview/website/src/content/docs/plugins.mdx
- https://github.com/herdrdev/herdr/blob/2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01/docs/preview/website/src/content/docs/windows-beta.mdx

Open compatibility reports are risk inputs, not locally reproduced failures:

- WezTerm color-response text entering shell input: https://github.com/herdrdev/herdr/issues/5842
- Current Devin UI missed by stock detection: https://github.com/herdrdev/herdr/issues/5648

## Checking parity

1. Open the terminals, press `Cmd+/` in each, compare the lists.
2. `iterm2/install.sh --check` for the iTerm2 half, `warp/install.sh --check` for Warp; WezTerm reloads on save and `wezterm/tests/run.sh` covers the Lua.
3. In iTerm2 and the explicit WezTerm tmux/native backups, `wezterm-notify waiting`, `error` and `done` should tint, color the tab and badge orange, red, green; Warp should show a desktop notification.
   In Herdr these helpers must do nothing; exercise real agent prompts and completions to check Herdr's native detection, attention and notifications instead.
   On Windows, use the desktop probe for the native backup and Windows Terminal notification paths.
   Existing WSL tint tests cover the explicit tmux backup, not Herdr.
4. On Windows, `pwsh -File wezterm/tests/run.ps1` covers the Windows-to-WSL crossing: argument quoting through `wsl.exe`, UNC files, Git, scrollback export, status files and the zsh hook.
   It cannot see key presses, rendering or toasts; check those by hand.
