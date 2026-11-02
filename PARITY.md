# Terminal parity

iTerm2 and WezTerm must behave the same; Warp (opt-in, Mac) matches where it can, and every behavior it cannot express is a Warp row under Gaps.
The [generated keybinding reference](docs/terminal-bindings.md) maps iTerm2 (Mac), WezTerm (Mac/Windows), Warp (Mac) and versioned Windows Terminal defaults. Native definitions in `iterm2/lib/iterm_profile.py`, `wezterm/lib/shortcuts.lua` and `warp/lib/warp_config.py` own configured shortcuts and their stable behavior IDs; `Cmd+/` (Alt+/ on Windows) shows the configured helper. Run `python tools/terminal_bindings.py --check` to reject stale output. Inherited defaults and unverified mappings are labeled explicitly.
This table covers behaviors, where each half lives, and the gaps.
A change to one column is not done until the other columns are updated or a gap row is added.

| Behavior | iTerm2 | WezTerm (Mac) | WezTerm (Windows) | Warp (Mac) |
|---|---|---|---|---|
| Theme Catppuccin Mocha, JetBrainsMonoNF 14, 160x44, 20k scrollback, opaque | `profile()` in `iterm_profile.py` | `look.lua` | same | `PALETTE` and `SETTINGS` in `warp_config.py`; background is Mocha's mantle `#181825` under Warp's block chrome; scrollback is per block at Warp's default |
| Inactive panes dim | `PREFERENCES` whole-pane overcast 0.28, also on background windows; daemon deepens to 0.36 while another app is in front | `look.lua` `inactive_pane_hsb` brightness 0.45, saturation 0.7, panes only | same | `should_dim_inactive_panes`, Warp's one fixed strength (no amount setting), panes only |
| Tab bar always dark, no native window tabs | `PREFERENCES` (`TabStyleWithAutomaticOption`, `AppleWindowTabbingMode`) | `look.lua` `use_fancy_tab_bar=false` | same | Warp's own tab bar in the theme's colors |
| Native title bar and resizable frame above terminal tabs | profile `Window Type=0`, dark non-compact theme | `look.lua` `TITLE\|RESIZE\|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR`, no traffic-light offsets | `look.lua` `TITLE\|RESIZE`, OS-owned caption buttons | Warp's own window chrome |
| Left Option sends Esc+, right Option types symbols | profile `Option Key Sends 2`, `Right Option Key Sends 0` | WezTerm defaults | Alt handles Cmd actions; Ctrl supplies word editing | `extra_meta_keys` left Option only |
| OSC 52 clipboard writes allowed | `PREFERENCES` `AllowClipboardAccess` | default | default | `osc52_clipboard_access = "write_only"` |
| Split, clone into a new worktree, fan out to a grid, zoom, break out | key map + daemon RPCs `bootstrap_clone_*`, `bootstrap_fan_out` | `panes.lua`, `shortcuts.lua` | Alt variants, see `shortcuts.lua` | split and zoom are Warp defaults; the rest is a gap |
| Move the active pane into a new window, keeping its session | native `Move Session to Window` menu action | `pane:move_to_new_window()`, also in the command palette | same | gap (drag only) |
| Pane/tab close shortcuts | stock iTerm2 confirmation behavior | `panes.lua`, `shortcuts.lua`: immediate, including the last pane/tab | same, translated shortcuts | Cmd+W Warp default, Cmd+Shift+W `BINDINGS`; Warp's own confirmation |
| Native window close confirmation | stock iTerm2 behavior | `session.lua`: prompts for live local panes; mux windows safely detach without prompting | `session.lua`: prompts, including idle shells | Warp's own confirmation |
| Broadcast typing to every pane in the tab | native menu action | `broadcast.lua` | same | Warp's input sync on Cmd+B (`BINDINGS`) |
| Agent waiting (orange) / failed (red) / done (green): pane tint, tab color, badge, notification | `notify.sh` OSC 11 + Session Status + datagram to daemon | `notify.sh` OSC 11 + SetUserVar; `agent_status.lua` | WezTerm WSL panes: `notify.sh` hands off to `wsl_bridge.py` (status file + tint); PowerShell panes: `notify.ps1` status files, no tint. Windows Terminal WSL panes: native title + OSC 9;4 taskbar progress; no dynamic tab tint/color or badge | Warp's own agent hooks: needs-attention and task-completed toasts plus the tab activity dot (`SETTINGS` pins them on) for Claude Code, Codex and Gemini; `notify.sh` OSC 777 toast for everything else; no tint, no red, no badge (gap) |
| Jump to the next agent that needs you: waiting, then failed, then done | daemon RPC `bootstrap_jump_agent` | `agent_status.lua` | Alt+Shift+A | Cmd+Shift+A opens Warp's agent panel, a picker listing each CLI agent session and whether it is blocked (`BINDINGS`); Ctrl+Tab walks the tab bar in order (`SETTINGS`). No status-ordered jump (gap) |
| Save pane scrollback to `.handoff/` and copy its absolute path | `bootstrap_save_scrollback` on Cmd+Shift+S sends OSC 52; managed `AllowClipboardAccess` must be enabled | `export.lua` on Cmd+Shift+S uses the GUI clipboard API | Alt+Shift+S; clipboard contains the pane filesystem's path, including Linux paths for WSL | gap |
| Shortcut help | daemon RPC `bootstrap_shortcut_help` on Cmd+/ | `shortcuts.lua` palette on Cmd+/ | Alt+/ | Warp's keyboard shortcuts panel on Cmd+/, in Warp's action names |
| Panes survive closing the window | n/a (iTerm2 keeps sessions) | mux server, `session.lua`; idle tabs pruned on attach by `prune.lua` | no mux persistence; confirming a window close terminates its panes | not managed |
| Idle shells left behind get cleaned up | n/a | `prune.lua`: bare shells in `$HOME` killed on attach | `idle_windows.lua`: an unfocused window of bare shells (WSL zsh at its prompt per `wsl.zsh`'s `busy` record; PowerShell/cmd with no child), idle 30 min without a break, closes itself; never the last window | n/a |
| Clickable file paths and URLs | stock Semantic History | `links.lua`, Cmd+click | `links.lua`, Alt+click; Linux files use Code WSL remote paths | Warp built-in, not managed |
| Word-wise editing (Opt+arrows, Opt+Backspace, Cmd+Backspace) | key map `_escape("b")`, `_escape("f")`, hex sends | `shortcuts.lua` | Ctrl+arrows in WSL zsh; Ctrl+Backspace; Alt+Backspace | Warp's input editor; full-screen apps get Warp's encodings (gap) |
| Shift+Enter inserts a newline in OMP | key map CSI-u `[13;2u` | `shortcuts.lua` | same | `CSI 13;2u` only once the app enables the kitty keyboard protocol |

## Wave trial (Windows and Mac)

Wave is an opt-in native frontend alongside the existing terminals: a WSL connection on Windows, the local shell on Mac.
The generated shortcut reference includes `wave-windows` and `wave-mac` from pinned v0.14.5 source; no Wave GUI behavior has been accepted automatically.
The table below applies to both platforms except where a row says otherwise.
The Mac column is verified live key by key (`tools/wave-mac-reference.json`); the Windows column is release-source evidence only.
Mac differs in chords (Cmd for Alt), local-shell startup through `zsh/zshrc`, and the shell-side Option+arrow bridge.
Mac-only gaps: Cmd+Shift+A opens Wave AI instead of jumping to an agent, and Cmd+Backspace delivers plain DEL.
Installation, commands, rollback and the manual checklist live in `wave/README.md`.

| Behavior | Wave 0.14.5 trial | Evidence or gap |
|---|---|---|
| Native WSL terminal and same-directory shell | Explicit `wave shell --block UUID`, inside the same WSL connection, creates a block using the source process's OS cwd | Ownership checks and isolated PTYs tested; actual native child cwd remains manual acceptance; creation focuses the new block |
| Leased clone and fan-out | Refused before allocation | `wsh run` copies the source Wave identity/authentication environment into children; supported CLI lacks a safe sanitized-start operation; no tmux substitution |
| Layout | Native Alt+D / Alt+Shift+D splits; magnify Alt+M | Inherited defaults; adapter shell creation cannot promise directional placement or an equivalent grid |
| Broadcast input | Native Ctrl+Shift+I multi-input for basic terminal blocks | Source evidence only; actual full-screen agent behavior pending |
| Attention | Explicit targeted waiting/error/done badges, with waiting highest priority; processing/idle/clear clear | Upstream tab-header rollup and clear-on-focus are source-backed, awaiting native acceptance; no adapter pane/tab tint, toast, persisted event age or status-ordered navigation |
| Agent jump | No adapter equivalent | Alt+Shift+A toggles Wave AI; major keys are hardcoded |
| Handoff | `wave export --block UUID` saves retained scrollback and requests raw Linux path clipboard delivery through the verified source PTY | No shortcut while an agent occupies the block; no lifetime-transcript guarantee or clipboard acknowledgment |
| Retained history | Configured 20,000 lines, supported by source cap of 50,000 | Older smaller-cap documentation does not match v0.14.5; retention is not persistence |
| Local/WSL restart survival | No claim | Durable sessions apply to supported SSH connections, not restart survival for this WSL trial |
| Full-screen agent input | Shared zsh environment plus configured bracketed paste and Shift+Enter behavior | CLI agents, multiline paste, Ctrl+C, selection, copy/paste and word editing require manual acceptance |
| Preview and images | Wave's upstream viewers | No adapter image/path click equivalence or automatic acceptance claimed |
| Resumed sessions | No clone replay | Clone is refused for every agent before allocation; native session resumption remains an agent operation |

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

## Which agents flag

Every flag goes through `wezterm-notify waiting|error|done` (`notify.ps1` on Windows), so the terminal side is the same for every agent; what differs is which agent events are wired. In Warp the script only posts a desktop notification (OSC 777), subject to Warp's Notifications setting.
A missing cell is a known gap, not a bug in the terminal half.
Warp adds its own layer on top: it installs hooks into Claude Code, Codex and Gemini itself and raises needs-attention (waiting) and task-completed (done) toasts and a tab activity dot from them. There is no failed event, and opencode and OMP are outside that list.

| Agent | waiting (orange) | error (red) | done (green) | Wired by |
|---|---|---|---|---|
| Claude Code | `Notification` hook (permission, elicitation and agent-input prompts; not `idle_prompt`) | `StopFailure` hook | `Stop` hook | `agent-hooks.sh` (Mac), `install.ps1 -AgentHooks` (Windows) |
| opencode TUI | `permission.asked`, `form.created` | `session.execution.failed` | `session.execution.succeeded`, top-level session only | `wezterm/opencode/wezterm-notify.js`; `opencode run`, IDE sessions and interrupted runs flag nothing |
| Codex | none: `notify` has no approval event | none: no failure event | `agent-turn-complete` | `wezterm-notify-codex` in `~/.codex/config.toml` `notify` |
| OMP | none | none | none | not wired |
| Gemini, Cursor | none | none | none | not wired |

Nothing flashes: a flag is a static fill until the pane is focused in a focused window.
Claude's idle notification is not wired: it fires about a minute after the agent stops and does not request input, so a plain question stays green (done) rather than flagging orange late.

## Gaps

| Behavior | Missing in | Why |
|---|---|---|
| Pick a pane by letter (Cmd+J), swap with a pane by letter (Cmd+Shift+J) | iTerm2 | no such action in iTerm2; `GAPS` in `iterm_profile.py` |
| Clone, fan-out, jump, save scrollback, help | iTerm2 until the Python runtime is installed | the daemon provides them; one-time GUI install |
| Background windows dim, and dimming deepens while another app is in front | WezTerm | window-level dimming needed `set_config_overrides`, which reloads the config and stalled the GUI (see `look.lua`) |
| Window movement only from the native title bar | WezTerm | blank/status areas of its tab strip still start a window drag upstream, even with `TITLE`; no config switch disables that path |
| Drag tabs to reorder them | WezTerm | use Move tab left/right shortcuts instead; iTerm2 supports tab dragging |
| Move a whole split tab into a new window, or drag a tab out | WezTerm | no direct whole-tab move API or tab tear-off; move the active pane instead; iTerm2 has `Move Tab to New Window` |
| Immediate pane/tab close shortcuts | iTerm2 | this policy change is WezTerm-only by request; iTerm2 retains its confirmation behavior |
| Immediate tab close through mouse/context menus | WezTerm | built-in paths still request confirmation upstream; use the configured close shortcuts |
| Dynamic per-tab agent tint, tab color and badge | Windows Terminal | A native `setTabColor` action and color picker can change a tab, but applications cannot set its color through escape sequences. Agent status uses native title and OSC 9;4 progress instead; there is no per-agent tab color, pane tint or badge ([actions](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/actions), [Terminal tips](https://learn.microsoft.com/en-us/windows/terminal/tips-and-tricks)) |
| Cmd+Option arrow pane focus as one modifier swap | Windows | Alt+Ctrl+Shift, because Alt+Ctrl is resize (Cmd+Ctrl) |
| Left/right Option distinction and Option text symbols | Windows | Alt does Cmd's job; Ctrl does word editing |
| zsh and TUI Meta keys Alt+F/D/T/W/C (word forward, kill word, transpose, copy, fzf cd) | Windows | Alt+letter runs the Cmd action; use Ctrl+arrows, Ctrl+Backspace, and Ctrl+Alt+C for fzf cd |
| Panes survive closing the window | Windows | the WSL domain runs over ConPTY with no mux server |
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

Windows Terminal uses `windows/terminal.json` with WSL/tmux macros; native
WezTerm uses `wezterm/lib/` with the WSL bridge. Linux process identity, lease
allocation and session guards are shared in `wsl/`. The native GUI adapters own
their layouts, rather than reproducing tmux's window model.

Run `pwsh -File windows/tests/run.ps1 -AllFrontends` for the combined offline
gate. Shared Linux contracts run once; native transport contracts run for each
frontend. The opt-in [desktop probe](tests/terminal/README.md) uses one set
of scenarios, independent PTY receipts and owned-window screenshots for both.
Neither gate establishes physical keyboard/mouse acceptance or an authenticated
agent's complete approval/composer lifecycle.

| Remaining difference | Current behavior |
|---|---|
| Resumed OpenCode clone/fan-out | WSL/tmux has the owned session-fork transaction. Native WezTerm rejects direct resumed-session replay; its fresh-program leases do not establish resumed-session parity. |
| Fan-out worktree ownership | Solved on 2026-10-28: every frontend leases one worktree per program cell, the clone contract. iTerm2 `FanOutTests` and WezTerm `logic_test.lua` F1..F7 assert it under `pane.fan_out`. |
| Later fan-out allocation failure | Mac (both frontends) keeps the grid: a cell the pool cannot serve opens a plain shell in the source folder and the reason is shown once; no cell ever relaunches the agent in the checkout. Native Windows WezTerm retains already launched children and returns the unspawned owned allocation. tmux attempts rollback of its owned transaction. |
| Processing status | The shared hook's observed processing title passes in both native desktop sequences. WezTerm uses OSC 1 tab titles to survive ConPTY's synthetic process-title updates, but a native console title command can replace the title until the bridge republishes it. This verifies hook projection; real-agent lifecycle acceptance remains separate. |
| Background waiting attention | Focused WezTerm panes acknowledge waiting immediately. The Windows desktop probe exercises a background waiting hook on both frontends and captures the app/taskbar. Windows Terminal exposes title/progress and has no dynamic tint/badge; inspect screenshots for native appearance. |
| Rename chord | Solved on 2026-10-27: the tab rename chord moved to Cmd/Alt+Shift+L because the NVIDIA overlay registers Alt+R and Alt+Shift+R globally (RegisterHotKey wins before WezTerm; the identical binding opens the renamer on every unclaimed key). Rename on WezTerm stays chord-only: its tab bar dispatches no mouse events, so iTerm2's double-click rename has no equivalent (upstream wezterm#4795). |
| Diagram preview | Production SIXEL image transport reaches both native renderers. The installed `/diagram` skill's side-pane preview remains macOS-specific. |
| Image appearance | Balanced-quadrant screenshot checks reject clipped output. Resizable tmux preview is verified with Windows Terminal plus tmux 3.6a and with WezTerm; direct native image presentation and `/diagram` integration need separate acceptance. |

## Checking parity

1. Open the terminals, press `Cmd+/` in each, compare the lists.
2. `iterm2/install.sh --check` for the iTerm2 half, `warp/install.sh --check` for Warp; WezTerm reloads on save and `wezterm/tests/run.sh` covers the Lua.
3. `wezterm-notify waiting`, `error` and `done` from a pane in each Mac terminal; iTerm2 and WezTerm should tint, color the tab and badge orange, red, green; Warp should show a desktop notification. On Windows, run the desktop probe: WezTerm should retain its background tint/badge until focus, while Windows Terminal uses title/progress without a dynamic tint/badge.
4. On Windows, `pwsh -File wezterm/tests/run.ps1` covers the Windows-to-WSL crossing: argument quoting through `wsl.exe`, UNC files, Git, scrollback export, status files and the zsh hook.
   It cannot see key presses, rendering or toasts; check those by hand.
