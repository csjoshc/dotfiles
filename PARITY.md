# Terminal parity

iTerm2 and WezTerm must behave the same; Warp (opt-in, Mac) matches where it can, and every behavior it cannot express is a Warp row under Gaps.
WezTerm uses tmux by default on Mac and Windows. On Windows the server runs inside the configured WSL distro. The `native` marker in the WezTerm config directory selects the native fallback after a restart. See [tmux backend](#tmux-backend).
The [generated keybinding reference](docs/terminal-bindings.md) maps iTerm2 (Mac), WezTerm (Mac/Windows), Warp (Mac), Orca (Mac) and versioned Windows Terminal defaults.
Native definitions and Orca's authored preset/plugin manifest own the configured shortcuts; inherited defaults and unverified mappings are labeled explicitly.
Run `python tools/terminal_bindings.py --check` to reject stale output.
This table covers behaviors, where each half lives, and the gaps.
A change to one column is not done until the other columns are updated or a gap row is added.

Orca is an opt-in macOS migration under validation, not yet a Dock-accepted replacement.
Keep-or-remove review: **2026-11-19**.
The accepted layout constraint is one worktree per tab's panes; leased agent clones open in separate Orca workspaces.
A cwd change does not change a pane's workspace, branch or file context.
Treehouse remains the lease allocation/cleanup owner; uncertain launches retain their leases for inspection rather than falling back to the source checkout.

The first-party plugin requires the patched native host in [the build recipe](orca/BOM.md#experimental-mac-native-build), not the stock cask.
It uses permission-checked host APIs for terminal ownership, geometry, retained text and desktop controls, and the exact hosting app/profile for CLI operations.
It refuses unverified or remote process ownership.
The native patch separates external hook ownership from status ingestion for Claude-family, Devin, Codex, OpenCode variants and OMP; `harness/` still owns agent-config registrations.

Isolated actual-app checks establish plugin loading, directional focus, live broadcast, shared appearance, shell clone cwd preservation, a 2×2 shell grid and a synthetic agent launched in a real distinct Treehouse lease.
Actual PTY events establish Claude waiting/failure/done and Devin waiting/done, with foreign, stale and unauthenticated events refused.
These are synthetic fixtures, not authenticated agent permission/session tests.
Normal-profile source reconciliation, native-focus UAT and Dock-launched acceptance remain required before claiming replacement parity.

## Orca preview preferences

`orca/settings.json` and `orca/keybindings.json` describe the supported macOS preference subset.
They select blank shells for new terminals, but contain no credentials, agent permissions or worktree ownership.
`orca/plugin/orca-plugin.json` owns the macro bindings and required capabilities.
Use the key-level migration procedure in [orca/BOM.md](orca/BOM.md), not a profile database copy.
The existing iTerm2, WezTerm and Warp configurations are unchanged.

| Behaviour | Orca preview |
|---|---|
| Terminal appearance | Catppuccin Mocha / Latte, with the same darkened Latte ANSI accents and cursor as iTerm2; JetBrainsMono NF Medium, 14 pt; opaque, 20k rows of scrollback |
| Inactive panes | Opacity 0.72; comparable to iTerm2's 28% dimming, not equivalent to its background-window overcast or WezTerm's brightness/saturation |
| Option keys | Left Option is Alt; right Option retains symbol input |
| Next / previous tab | Cmd+Right / Cmd+Left, across tab types in the active split group |
| Select tab | Cmd+1-9; workspace selection moves to Ctrl+1-9 so the shortcuts do not collide |
| Rename / close tab | Cmd+Shift+L / Cmd+Shift+W |
| Split right / down | Native Cmd+D / Cmd+Shift+D |
| Next / previous pane | Native Cmd+] / Cmd+[ |
| Zoom / close pane | Native Cmd+Shift+Return / Cmd+W; Orca's confirmation behaviour is retained |
| Search / clear / copy / paste | Native Cmd+F / Cmd+K / Cmd+C / Cmd+V |

The plugin adds clone/fan-out, ordered agent jump, retained-scrollback handoff, live broadcast, directional focus/resize, pane-to-tab, pane picker, tab reorder, terminal font controls, fullscreen and native shortcut help.
The shared appearance command reads/writes the same `XDG_STATE_HOME` state as the other terminals.
The preset clears conflicting native actions; load both the preset and plugin, not either alone.
The generated reference owns the exact chord table.

Remaining differences and acceptance gaps:
- Actual installed Mac use exposed a clone/fan-out failure: the bridge cannot inspect the protected `/usr/bin/login` parent of the user shell.
  The isolated tests bypassed that launcher; Cmd+E, Cmd+Shift+E and Cmd+Shift+G are not accepted as working.
  Cmd+Shift+T is user-confirmed working; this does not establish the other commands.
- Cmd+Shift+N may move the existing pane to a new tab instead of a new window under the accepted adaptation, but it currently still opens native new-worktree creation.
  The plugin's existing pane-to-tab binding is Cmd+Shift+B.
- `dt` discovers optional setup on Mac, Windows and WSL/Linux; the custom plugin/native patch is Mac-tested only, not a verified Windows/WSL port.
- Agent clone starts a verified command in a fresh lease, not a proven fork of an existing conversation; unsupported saved-session forms refuse.
- Scrollback export captures bounded retained normal-screen display text, including its last unfinished row, not complete process history.
  Remote, alternate-screen and unverifiable attachments refuse.
- Pane-to-window, pane swaps, copy mode, quick-select and idle-shell cleanup are unsupported.
- Native Cmd+W confirmation remains; the unbound graceful-close command only has verified Claude/Codex exit forms.
- New-window behavior, fixed initial geometry, word-editing encodings, restoration, status tint equivalence and authenticated agent workflows still need acceptance.
- The local patch must be retained/rebased when upgrading Orca; a stock update does not carry these native APIs or external ownership rules.

## Existing terminal behaviour

| Behavior | iTerm2 | WezTerm (Mac and Windows, tmux default) | WezTerm (Mac, native opt-out) | WezTerm (Windows, native fallback) | Warp (Mac) |
|---|---|---|---|---|---|
| Theme Catppuccin Mocha, or Latte with its accents darkened to 4.5:1 (`latte_ink`) in light mode (`theme/palette.json`, enforced by `tests/repo/palette_test.py`), JetBrainsMonoNF 14, 160x44, 20k scrollback, opaque | `profile()` in `iterm_profile.py` | `look.lua`; tmux history 100k (`wsl/tmux.conf`) | `look.lua` | same | `PALETTE` and `SETTINGS` in `warp_config.py`; background is Mocha's mantle `#181825` under Warp's block chrome; scrollback is per block at Warp's default |
| Inactive panes dim | `PREFERENCES` whole-pane overcast 0.28, also on background windows; daemon deepens to 0.36 while another app is in front | tmux `window-style`: opaque `#11111b` background and dim default text against the translucent active pane (`bg=terminal`); colored text keeps full brightness (gap below) | `look.lua` `inactive_pane_hsb` brightness 0.45, saturation 0.7, panes only | same | `should_dim_inactive_panes`, Warp's one fixed strength (no amount setting), panes only |
| Light mode: Cmd+Shift+T flips every terminal, its tab bar, agent pane tints and the prompt between Mocha and Latte; one word in `~/.local/state/dotfiles/appearance` (`XDG_STATE_HOME`) is the shared state, so either terminal's toggle reaches the other | daemon RPC `bootstrap_toggle_appearance` rewrites the Dynamic Profile through the generator `install.sh` uses, sets the tab style and repaints tints; it catches up with a WezTerm toggle when iTerm2 gains focus | `look.lua` toggle and reload; `tmux_frontend.lua` re-sources `wezterm/tmux/theme-light.conf` or `theme-dark.conf`, which `tmux.conf` also picks at server start; `wsl/notify.sh` takes the tint from the theme | `look.lua`, watching the state file | `look.lua`, polling the WSL state; bridge notifications use the matching tint | gap |
| Tab bar dark (light in light mode), no native window tabs | `PREFERENCES` (`TabStyleWithAutomaticOption` via `preferences()`, `AppleWindowTabbingMode`) | tmux status line at the top: plain tmux formats draw the same pills, colors, icons and `·N` pane count (`@bar_` options in `wezterm/tmux/tmux.conf`); no hover color; `wezterm/tmux/bar.py` sets the `repo@branch` label, so a cd or branch switch shows on the next 5 s tick (tmux has no cwd event); each pill is a tmux window range, so stock tmux status bindings also apply: click selects, scroll switches tabs, Ctrl+click swaps a tab with the current one, and right-click opens tmux's window menu, whose Kill skips `close-pane.sh`'s graceful agent exit | `look.lua` `use_fancy_tab_bar=false` | same | Warp's own tab bar in the theme's colors |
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
| Word-wise editing (Opt+arrows, Opt+Backspace, Cmd+Backspace) | key map `_escape("b")`, `_escape("f")`, hex sends | `shortcuts.lua` sends bytes through tmux; Windows uses the Ctrl and Alt bindings listed for native fallback | `shortcuts.lua` | Ctrl+arrows in WSL zsh; Ctrl+Backspace; Alt+Backspace | Warp's input editor; full-screen apps get Warp's encodings (gap) |
| Shift+Enter inserts a newline in OMP | key map CSI-u `[13;2u` | `shortcuts.lua` CSI-u, kept by tmux `extended-keys` | `shortcuts.lua` | same | `CSI 13;2u` only once the app enables the kitty keyboard protocol |

## Opt-in frontends: keep or remove

Every frontend adds a column here, a target in the binding reference and a test suite, so an opt-in one carries a review date.
iTerm2 and WezTerm are the supported pair and have none; Wave was removed on 2026-11-02 (`docs/decisions.md`).

| Frontend | Review by | Keep only if, at that date | Otherwise |
|---|---|---|---|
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

## Which agents flag

Every flag goes through `wezterm-notify waiting|error|done` (`notify.ps1` on Windows), so the terminal side is the same for every agent; what differs is which agent events are wired. In Warp the script only posts a desktop notification (OSC 777), subject to Warp's Notifications setting.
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
| Inactive panes dim colored text (`inactive_pane_hsb`) | WezTerm tmux default | WezTerm sees one pane, so its HSB never applies; tmux restyles only default colors, so colored output stays bright in inactive panes |
| Border along the window edge around the active pane | WezTerm tmux default | tmux draws borders only between panes; the active pane is marked by its lighter background, blue label and blue shared edges |
| Active-pane label in the tab pill caps on the bottom pane edge | iTerm2, Warp, Windows Terminal | the WezTerm tmux config draws it with `pane-border-format`; iTerm2 keeps its own pane title placement, and parity is not required for this look |
| Hover color on tabs | WezTerm tmux default | the tmux status line has no hover state |
| Light mode (Cmd+Shift+T) | Warp; Windows Terminal full-screen apps | Warp has no built-in theme toggle. Windows Terminal sends Alt+Shift+T to the WSL shell or tmux; a full-screen app receives it instead. |
| Live light-mode switch from WezTerm to iTerm2 | iTerm2 | the daemon reads the state file when iTerm2 gains focus, not on every write; an unfocused iTerm2 window keeps the old colors until then |
| Relative Cmd/Alt+click paths after `cd` without refocusing | WezTerm tmux default | tmux does not pass a pane's own OSC 7 through; the frontend sends the pane directory on focus only |
| OpenCode resumed-session clone and fan-out | WezTerm Mac tmux default (unverified) | ported through `wsl/procinfo.py` but not run live on Mac; macOS hides the environment of Apple platform binaries, so the service-home check fails closed there |
| WezTerm tmux presentation | iTerm2, Warp, Windows Terminal | WezTerm translates its shortcuts to tmux user keys and renders the shared tmux status line. Windows Terminal has its own native presentation and uses the shared WSL macros. |
| Background windows dim | WezTerm tmux default | same as the native WezTerm gap above |
| Pick a pane by letter (Cmd+J), swap with a pane by letter (Cmd+Shift+J) | iTerm2 | no such action in iTerm2; `GAPS` in `iterm_profile.py` |
| Clone, fan-out, jump, save scrollback, help | iTerm2 until the Python runtime is installed | the daemon provides them; one-time GUI install |
| Background windows dim, and dimming deepens while another app is in front | WezTerm | window-level dimming needed `set_config_overrides`, which reloads the config and stalled the GUI (see `look.lua`) |
| Window movement only from the native title bar | WezTerm | blank/status areas of its tab strip still start a window drag upstream, even with `TITLE`; no config switch disables that path |
| Drag tabs to reorder them | WezTerm | use Move tab left/right shortcuts instead; iTerm2 supports tab dragging |
| Move a whole split tab into a new window, or drag a tab out | WezTerm | no direct whole-tab move API or tab tear-off; move the active pane instead; iTerm2 has `Move Tab to New Window` |
| Immediate pane/tab close shortcuts | iTerm2 | this policy change is WezTerm-only by request; iTerm2 retains its confirmation behavior |
| Tab label `<agent> · repo@branch · task`, or `<agent> · <folder> · task` outside a repo | iTerm2 | iTerm2 shows its own session title; the label is built in `agent_status.lua` from the pane's process, cwd and Git |
| Agent exits before its pane closes | iTerm2, Warp, WezTerm tab and window close | iTerm2 would need Cmd+W bound to a daemon RPC, and a stopped daemon (the RPC keys do nothing until it starts) would leave Cmd+W dead; its native close still asks first when a job runs. WezTerm covers the pane shortcut only |
| Immediate tab close through mouse/context menus | WezTerm | built-in paths still request confirmation upstream; use the configured close shortcuts |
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
WezTerm uses `wezterm/tmux/` in its WSL domain by default and retains the native WSL bridge in fallback mode.
Both use `wsl/` for Linux process identity, leases and session guards.

Run `pwsh -File windows/tests/run.ps1 -AllFrontends` for the combined offline
gate. Shared Linux contracts run once; native transport contracts run for each
frontend. The opt-in [desktop probe](tests/terminal/README.md) runs the same scenarios with independent PTY receipts and owned-window screenshots for Windows Terminal and native WezTerm.
The opt-in tmux GUI test exercises a real WezTerm window moving a live WSL pane into a new window, with the same pane ID and shell PID.
Physical keyboard and clipboard delivery and an authenticated agent's full approval lifecycle still need interactive verification.

| Remaining difference | Current behavior |
|---|---|
| Resumed OpenCode clone/fan-out | WSL/tmux has the owned session-fork transaction. Native WezTerm rejects direct resumed-session replay; its fresh-program leases do not establish resumed-session parity. |
| Fan-out worktree ownership | Solved on 2026-10-28: every frontend leases one worktree per program cell, the clone contract. iTerm2 `FanOutTests` and WezTerm `logic_test.lua` F1..F7 assert it under `pane.fan_out`. |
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
| Switch | `native` marker in the WezTerm config directory or `WEZTERM_FRONTEND=native` / `WEZTERM_FRONTEND=tmux` (`tmux_frontend.enabled`). Restart WezTerm to switch. |

Tests: `wezterm/tests/tmux_frontend_test.py` (switch, key map agreement, tab bar rules, sessions) and `wezterm/tests/tmux_route_test.py` (notify route).
The native Windows runner also calls `wezterm/tests/windows_tmux_test.py` and `wezterm/tests/tmux_wsl_test.py`. The native mux suites pin `WEZTERM_FRONTEND=native`.

## Checking parity

1. Open the terminals, press `Cmd+/` in each, compare the lists.
2. `iterm2/install.sh --check` for the iTerm2 half, `warp/install.sh --check` for Warp; WezTerm reloads on save and `wezterm/tests/run.sh` covers the Lua.
3. `wezterm-notify waiting`, `error` and `done` from a pane in each Mac terminal; iTerm2 and WezTerm should tint, color the tab and badge orange, red, green; Warp should show a desktop notification. On Windows, use the desktop probe for the native fallback and Windows Terminal notification paths. The WSL test verifies waiting/error tint and clear state on the default WezTerm tmux server.
4. On Windows, `pwsh -File wezterm/tests/run.ps1` covers the Windows-to-WSL crossing: argument quoting through `wsl.exe`, UNC files, Git, scrollback export, status files and the zsh hook.
   It cannot see key presses, rendering or toasts; check those by hand.
