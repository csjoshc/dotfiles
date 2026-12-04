# Terminal parity

iTerm2 and WezTerm must behave the same.
WezTerm defaults to Herdr on Mac and Windows; Windows runs the server inside WSL.
Explicit `WEZTERM_FRONTEND=tmux|native` backups and the persistent `frontend` file remain available; the old `native` marker is honored when no selector file exists.
Restart WezTerm after switching; never terminate servers holding work.
Herdr owns detection, attention ordering and notifications, not the custom tint/error/age policy of the backups.
The accepted differences and incomplete cross-platform acceptance are recorded below.
The [generated keybinding reference](docs/terminal-bindings/index.md) maps iTerm2 (Mac) and WezTerm (Mac/Windows). Native definitions in `iterm2/lib/iterm_profile.py` and `wezterm/lib/shortcuts.lua` own configured shortcuts and their stable behavior IDs; `Cmd+/` (Alt+/ on Windows) shows the configured helper. Run `python utils/tools/terminal_bindings.py --check` to reject stale output. Inherited defaults and unverified mappings are labeled explicitly.
This table records the retained tmux/native backups, not claims about Herdr's presentation.
The Herdr implementation and accepted gaps are tracked in the Herdr section below.
A change to one column is not done until the other columns are updated or a gap row is added.

| Behavior | iTerm2 | WezTerm (Mac and Windows, explicit tmux backup) | WezTerm (Mac, native backup) | WezTerm (Windows, native backup) |
|---|---|---|---|---|
| Catppuccin Mocha, or Latte with accents darkened to 4.5:1 (`latte_ink` in `theme/palette.json`, enforced by `tests/repo/palette_test.py`); 14pt font, 160x44 | `profile()` in `iterm_profile.py`: JetBrainsMonoNF, opaque, 20k scrollback | `look.lua`: platform fonts and opacity as in native columns; tmux history 100k (`wsl/tmux.conf`) | `look.lua`: JetBrains Mono, 0.95 opacity with blur in dark mode, opaque in light mode; 20k scrollback | `look.lua`: JetBrainsMono Nerd Font, opaque; 20k scrollback |
| Inactive panes dim | `PREFERENCES` whole-pane overcast 0.28, also on background windows; daemon deepens to 0.36 while another app is in front | tmux `window-style`: opaque `#11111b` background and dim default text against the translucent active pane (`bg=terminal`); colored text keeps full brightness (gap below) | `look.lua` `inactive_pane_hsb` brightness 0.45, saturation 0.7, panes only | same |
| Light mode: Cmd+Shift+T flips every terminal, its tab bar, agent pane tints and the prompt between Mocha and Latte; one word in `~/.local/state/dotfiles/appearance` (`XDG_STATE_HOME`) is the shared state, so either terminal's toggle reaches the other | daemon RPC `bootstrap_toggle_appearance` rewrites the Dynamic Profile through the generator `install.sh` uses, sets the tab style and repaints tints; it catches up with a WezTerm toggle when iTerm2 gains focus | `look.lua` toggle and reload; `tmux_frontend.lua` re-sources `wezterm/tmux/theme-light.conf` or `theme-dark.conf`, which `tmux.conf` also picks at server start; `wsl/notify.sh` takes the tint from the theme | `look.lua`, watching the state file | `look.lua`, polling the WSL state; bridge notifications use the matching tint |
| Tab bar dark (light in light mode), no native window tabs | `PREFERENCES` (`TabStyleWithAutomaticOption` via `preferences()`, `AppleWindowTabbingMode`) | tmux status line at the top: plain tmux formats draw the same pills, colors, icons and `·N` pane count (`@bar_` options in `wezterm/tmux/tmux.conf`); no hover color; `wezterm/tmux/bar.py` sets the `repo@branch` label, so a cd or branch switch shows on the next 5 s tick (tmux has no cwd event); each pill is a tmux window range, so stock tmux status bindings also apply: click selects, scroll switches tabs, Ctrl+click swaps a tab with the current one, and right-click opens tmux's window menu, whose Kill skips `close-pane.sh`'s graceful agent exit | `look.lua` `use_fancy_tab_bar=true` | same |
| Native title bar and resizable frame above terminal tabs | profile `Window Type=0`, dark non-compact theme | `look.lua`; title from tmux `set-titles` (program · folder) | `look.lua` `TITLE\|RESIZE\|MACOS_USE_BACKGROUND_COLOR_AS_TITLEBAR_COLOR`, no traffic-light offsets | `look.lua` `TITLE\|RESIZE`, OS-owned caption buttons |
| Left Option sends Esc+, right Option types symbols | profile `Option Key Sends 2`, `Right Option Key Sends 0` | WezTerm defaults; tmux `escape-time 10` | WezTerm defaults | Alt handles Cmd actions; Ctrl supplies word editing |
| OSC 52 clipboard writes allowed | `PREFERENCES` `AllowClipboardAccess` | tmux `set-clipboard on` | default | default |
| Pasting a command an agent's TUI wrapped over several rows gives the command back in one piece; it is a guess, and one undo restores the copied text | `zsh/paste-rejoin.zsh`: zsh's paste widget at an empty prompt, so the terminal plays no part | same | same | WSL zsh panes only; a PowerShell or cmd pane pastes as copied (gap) |
| Split, clone into a new worktree, fan out to a grid, zoom, break out | key map + daemon RPCs `bootstrap_clone_*`, `bootstrap_fan_out` | `tmux_frontend.lua` key map to tmux; clone and fan-out run `wsl/clone.sh`, `wsl/fanout.sh` (process facts via `wsl/procinfo.py`) | `panes.lua`, `shortcuts.lua` | Alt variants, see `shortcuts.lua` |
| Move the active pane into a new window, keeping its session | native `Move Session to Window` menu action | `wezterm/tmux/move-to-window.sh`: the pane moves to a new tmux session and a new WezTerm window attaches to it | `pane:move_to_new_window()`, also in the command palette | same |
| Pane/tab close shortcuts | stock iTerm2 confirmation behavior | `wezterm/tmux/close-pane.sh`: immediate; a Claude or Devin pane gets Ctrl+C then `/exit`, Codex `/quit`, up to 5 s | `panes.lua`, `shortcuts.lua`: immediate, including the last pane/tab; a Claude, Codex or Devin pane gets Ctrl+C, `/exit` or `/quit` and up to 5 s to exit first | same, translated shortcuts |
| Native window close confirmation | stock iTerm2 behavior | no prompt: closing a window detaches its tmux session | `session.lua`: prompts for live local panes; mux windows safely detach without prompting | `session.lua`: prompts, including idle shells |
| Broadcast typing to every pane in the tab | native menu action | tmux `synchronize-panes`; BROADCAST badge from `@bar_seg_broadcast`, tab signal icon from `@bar_flag` (`wezterm/tmux/tmux.conf`) | `broadcast.lua` | same |
| Agent waiting (orange) / failed (red) / done (green): pane tint, tab color, badge, notification | `notify.sh` OSC 11 + Session Status + datagram to daemon | `bin/agent-notify.sh` tmux route to `wsl/notify.sh` pane options: pane tint (`window-style`), tab pill and right badges (`@bar_` formats), cleared on pane focus, OSC 777 banner only when no window is in front | `notify.sh` OSC 11 + SetUserVar; `agent_status.lua` | WezTerm WSL panes: `bin/agent-notify.sh` hands off to `wsl_bridge.py` (status file + tint); PowerShell panes: `notify.ps1` status files, no tint |
| Jump to the next agent that needs you: waiting, then failed, then done | daemon RPC `bootstrap_jump_agent` | `wsl/jump-agent.py` | `agent_status.lua` | Alt+Shift+A |
| Save pane scrollback to `.agent-local/handoff/` and copy its absolute path | `bootstrap_save_scrollback` on Cmd+Shift+S sends OSC 52; managed `AllowClipboardAccess` must be enabled | `wsl/scrollback.py` | `export.lua` on Cmd+Shift+S uses the GUI clipboard API | Alt+Shift+S; clipboard contains the pane filesystem's path, including Linux paths for WSL |
| Shortcut help | daemon RPC `bootstrap_shortcut_help` on Cmd+/ | `shortcuts.lua` palette on Cmd+/ (same list) | `shortcuts.lua` palette on Cmd+/ | Alt+/ |
| Panes survive closing the window | n/a (iTerm2 keeps sessions) | tmux server `-L wezterm`, one session per window; `wezterm/tmux/attach.sh` reattaches the latest detached session | mux server, `session.lua`; idle tabs pruned on attach by `prune.lua` | no mux persistence; confirming a window close terminates its panes |
| Idle shells left behind get cleaned up | n/a | `attach.sh`: tabs of idle shells in `$HOME` in detached sessions pruned before attach | `prune.lua`: bare shells in `$HOME` killed on attach | `idle_windows.lua`: an unfocused window of bare shells (WSL zsh at its prompt per `wsl.zsh`'s `busy` record; PowerShell/cmd with no child), idle 30 min without a break, closes itself; never the last window |
| Clickable file paths and URLs | stock Semantic History | `links.lua`, Cmd+click on Mac and Alt+click on Windows; relative paths resolve against the directory sent on pane focus (OSC 7) | `links.lua`, Cmd+click | `links.lua`, Alt+click; Linux files use Code WSL remote paths |
| Typing keeps the scroll position (an inline agent's question stays on screen) | gap: no verified iTerm2 profile or preference key; checked `defaults read com.googlecode.iterm2`, `DefaultBookmark.plist` and the app's key strings (2026-11-09) | `look.lua` sets `scroll_to_bottom_on_input = false` | same | same |
| Option+click on the cursor row moves the cursor there with arrow keys | `PREFERENCES` `OptionClickMovesCursor`; iTerm2 skips it while the app reports mouse clicks | Mac: `wsl/tmux.conf` `M-MouseUp1Pane` sends Left/Right to the clicked cell; other rows, copy mode and mouse-reporting apps are left alone; Windows: gap | gap | gap |
| Word-wise editing (Opt+arrows, Opt+Backspace, Cmd+Backspace) | key map `_escape("b")`, `_escape("f")`, hex sends | `shortcuts.lua` sends bytes through tmux; Windows uses the Ctrl and Alt bindings listed for native fallback | `shortcuts.lua` | Ctrl+arrows in WSL zsh; Ctrl+Backspace; Alt+Backspace |
| Shift+Enter inserts a newline in OMP | key map CSI-u `[13;2u` | `shortcuts.lua` CSI-u, kept by tmux `extended-keys` | `shortcuts.lua` | same |

## Opt-in frontends: keep or remove

Every frontend adds a column here, a target in the binding reference and a test suite, so an opt-in one carries a review date.
iTerm2 and WezTerm are the supported pair and have none; Wave was removed on 2026-11-02, Warp and Orca on 2026-11-06 (`docs/decisions.md`).
Orca came back on 2026-11-17 as a window around the Herdr client, not as a frontend with behaviors of its own ("Orca (opt-in host)" below).

| Frontend | Review by | Keep only if, at that date | Otherwise |
|---|---|---|---|
| Herdr (WezTerm default; Mac normal launch verified) | 2026-12-06 | finish the remaining Windows and visual gates with the accepted differences below | review the Herdr default; retain explicit tmux/native backups rather than silently substituting one |
| Rex (beta; the Mac app, and the Windows client over a WSL server; replaces WezTerm and Herdr together; "Rex (opt-in)" below maps every behavior) | 2026-12-11 | it is in daily use, the key presses and app settings its section marks unverified have been checked by hand, and it is a target in the binding reference | remove `rex/`, `wsl/rex_commands.py`, the Rex routes in `bin/agent-notify.sh` and `skills/shared/scripts/side-pane.sh`, and the `~/.config/rex/init.lua` link |
| Orca (Mac only; hosts the Herdr client in one terminal, beside its browser) | 2026-12-17 | it is in daily use on a stock Orca 1.4.254 or later, and the forwarded chords were pressed by hand | remove `orca/`, `utils/tools/orca_plugin.py`, `utils/lib/orca.sh` and the `--orca` flag, `tests/terminal/orca_plugin_test.py`, `tests/bootstrap/orca_setup_test.py` with its fixture, and the `orca/settings.json` line in `tests/repo/palette_test.py` |

A kept frontend gets the next review date six months later.
A new frontend starts with a row in this table, not in the parity table above.

The Herdr review also weighs a native libghostty frontend, a GUI that owns tabs and panes itself, against Herdr TUI in WezTerm.
Nesting Herdr inside the tmux backup is not a candidate: upstream has open tmux-only bugs (https://github.com/herdrdev/herdr/issues/5116, https://github.com/herdrdev/herdr/issues/5561, https://github.com/herdrdev/herdr/issues/4555), and tmux tabs and tints never reach Herdr panes.
A native candidate earns a row in this table only when it has all of these:
- a stable release, or a stable libghostty embedding API under it (only `libghostty-vt` 1.0.0 was tagged as of 2026-11-06);
- Windows support that reaches the WSL tooling in `wsl/`;
- agent state through an escape-sequence protocol such as OSC 7501, not a private socket API;
- configurable pane frames, inactive-pane styling and tab shape, the customization the tmux backup has and Herdr TUI lacks;
- an exact-argv launch and a focused-pane process query, so clone and fan-out keep their worktree lease rules.

## Scrollback export verification

The clipboard receives the raw absolute filename, not shell-quoted text or the transcript.
Exports go to the Git root's `.agent-local/handoff/`, or the home directory's `.agent-local/handoff/` outside a repository.
A full-screen app on the alternate screen (for example opencode) saves only the visible page.
Rex is the exception for Claude Code, whose newer versions are full-screen: it saves what was said in the session, read from Claude Code's own transcript, ahead of that page (`wsl/agent_transcript.py`).
iTerm2, WezTerm and the tmux and Herdr backends still save the one page for it.

| Consumer | Automated coverage | Remaining native acceptance |
|---|---|---|
| iTerm2 daemon and shortcut help | `iterm2/tests/daemon_test.py` `ScrollbackTests`: repository/nested cwd and home fallback, history plus visible lines, spaces/Unicode, decoded OSC 52 path, no copy after write failure | Run the updated daemon and press Cmd+Shift+S; paste the path and open the transcript. The installer snapshots the daemon, so editing the checkout alone does not update the running copy. |
| WezTerm Mac and Windows shortcuts | `wezterm/tests/logic_test.lua`: invoke the bound save callback, read the file at clipboard publication, check the notification and write-failure behavior; `windows_test.lua` checks platform shortcut parity | Verify the real GUI clipboard on each OS; the Windows WSL crossing still requires `wezterm/tests/run.ps1` on Windows. |
| Generated mapping and help descriptions | `tests/terminal_bindings_test.py`: `scrollback.save_handoff` descriptions/chords, iTerm2 RPC and clipboard preference, every target and its gaps | Mapping status is configuration evidence, not GUI acceptance. |

## Which agents flag in tmux/native backups

These custom flags go through `wezterm-notify waiting|error|done` (`notify.ps1` on Windows), so the terminal side is the same for every agent; what differs is which agent events are wired.
Herdr owns its own detection and attention instead; these hooks yield there.
A missing cell is a known gap, not a bug in the terminal half.

| Agent | waiting (orange) | error (red) | done (green) | Wired by |
|---|---|---|---|---|
| Claude Code | `Notification` hook (permission, elicitation and agent-input prompts; not `idle_prompt`) | `StopFailure` hook | `Stop` hook | `harness/apply.py claude.notify` (Mac, WSL), `install-wezterm.ps1 -AgentHooks` (Windows); both read `harness/managed.json` |
| opencode TUI | `permission.asked`, `form.created` | `session.execution.failed` | `session.execution.succeeded`, top-level session only | `wezterm/opencode/wezterm-notify.js`; `opencode run`, IDE sessions and interrupted runs flag nothing |
| Codex | `PermissionRequest` hook, only from a foreground `codex --no-daemon` TUI: under the shared background server a hook inherits the server's pane, not the asking one (Mac: `wezterm/codex_hook.py`, unverified against a live approval prompt; WSL: `wsl/codex_notify.py`) | none: no failure event | `agent-turn-complete` | `wezterm-notify-codex` in `~/.codex/config.toml` `notify` for done; `harness/apply.py codex.notify` adds the hook to `~/.codex/hooks.json`, which Codex skips until `/hooks` trusts it; secondary client |
| OMP | `tool_approval_requested`, `plan_review_requested`, `ask` tool start | `agent_end` with an error stop | `agent_end` that settles the turn (aborted and continuing turns flag nothing) | `wezterm/omp/wezterm-notify.js`, linked by `harness/apply.py omp.notify` (Mac); WSL uses `wsl/omp/bootstrap-notify.js` |
| Gemini, Cursor | none | none | none | not wired |

Nothing flashes: a flag is a static fill until the pane is focused in a focused window.
Claude's idle notification is not wired: it fires about a minute after the agent stops and does not request input, so a plain question stays green (done) rather than flagging orange late.

## Gaps

| Behavior | Missing in | Why |
|---|---|---|
| An Open button on the board (`av board`) that launches a terminal with a task's conversation | WezTerm Mac, iTerm2, Herdr, Rex, Windows, Linux | The board has Copy attach command instead: the copy icon in the task's action bar puts `(cd '<worktree>' && <the harness's resume command>)` on the clipboard, to paste in any terminal, so no terminal needs an adapter; the subshell leaves the user's shell where it was. A button that opens the terminal itself is planned, not built (its unused Rex tab adapter was removed), and Windows (av in WSL) and Linux (the av server on the Pi) are the next plan. Only Codex (`codex resume`) and g-claude (`g-claude --resume`) have a resume command, and neither has yet been seen to reopen the same conversation live; Devin, g-opencode and g-omp have none, since whether their ACP session ids are the ids their TUIs resume is not shown, so the button is disabled for them with that reason |
| Automatic host setup from `dt` | Native Windows | Native `dt` checks host and WSL setup. WezTerm has a separate apply step. Host provisioning still runs explicitly through `bootstrap.ps1`. |
| Agent merge gate and destructive-command guard | Native Windows agents | The managed guard hooks run in WSL. Native WezTerm setup wires notification hooks only. |
| Windows-key tab chords | WezTerm Windows | Windows may intercept Windows+T, Windows+W and Windows+1–9 before WezTerm receives them. Their availability is not a parity requirement; use the working Ctrl and Alt shortcuts for tabs and panes. |
| Inactive panes dim colored text (`inactive_pane_hsb`) | WezTerm tmux backup | WezTerm sees one pane, so its HSB never applies; tmux restyles only default colors, so colored output stays bright in inactive panes |
| Border along the window edge around the active pane | WezTerm tmux backup | tmux draws borders only between panes; the active pane is marked by its lighter background, blue label and blue shared edges |
| Active-pane label in the tab pill caps on the bottom pane edge | iTerm2 | the WezTerm tmux config draws it with `pane-border-format`; iTerm2 keeps its own pane title placement, and parity is not required for this look |
| Hover color on tabs | WezTerm tmux backup | the tmux status line has no hover state |
| Live light-mode switch from WezTerm to iTerm2 | iTerm2 | the daemon reads the state file when iTerm2 gains focus, not on every write; an unfocused iTerm2 window keeps the old colors until then |
| Relative Cmd/Alt+click paths after `cd` without refocusing | WezTerm tmux backup | tmux does not pass a pane's own OSC 7 through; the frontend sends the pane directory on focus only |
| Cmd+Shift+click opens the file in fresh beside the pane, in its worktree | iTerm2, WezTerm tmux and native backups, WezTerm Windows | Herdr only (Herdr section, Side-pane file open); the chord opens like Cmd+click elsewhere. Semantic History has one click action and no second chord. The backups have no worktree claims and would need their own split plumbing (a WezTerm split beside the outer pane, or a tmux split of the client's focused pane). The Windows GUI reaches WSL only through `wezterm/wsl_bridge.py`, which has no edit operation, and fresh lives inside WSL |
| Cmd+C, Cmd+X, Cmd+V, Cmd+A, Cmd+Z, Cmd+S and Cmd+F inside fresh (it uses Ctrl+C, Ctrl+X, Ctrl+V, Ctrl+A, Ctrl+Z, Ctrl+S and Ctrl+F on Mac) | iTerm2, WezTerm Mac (every backend) | fresh 0.5.8 can bind them: its `macos-gui` keymap maps Cmd (Super) to those actions, and `"active_keybinding_map": "macos-gui"` selects it. The terminals cannot deliver them: WezTerm's default `SUPER+c` and `SUPER+v` are `CopyTo` and `PasteFrom` (`wezterm show-keys`), so fresh never sees them, and neither profile enables the kitty keyboard protocol that carries Super to a TUI (fresh's changelog enables it only for daemon-attached clients). Cmd+C and Cmd+V must keep copying in the shell, and in a Herdr or tmux pane the terminal sees only that program as foreground, so it cannot send a chord per program there; a WezTerm handler keyed on the foreground process for a pane that runs fresh directly is untested. Switching fresh to `macos-gui` alone would leave Cmd+chords dead and drop the Ctrl ones. What iTerm2 sends for Cmd+C is not verified (menu Edit > Copy is the default; no GUI run). Use the Ctrl chords in fresh; the Cmd gap stays until a terminal can send Super per program |
| OpenCode resumed-session clone and fan-out | WezTerm Mac tmux backup (unverified) | ported through `wsl/procinfo.py` but not run live on Mac; macOS hides the environment of Apple platform binaries, so the service-home check fails closed there |
| WezTerm tmux presentation | iTerm2 | WezTerm translates its shortcuts to tmux user keys and renders the shared tmux status line. |
| Background windows dim | WezTerm tmux backup | same as the native WezTerm gap above |
| Pick a pane by letter (Cmd+J), swap with a pane by letter (Cmd+Shift+J) | iTerm2 | no such action in iTerm2; `GAPS` in `iterm_profile.py` |
| Previous agent in the sidebar (Cmd+Up, Alt+Up on Windows) | iTerm2, WezTerm tmux and native backups | only Herdr keeps an ordered agent list (`previous_agent`); the daemon, `jump-agent.py` and `agent_status.lua` pick the next agent by attention, so a previous has no meaning there and the chord stays unbound (iTerm2 keeps its stock scroll-one-line key) |
| Previous/next space (Cmd+Shift+Up/Down, Alt+Shift+Up/Down on Windows) | iTerm2, WezTerm tmux backup | only Herdr spaces (prefix+( and )) and native WezTerm workspaces (`SwitchWorkspaceRelative`) exist; iTerm2 keeps its stock keys; tmux leaves the chord unbound because `switch-client -p/-n` would put two windows on one session and leave the old one detached for `attach.sh` to prune |
| Diff review pane, reviewr (Cmd+Shift+V, Alt+Shift+V on Windows) | iTerm2, WezTerm tmux and native backups | reviewr (https://github.com/persiyanov/herdr-reviewr) is a Herdr plugin, so only Herdr can host it; by request it is not ported to tmux, whose frontend leaves the chord unbound (`review.toggle = false` in `tmux_frontend.lua`), as does the native backup |
| Clone, fan-out, jump, save scrollback, help | iTerm2 until the Python runtime is installed | the daemon provides them; one-time GUI install |
| Background windows dim, and dimming deepens while another app is in front | WezTerm | window-level dimming needed `set_config_overrides`, which reloads the config and stalled the GUI (see `look.lua`) |
| Window movement only from the native title bar | WezTerm | blank/status areas of its tab strip still start a window drag upstream, even with `TITLE`; no config switch disables that path |
| Drag tabs to reorder them | WezTerm | use Move tab left/right shortcuts instead; iTerm2 supports tab dragging |
| Move a whole split tab into a new window, or drag a tab out | WezTerm | no direct whole-tab move API or tab tear-off; move the active pane instead; iTerm2 has `Move Tab to New Window` |
| Immediate pane/tab close shortcuts | iTerm2 | this policy change is WezTerm-only by request; iTerm2 retains its confirmation behavior |
| Tab label `<agent> · repo@branch · task`, or `<agent> · <folder> · task` outside a repo | iTerm2 | iTerm2 shows its own session title; the label is built in `agent_status.lua` from the pane's process, cwd and Git |
| Agent exits before its pane closes | iTerm2, WezTerm tab and window close | iTerm2 would need Cmd+W bound to a daemon RPC, and a stopped daemon (the RPC keys do nothing until it starts) would leave Cmd+W dead; its native close still asks first when a job runs. WezTerm covers the pane shortcut only |
| Immediate tab close through mouse/context menus | WezTerm | built-in paths still request confirmation upstream; use the configured close shortcuts |
| Option+click moves the cursor | WezTerm Herdr default, native backups, Windows tmux backup | WezTerm's Lua API exposes no clicked cell (`wezterm/docs/api-gotchas.md`, https://github.com/wezterm/wezterm/issues/1175). Herdr 0.9.5 takes the click as its own and has no click-to-move or mouse bindings. On Windows, Alt+click is WezTerm's open and bypass chord, so tmux never sees it. Wide characters between cursor and click make the tmux arrow count overshoot |
| Cmd+Option arrow pane focus as one modifier swap | Windows | Alt+Ctrl+Shift, because Alt+Ctrl is resize (Cmd+Ctrl) |
| Left/right Option distinction and Option text symbols | Windows | Alt does Cmd's job; Ctrl does word editing |
| zsh and TUI Meta keys Alt+F/D/T/W/C (word forward, kill word, transpose, copy, fzf cd) | Windows | Alt+letter runs the Cmd action; use Ctrl+arrows, Ctrl+Backspace, and Ctrl+Alt+C for fzf cd |
| Panes survive closing the window | WezTerm Windows native fallback | Native WSL panes run over ConPTY without a mux server. The tmux backend detaches and reattaches within a running distro. |
| `side-pane.sh stage` from a native WezTerm WSL pane | WezTerm Windows native fallback | There is no `wezterm` CLI on the WSL `PATH`, and the interop `wezterm.exe` cannot reach the mux-less GUI, so the script prints the command and exits 1 instead of opening a pane. The tmux backend opens the pane normally. |
| `agent-browser --profile <name>` reusing Windows Chrome authentication | Windows (WSL) | WSL has a separate Linux Chrome and profile store. Public-page automation and `--headed` through WSLg are verified. SSO uses an owner-authenticated private Linux profile with `--headed --profile <path>`; a Windows Chrome login is not imported. |
| `agent-browser --profile <name>` copying a native Windows Chrome profile | Windows native | Public-page automation is verified on 0.41.0, but named-profile copying timed out on the reference machine. Native Windows SSO reuse is unverified; do not automatically export cookies or enable remote debugging to work around it. |

## Windows frontend acceptance

Native WezTerm is the only Windows frontend; bootstrap leaves an existing Windows Terminal installation and its settings untouched.
WezTerm uses `wezterm/herdr/` in its WSL domain by default, with explicit tmux and native backups.
The existing Windows acceptance evidence below predates Herdr and does not verify the new default.
Every backend uses `wsl/` for Linux process identity, leases and session guards.

Run `pwsh -File windows/tests/run.ps1 -AllFrontends` for the combined offline
gate. Shared Linux contracts and the native WezTerm transport contracts each run once.
The opt-in [desktop probe](tests/terminal/README.md) runs the same scenarios with independent PTY receipts and owned-window screenshots for native WezTerm.
The opt-in tmux GUI test exercises a real WezTerm window moving a live WSL pane into a new window, with the same pane ID and shell PID.
Physical keyboard and clipboard delivery and an authenticated agent's full approval lifecycle still need interactive verification.

| Remaining difference | Current behavior |
|---|---|
| Resumed OpenCode clone/fan-out | WSL/tmux has the owned session-fork transaction. Native WezTerm rejects direct resumed-session replay; its fresh-program leases do not establish resumed-session parity. |
| Fan-out worktree ownership | In a Git repository, every supported frontend leases one worktree per program cell. Outside Git, clone and fan-out launch fresh programs in the source directory without creating a repository or lease. Git inspection and lease failures still refuse same-checkout program launches. iTerm2 `FanOutTests`, WezTerm `logic_test.lua` F1..F7 and shared tmux tests cover the contract. |
| Lease return | No frontend learns when a cloned program exits, so every frontend labels its leases `bootstrap-fanout-*` and, after a clone or fan-out in a repository, starts one background sweep (`wsl/program_clone_lease.py --sweep`) that returns the labelled leases treehouse lists with no process, older than ten minutes, whose tree is clean and whose HEAD a local branch holds. The sweep returns a lease the Freebuff launcher took (`freebuff`) by the same rules. Anything else, including a lease taken by hand, stays until `treehouse return`. A returned slot stays in the pool; `treehouse prune` removes slots. |
| Later fan-out allocation failure | Mac (both frontends) keeps the grid: a cell the pool cannot serve opens a plain shell in the source folder and the reason is shown once; no cell ever relaunches the agent in the checkout. Native Windows WezTerm retains already launched children and returns the unspawned owned allocation. tmux attempts rollback of its owned transaction. |
| Processing status | The shared hook's observed processing title passes in the native WezTerm desktop sequence. WezTerm uses OSC 1 tab titles to survive ConPTY's synthetic process-title updates, but a native console title command can replace the title until the bridge republishes it. This verifies hook projection; real-agent lifecycle acceptance remains separate. |
| Background waiting attention | Focused WezTerm panes acknowledge waiting immediately. The Windows desktop probe exercises a background waiting hook on native WezTerm and captures the app/taskbar; inspect screenshots for native appearance. |
| Rename chord | Solved on 2026-10-27: the tab rename chord moved to Cmd/Alt+Shift+L because the NVIDIA overlay registers Alt+R and Alt+Shift+R globally (RegisterHotKey wins before WezTerm; the identical binding opens the renamer on every unclaimed key). Rename on WezTerm stays chord-only: the native tab bar dispatches no mouse events, so iTerm2's double-click rename has no equivalent (upstream wezterm#4795); the tmux bar could bind `DoubleClick1Status` but does not. |
| Diagram preview | Production SIXEL image transport reaches the native WezTerm renderer. The installed `/diagram` skill's side-pane preview remains macOS-specific. |
| Image appearance | Balanced-quadrant screenshot checks reject clipped output. Resizable tmux preview is verified with WezTerm; direct native image presentation and `/diagram` integration need separate acceptance. |

## tmux backend

What owns what, so an agent can tell which file to change:

| Concern | Owner |
|---|---|
| Panes, tabs, layout, sizes | the tmux server `-L wezterm`; WezTerm draws one pane per window, so the GUI/mux size desyncs of the native setup cannot happen |
| Agent status | `wsl/notify.sh` owns tmux pane state. The WezTerm server projects tint and badges, clears them on focus and uses OSC 777 for banners. |
| Keys | `wezterm/lib/shortcuts.lua` chords and behavior ids; `tmux_frontend.lua` maps each to a tmux user key (`ESC [ 9000+n ~`) bound in `wezterm/tmux/tmux.conf`; unclaimed Meta input reaches programs, since `wsl/tmux.conf` binds no root Alt+letter macros; WezTerm's own tab and pane chords (Ctrl+Tab, Cmd+Shift+[ ], Ctrl+Shift+T, Ctrl+Alt+" and %) go to the same user keys (`tmux_frontend.lua` `NATIVE_DEFAULTS`, plus `WINDOWS_DEFAULTS` on Windows) |
| Tab bar and badges | tab pills: the `@bar_` formats in `wezterm/tmux/tmux.conf`, so a tab open, close or switch never waits on a job; `repo@branch` labels and the right-side badges: `wezterm/tmux/bar.py`; both ported from `agent_status.lua`, and a tab rule change lands in both |
| Sessions | `wezterm/tmux/attach.sh`: one session per window, reattach on reopen, idle pruning |
| Switch | `frontend` file in the WezTerm config directory or `WEZTERM_FRONTEND=tmux`; `frontend.lua` owns selection, including the legacy `native` marker. Restart WezTerm to switch. |

Tests: `wezterm/tests/tmux_frontend_test.py` (switch, key map agreement, tab bar rules, sessions) and `wezterm/tests/tmux_route_test.py` (notify route).
The native Windows runner also calls `wezterm/tests/windows_tmux_test.py` and `wezterm/tests/tmux_wsl_test.py`. The native mux suites pin `WEZTERM_FRONTEND=native`.

## Herdr replacement feasibility

### Accepted implementation decisions

WezTerm uses Herdr as the default and retains explicit tmux/native selection.
Herdr owns agent detection, attention ordering, blocked/done state and notifications; the custom tmux error/tint/age policy will not be recreated there.
The user accepted documented gaps for failed-pane retention; typing broadcast is a popup relay.
The user also selected native Herdr multi-window semantics: native navigation is client-local, but public API focus operations can redirect all attached clients.
Do not replace these decisions with a parallel custom attention system or an upstream fork.
The implementation is integrated and focused Mac/runtime checks pass; cross-platform acceptance is incomplete.
For live migration, a pre-Herdr GUI's cached tmux/native choice is promoted once into the new selector so reload cannot change its pane shortcuts.
Fresh GUI processes default to Herdr.
Remove this legacy-cache promotion and its migration-only test after every pre-Herdr GUI has restarted.

| Concern | Implementation / accepted difference |
|---|---|
| Selection and setup | `wezterm/lib/frontend.lua`; `WEZTERM_FRONTEND` overrides the `frontend` file, then the legacy `native` marker, then the platform default; no missing-binary fallback |
| Runtime and appearance | `wezterm/herdr/attach.py` and `config.py`; private generated config, shared manual palette, refresh without starting an absent server |
| Window titlebar | Herdr WezTerm replaces the native titlebar with a drawn one (`INTEGRATED_BUTTONS|RESIZE`, fancy-bar strip with `show_tabs_in_tab_bar = false`): the native bar's text stays the system colour, so this is the only way the title can take the theme's active-pill blue. Traffic lights become WezTerm-drawn integrated buttons and the strip is the drag target. iTerm2 and the tmux/native backups keep the native bg-matched titlebar |
| Active pane and tabs | Herdr has no border width, inactive-pane dimming or tab shape setting; `config.py` marks the active pane with an accent (border, label, active tab: sky in dark, Latte blue in light, since a teal border reads as the same mid-tone as surface1 on the paper background) against inactive borders in mantle, the palette colour nearest the pane background (dark only; Latte keeps its true surface1 or the tab row and borders wash out). Tab pills are not reproducible |
| Tab row and status area | `tab_bar_position = "bottom"`: the prompt line is where the eye already sits. The right status is `herdr/tab_status.sh`, one `command` entry printing the focused pane's `HERDR_ACTIVE_PANE_CWD` plus `· <branch>` (short sha when detached, bare path outside a work tree); it resolves on the Herdr server, so remote and WSL sessions show remote values. Output is one unstyled line and yields to the tabs on a narrow row; Prefix/Navigate/Copy/Resize mode bars replace the row while active. The tmux backup's status line is already bottom; the native backup and iTerm2 keep their top status surfaces and show no per-pane cwd there (accepted) |
| Chords and macros | `herdr/bindings.json`, `wezterm/lib/herdr_frontend.lua`, `wsl/herdr_commands.py`; existing behavior IDs, Herdr prefix transport and native actions |
| Agent attention | Installed Herdr 0.9.5 and interactive OpenCode 2.2.3 passed native-only idle, working, permission-blocked, unseen done and native attention-jump acknowledgement. The fixture used a local model, no integration installer or synthetic state reports. Other agents, shared-service attention and comparative multi-agent priority remain unverified; custom error/tint/age equivalence is intentionally not claimed |
| Shared-service hooks | OpenCode queries each root session's environment; Herdr returns no custom target; stale service Herdr identity is cleared so native/tmux sessions still notify |
| Agent worktree | Herdr only: `herdr-worktree` (`herdr/herdr_worktree.py`) shows a pane's claimed worktree as `$worktree`, `<dir>@<branch> +N`, on a third agent row; clone/fanout report their lease. An agent's cwd stays at the repository root, so claims are explicit; the `review` macro reviews the first claim. Labels go on server restart; a removed worktree drops out at the pane's next report, but a returned treehouse slot still exists, so it needs `--release` |
| Side-pane file open | Cmd+Shift+click on a file path runs the `edit` macro (`wsl/herdr_commands.py`) from the GUI with the session socket (`herdr_backend.session_socket`) and no pane id, so `Client.current()` is Herdr's focused pane. Cmd bypasses Herdr's mouse capture, so the click cannot focus the pane under it: click in the focused pane. The text crosses unresolved because the outer pane's cwd is the Herdr client's; the macro tries it against the pane's cwd, then its worktree root (the first `herdr-worktree` claim, else the cwd's toplevel), and a pane sitting outside its claim tries the claim first so the claim's version opens. It splits right of that pane, cwd at the worktree root, running `fresh <path:line:col>` through the `dotfiles.runtime` launch entrypoint, focused; a missing file raises a Herdr notification. Over a mouse-capturing pane WezTerm removes Cmd before matching, so `links.lua` binds bare Shift too and reads the keyboard (`wezterm/docs/api-gotchas.md`). Checked against a real server in `tests/terminal/herdr_test.py` and, for the macro, against the live session on 2026-11-08; the GUI chord itself has fake-window coverage in `wezterm/tests/links_test.lua` only. The backups, iTerm2 and Windows are gap rows |
| OMP and shell metadata | Herdr 0.9.5 identifies `omp` but has no OMP screen manifest, ignores a local `agent-detection/omp.toml` and cannot alias `omp` to the `pi` manifest, so OMP alone read idle forever. `wezterm/omp/herdr-state.js` (linked by `harness/apply.py omp.herdr` on Mac and WSL) reports working, blocked and idle as `dotfiles:omp`; Herdr derives unseen done, and an error settles to idle. It reports over the socket because Herdr TUI 0.9.5 reads no state escape sequence (no OSC 7501 in the v0.9.5 tree; only OSC 0/2 titles and OSC 9 progress feed manifest detection), while OSC 7501 is herdr-core's protocol. Isolated Herdr 0.9.5 with OMP 18.12.2 at its idle UI took the extension's report; working, blocked and done were shown only through CLI reports, with no model call. WSL links the same reporter; its behavior under Windows-hosted WezTerm is still unverified. The notify extensions register no lifecycle/focus hooks in Herdr; shell/native helpers do not publish to an inherited outer pane |
| Typing broadcast | Herdr has no synchronize-panes, so the chord opens a full-width 8-row popup running `herdr/herdr_broadcast.py`. It pins the focused tab and its panes at launch and relays each key: text via `pane.send_text`, named keys via `pane.send_keys` and pastes via `pane.send_input`, so Herdr encodes cursor keys and bracketed paste per pane. The chord or Ctrl-] ends it. Herdr hands every prefix chord to an open popup, so the relay ignores the others: no keyboard tab or pane switching until it ends, which stands in for tmux's tab-switch auto-disable. Ctrl-B Ctrl-B sends one Ctrl-B. The popup covers the middle rows of the tab. Panes added later are not included; panes that close or move are dropped. Home/End/Delete/PageUp and other unnamed sequences pass through in the popup's encoding. Isolated server: byte-exact delivery, nothing in other tabs, about 7 ms per key to 2 panes and 11 ms to 8. Untested in the WezTerm GUI and on Windows/WSL |
| Diff review (reviewr) | Cmd+Shift+V (Alt+Shift+V on Windows; R is the NVIDIA overlay's there) runs the `review` macro. reviewr's own toggle reviews the focused pane's live cwd, which is the primary checkout for an agent that only claimed a worktree, so the macro picks the repo itself: the focused pane's first `herdr-worktree` claim (what `$worktree` names), else its live cwd's worktree. It opens reviewr's `pane` entrypoint split right beside that pane with that cwd; pressed again, or from the review pane, it closes the space's reviewr panes, and on a pane with another target it replaces them. Panes are found by process argv, as reviewr's toggle and close find them, so those still close ours from its tab; from another tab they leave it and reviewr's toggle opens a second one (reviewr v0.52.0); closing drops unsent comments, as reviewr's toggle does. A claim never retargets an open pane, and reviewr's `W` switches worktrees inside it. Without the plugin the macro raises a Herdr notification with the pinned install command from `herdr/reviewr_plugin.py`, since Herdr's own `plugin_action` key does nothing then and `config check` accepts it. reviewr also opens itself when Herdr creates or opens a worktree (`worktree.created`/`worktree.opened`, its `auto_open`), in a new space with no agent, where Send and last turn have nothing to follow; clone and fan-out leases are not Herdr worktrees, and `new_worktree` stays unbound because `[worktrees] directory` is one global root (`<dir>/<repo>/<branch>`), not each repo's `.worktrees`. Send pastes the comments, headed by the worktree path, into the only agent of the review pane's space, else the only one in its tab, or offers a picker for several, and refuses one at a permission prompt; upstream names Claude Code, Codex, OpenCode and Pi. Last turn follows the agents whose cwd is in the reviewed worktree, else every agent in the review pane's space, so a root-cwd agent's turns count only in its own space. OMP is listed through its `dotfiles:omp` reports, so Send should reach it, but that is unverified. `attach.py` writes `reviewr.toml` with the Herdr theme name on every refresh, links reviewr's config to it once the plugin is installed and nothing is there yet, and that link follows it live; `dt` (`herdr-reviewr`) skips a machine without the plugin and reports another commit or a missing or foreign link, on Mac and WSL. Isolated Herdr 0.9.5 with reviewr v0.49.0 on Mac: toggle open and close, the missing-plugin notification and a live dark/light repaint of a visible pane passed; on 2026-11-07 the claimed-worktree open, toggle off, replace, close from the review pane, Send to one agent and the picker for two, and last turn in the same space but not another passed with fake agents (`REVIEWR_HERDR_TEST_PLUGIN` runs the open and close in `tests/terminal/herdr_test.py`); with reviewr v0.52.1 on 2026-11-18 that test, reviewr's own toggle from the review tab, its close and toggle from another tab, and the PR tab of an `origin` behind an SSH host alias passed, and Send's tab rule is read from upstream's changelog, not re-run; Windows/WSL is unverified |
| Failed-pane retention | Unsupported and accepted; exited panes disappear, including nonzero exits. Native attention is not durable failed-process diagnostics; no retention wrapper is added |
| Image transport | Kitty adapter requests transport only for an explicit WezTerm host. Installed Herdr 0.9.5 and Chafa 1.18.3 rendered actual Mac one-shot/watch images and redrew after split/resize. Capability negotiation across mixed-host attachments remains unverified |
| Image acceptance caveats | One-shot was initially blank and displayed in a later capture after a pane snapshot read and another three-second wait; unproved under Herdr, but Chafa 1.18.3 writes nothing until its terminal probe gets a DA1 reply or times out after 5 s, so an unanswered probe would explain it. Ctrl-C in one-shot or watch exits 130 without a traceback and restores the tty, including when Chafa is interrupted mid-probe |
| Multi-client focus | Native navigation is client-local; public API focus can redirect every attached client, accepted without a custom focus layer |
| Move-to-window | Cmd+Shift+N moves the pane into a new Herdr space in the same window, not a new GUI window: every window attaches to the same server and native navigation is per window, so open another window (Cmd+N) and switch to the space to see it separately. Cmd+Shift+B still breaks a pane out into a tab. Accepted difference from iTerm2 and the tmux/native backups |
| Acceptance | Normal Mac app launch with the approved live links starts themed Herdr. Restarting the old GUI preserved all three tmux pane PIDs and process generations. Isolated dark/light rendering passed. Native Windows/WSL remains unverified |

### Original audit

Assessed 2026-11-06 against release v0.9.5, source commit `2ecf19a92fc3a7fff75b6ce3655ef04f4625ec01`.
This historical assessment predates the accepted Herdr default above; its gate list is not a claim of completed verification.
The scope is the functionality this repository uses from tmux, not every feature tmux offers.

**Verdict: a Herdr-default experimental branch is feasible; a complete parity-preserving cutover is not yet established.**
Core navigation and much of the scripting surface exist.
The difficult work is preserving process/worktree ownership, notification semantics, live-window behavior, terminal protocols and diagnostic retention, not writing TOML.
Typing broadcast and failed-process retention need upstream support or an explicitly accepted behavioral change.
Exact image presentation remains an additional gate.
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
| `bind-key`, user keys and help | `[keys]` action fields, multiple bindings, prefix/direct/indexed chords, custom command descriptions | preserve behavior IDs from `shortcuts.lua`; replace the tmux-specific `ESC[9000+n~` transport, including WezTerm inherited shortcuts |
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
| Native title bar and resizable frame | keep WezTerm host configuration; set a Herdr window-title template | config + verify |
| Left/right Option distinction | retain host mapping and pass ordinary Meta input through Herdr | host-owned + physical-key verification |
| OSC 52 clipboard writes | Herdr has clipboard handling; preserve the explicit host permission policy | verify on Mac and Windows; headless text staging does not prove clipboard delivery |
| Split, clone, fan-out, zoom and break-out | native split/layout/zoom/move plus the exact-argv plugin launcher; retain treehouse allocation/session-ownership rules | high adapter work; failures must never launch agents in the source checkout or reclaim adopted/dirty worktrees |
| Move a live pane to a new native window | move within a Herdr server is proven; launch a host window attached to the intended session/workspace | high-risk adapter; independent client focus, new ID resolution, failed host launch and existing-client behavior need proof; moving to another named server is not `pane.move` |
| Pane/tab close shortcuts | script graceful Claude/Codex/Devin exit, bounded wait and explicit close; retain host-specific confirmation policy | adapter + verify; native close alone does not implement the graceful-exit contract |
| Native window close detaches | Herdr server outlives its client | documented capability + live lifecycle verification |
| Broadcast typing | no synchronize-panes setting, broadcast method or equivalent raw-input plugin hook found | gap; a script that sends one prompt to multiple agents is not typing broadcast or its tab-switch auto-disable policy. Superseded by the popup relay under Accepted implementation decisions |
| Waiting/error/done tint, tab color, badge and notification | lifecycle reports plus custom error metadata, styling rules and existing notification hooks | high adapter work + presentation gaps; native states are idle/working/blocked/unknown, with done derived from unseen idle; do not mislabel errors as done |
| Jump waiting, then failed, then done | existing ordering policy over explicit metadata and pane focus APIs; Herdr has agent views and priority sorting | adapter; prove original age, source ownership and focus acknowledgement instead of trusting built-in priority to mean the same thing |
| Save full scrollback and copy `.agent-local/handoff/` path | reuse destination/write/clipboard policy; selection API for history rather than capped `pane.read` | adapter + API gap; prove complete concurrent-output capture, final partial line and unchanged viewport/focus; settled-history probe is insufficient |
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
| SIXEL preview, `wsl/inline-image.py` | Herdr documents Kitty graphics, including WSL/WezTerm; no supported SIXEL forwarding/rendering path was established; external viewing is not inline-preview parity |
| `skills/shared/scripts/side-pane.sh` | choose the actual inner backend before inherited WEZTERM/TMUX identity; preserve cwd, no-focus split, no-Enter staging, multiline rejection and safe close; runtime probe validates only the primitive operations |
| OpenCode resumed clone/fan-out | port `wsl/opencode_session_{owner,clone,fanout}.py` and `program_clone_lease.py` together; retain owner UID, process generation/TTY, service-home, session fork and lease rollback checks |
| Agent hooks and shared-service routing | update `bin/agent-notify.sh` (picks the backend), `wezterm/notify.sh`, `wsl/notify.sh`, `wsl/opencode/bootstrap-notify.js`, Codex/OMP routes and shell terminal-target publication; resolve each event's actual server/terminal, never a service's startup pane |
| Hook/config ownership | `harness/managed.json` and `harness/apply.py` remain the sole writers for owned agent config; Herdr's integration installer must not become a competing writer; distinguish session-resume hooks from status authority |
| Setup, drift and activation | update Brewfile/WSL package facts, links, frontend selection, `components.json`, `dt`, binding generator/gap records and test units (`test-impact.toml`); no bootstrap or live link switch during the assessment |

### Intended branch architecture and lift

Use one selected multiplexer per host window, not nested Herdr/tmux.
Keep iTerm2 native behavior and WezTerm's native escape hatch unchanged.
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
| Keys, basic layout, themes and macro surface | medium | all 46 routes plus WSL prefix macros mapped; no accidental outer-host panes; generated references agree; popup context and reload tested |
| Identity, exact-argv launch, clone/fan-out and resumed sessions | high | real process/lease receipts; argv/cwd fidelity; stable terminal identity across moves; no same-checkout fallback; rollback preserves dirty/adopted resources; Mac and Linux process contracts |
| Hook routing, attention state and presentation | high | waiting/error/done ordering and clearing; stale/shared-service events rejected; managed integrations preserved; real agent approval/interruption/failure cycles |
| Selection, scrollback, safe openers, preview and side-pane helpers | medium to high | full-history export under output, clipboard only after successful write, literal staging, no focus theft, validated picker targets, image acceptance on Windows |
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
A new Herdr runtime test file is a test-impact unit when `test-impact.toml`'s globs match it; add a glob when they do not.

Use `test-impact run` per slice and `tests/run.sh --strict` at integration.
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

## Rex (opt-in)

Rex (beta, Mac app) is its own multiplexer, so it replaces WezTerm and Herdr together, not one of them.
`rex/init.lua` binds the chords and defines the actions; `wsl/rex_commands.py` answers what Rex cannot (exact argv, worktree leases, files) and runs the fzf popups; `rex/watch.lua` is the one long-running script, for events and timers; `rex/notify.sh` reports agent state.
Rex runs `init.lua` inside its server: Lua 5.1, a `PATH` of `/usr/bin:/bin`, no `rex` CLI, and 30 s per action.
Evidence, 2026-11-11: "live" ran the action with `rex do` against a real server (0.1.0-preview.14); "fake" is `tests/terminal/fixtures/rex_init_test.lua`.
Key presses: `tests/terminal/rex_uat.py` sends the real chords through System Events into a session of its own and checks each on the server; its last run that day passed 51 of 51 (the editing keys and Option as Meta, typing speed, paste, splits, focus, resize, zoom, clone of a shell, broadcast with a reload and a tab switch during it, the pane pickers, the shortcut list, clear, save scrollback, open path, reviewr, both agent jumps, tabs, the scroll keys, the last pane).
`rex_uat.py agents` runs real agents in a session of its own (Devin: 9 of 9, its question to the notification to the jump to the exit; Claude Code: started, cloned into a leased worktree and closed, its permission prompt not reached because the account was at its usage limit), and `rex_uat.py leases` a leased fan-out and a refused clone (6 of 6).
`rex_uat.py agents g-claude g-omp g-opencode` runs the work pack's launchers, which pass the agent an approved set of variables without `REX_BLOCK`: Claude Code 15 of 15 (permission prompt, hook record with kind and message, one notification, jump, approve, done, clone, close on `/exit`), OMP 8 of 8 and opencode 9 of 9 (a question, the record, the notification, the jump, the answer, done, close).
`rex_uat.py agents codex` runs Codex in the primary checkout, which it must already trust: 9 of 9 (a command it needs permission for, its own blocked record, the notification, the jump, the approval, done, close).
`rex_uat.py mouse` takes the pointer: 12 of 12 with the tabs above the panes (the rows below that name it). It now finds the pane on screen from a screenshot; with the tabs beside the panes 11 of 12 passed, the divider drag missing, and the wider search for the divider written after that has not run.
It does not press the session picker, Go to Anything, the palette, previous and next session or fullscreen; those are checked by hand.
Rex is not a target in the binding reference, so `utils/tools/terminal_bindings.py` does not check it; its `Cmd+/` list is built from `rex keymap`.

### Rex keys

`rex/init.lua` writes one chord list in Mac keys; a WSL server binds them on Alt wherever a Mac has Cmd, because `cmd` would otherwise land on Ctrl, the shell's own modifier.
The Windows client asks its own Windows server for the keymap, so `bootstrap.ps1` writes `%APPDATA%\rex\init.lua` from `rex/client-keys.lua`: the same Alt chords, with the three config actions that have a client action (close pane, close tab, paste) bound to that action instead.
The 12 config actions the client does not provide (clone, fan-out, review, broadcast, pick pane, swap pane, pane to a tab, open path, save scrollback, appearance, shortcut help) keep no Windows chord; they still run on Alt in a WSL session and on Cmd on the Mac.
`tests/terminal/fixtures/rex_init_test.lua` holds the WSL server's chords; `windows/tests/test_rex.py` holds the install.
The client ships no Catppuccin: the palette's Import Theme File (or `rex do` with `client.theme.import`) takes `rex/themes/catppuccin-latte` and `-mocha` and writes `%LOCALAPPDATA%\Superlogical\Rex\palettes`, setting each as a mode's palette.

| Key | Mac | Windows |
|---|---|---|
| New tab, tab 1 to 9 | Cmd+T, Cmd+1-9 | Alt+T, Alt+1-9 |
| Previous/next tab | Cmd+Left/Right, Cmd+Up/Down | Alt+Left/Right, Alt+Up/Down |
| Move tab, rename tab, close tab | Cmd+Shift+Left/Right, Cmd+Shift+L, Cmd+Shift+W | Alt+Shift+Left/Right, Alt+Shift+L, Alt+Shift+W |
| Split right, split below | Cmd+D, Cmd+Shift+D | Alt+D, Alt+Shift+D |
| Next/previous pane | Cmd+], Cmd+[ | Alt+], Alt+[ |
| Focus pane by direction | Cmd+Opt+arrows | Ctrl+Alt+Shift+arrows |
| Resize pane | Cmd+Ctrl+arrows | Ctrl+Alt+arrows |
| Zoom pane, fullscreen | Cmd+Shift+Enter, Cmd+Enter | Alt+Shift+Enter, Alt+Enter |
| Close pane (an agent exits first on a Mac) | Cmd+W | Alt+W |
| New session | Cmd+N | Alt+N |
| Previous/next session | Cmd+Shift+Up/Down | Alt+Shift+Up/Down |
| Session picker, Go to Anything, palette | Cmd+K, Cmd+P, Cmd+Shift+P | Alt+K, Alt+P, Alt+Shift+P |
| Find | Cmd+F | Alt+F |
| Copy, paste, select all | Cmd+C, Cmd+V, Cmd+Shift+A | Alt+C, Alt+V, Alt+Shift+A |
| Scroll a page | Cmd+Up/Down | Shift+PageUp/PageDown |
| Light and dark mode | Cmd+Shift+T | palette only (Switch Appearance Mode takes a mode; the shared state stays the Mac's) |
| Copy, paste, select all | Cmd+C, Cmd+V, Cmd+A | Alt+C, Alt+V, Alt+Shift+A |
| Clone pane, clone below | Cmd+E, Cmd+Shift+E | Alt+E, Alt+Shift+E |
| Fan out, broadcast | Cmd+Shift+G, Cmd+B | Alt+Shift+G, Alt+B |
| Pane by letter, swap with a pane | Cmd+J, Cmd+Shift+J | Alt+J, Alt+Shift+J |
| Save scrollback, light/dark, review pane | Cmd+Shift+S, Cmd+Shift+T, Cmd+Shift+V | Alt+Shift+S, Alt+Shift+T, Alt+Shift+V |
| Open a path from the screen | Cmd+Shift+O | Alt+Shift+O |
| Clear scrollback | Ctrl+Cmd+K | Ctrl+Alt+K |
| Shortcut list | Cmd+/ | Alt+/ |
| Word back/forward, delete word, delete to line start | Opt+Left/Right, Opt+Backspace, Cmd+Backspace | Ctrl+Left/Right, Ctrl+Backspace, Alt+Backspace |
| Scroll a page, quick select, newline in OMP | Shift+PageUp/PageDown, Ctrl+Shift+Space, Shift+Enter | the same |

| Behavior | Rex | Evidence |
|---|---|---|
| Split, focus, next/previous pane, zoom, new tab, Cmd+1-9, find, word and line editing (Opt+arrows, Cmd+Backspace) | Rex defaults on the same chords, unbound on a Mac; a WSL server binds them on Alt, and the editing ones on Ctrl and Alt as a Mac does, for the Windows client, whose own defaults differ | Rex's default list; keys not pressed |
| Tabs: previous/next (Cmd+Left/Right, and Cmd+Up/Down for tabs kept in a column beside the panes), move (Cmd+Shift+Left/Right), rename (Cmd+Shift+L), close (Cmd+Shift+W, the `close_tab` action) | `client.tab.*`; `close_tab` is `session.close_window`, then the tab that moved into the closed one's place is made active (`session.focus_window`), the last tab when the closed one was last,, where the user saw the app select the first tab after a close (2026-11-11; the server alone keeps the neighbour) | key test; Cmd+Up and Cmd+Down pressed in a scratch session, each showed the other tab |
| Pane resize (Cmd+Ctrl+arrows), break out to a tab (Cmd+Shift+B), fullscreen (Cmd+Enter), Opt+Backspace | `pane.resize` with WezTerm's 5 and 3 (Rex's unit is unverified), `pane.move_to_new_tab` on a Mac, `client.window.fullscreen.toggle`, `pane.send_key` | keymap loads |
| Break a pane out into a new tab | Mac: `pane.move_to_new_tab`. The Windows client has no such action (a pane dragged between tabs makes one), so Alt+Shift+B there opens `pane.move_to_tab`'s picker instead | `rex -C <client> actions`; keymap loads |
| Previous/next space (Cmd+Shift+Up/Down) | `session.previous`, `session.next`: a Rex session is what a Herdr space was | keymap loads |
| Shift+Enter inserts a newline in OMP | `com.superlogical.terminal.write` sends CSI-u `[13;2u` | keymap loads |
| Clone into a new worktree (Cmd+E, Cmd+Shift+E) | `clone`: the same lease policy as every frontend (`program_clone_lease.allocate`); a shell gets a plain split, a program its own treehouse lease and a shell after it exits, a refused lease a shell that prints the reason | key test: a shell clones as a plain split; `agents`: a live Claude Code cloned into a leased worktree in 2.2 s; `leases`: a clone from a commit no branch holds opened the shell that says why; fake |
| Fan out into a grid (Cmd+Shift+G) | `fan_out`: `panes.lua`'s sizes (75x22 cells, 2 rows, 8 panes), one lease per program cell; a failing cell stops the grid and keeps what launched | key test: a shell fans out; `leases`: a 2x2 of a program, three leases, 6.8 s of the 30; fake |
| Move the pane into a new window (Cmd+Shift+N) | `pane_to_window` queues `pane.move_to_new_tab`, then `client.tab.move_to_new_window` | fake; not run: needs the app |
| New window (Cmd+N) | `session.new`: a Rex window is a tab, and a session is the unit a project lives in, so the chord that opens a window elsewhere makes a session here; Rex's New Session stays in the palette and the sidebar. The new session's window shows Empty session until Cmd+T (Rex's default) opens its first tab | live: Cmd+N created a session, Cmd+T its first tab (the UAT's opener, `rex_uat.py`) |
| Close pane; an agent exits first (Cmd+W) | `close_pane`: Claude, Codex and Devin get Ctrl+C, then `/exit` or `/quit` and up to 5 s, then `block.close`; a pane that closed itself when its agent went counts as closed, a tab's last pane leaves the tab in its place active, and the session's last pane ends the session, then `session.select` (queued to the app) shows the session that moved into its place, or the last, not the first the app shows (live: `rex do close_pane` on a session at the end of the list ran and ended it; the app's choice not seen) | key test: closes a pane, and the last one ends the session; `agents`: Devin left on `/exit` in 2.1 s, a cloned Claude closed in 1.7 s; fake |
| Broadcast typing to the tab (Cmd+B) | 142 typing keys are bound to functions that mirror to every terminal in the tab while a broadcast is on and otherwise leave the key to the pane; Cmd+V is an action that pastes into all of them or, off, queues the app's paste; the tab label carries `● BROADCAST`; a key typed in another tab ends it. Not a key mode: entering one raised a panel of its 140 keys that Hide Key Sequence Hints did not hide | key test: on, mirrored, off, a config reload during it, a tab switch during it, paste; 60 characters typed through the functions in 0.7 s; fake |
| Agent waiting / failed / done | `bin/agent-notify.sh` routes a pane with `REX_BLOCK`, or with `TERM_PROGRAM=rex` where a launcher kept that and dropped `REX_BLOCK`, to `rex/notify.sh`, which writes an OSC 7501 record `agent-hook` (blocked, error, done, working, idle). `app` is the nearest agent above the hook inside the pane (claude, codex, devin, opencode, omp; none found, no `app`). For a wait, Claude Code's `Notification` event on stdin adds `kind` (`permission_prompt`: permission, `elicitation_dialog`: question) and `msg` (its message as one line); the read is bounded (0.1 s, 64 KiB) and skipped for a terminal. Rex draws its own tab indicator and activity list from the record; the notification is `rex/watch.lua`'s (below) | live: a hook-style call under a process named like an agent set `app` on working and done records, one under no agent set none, `clear` removed the record; a Claude-shaped wait was captured to a file inside the pane; fake: `tests/terminal/rex_test.py` runs the walk over a fake `ps` and every stdin case. `agents`: Claude Code's hooks under `g-claude` wrote the wait with `app`, `kind` and `msg`, then done; opencode's plugin under `g-opencode` (a private server, so inside the pane) wrote waiting and done. Both ran this checkout's router and plugin, not the installed links |
| Agents that report their own status | Rex takes OSC 7501 from the program itself, beside the hook's `agent-hook` record: Claude Code (`claude-code`: working, blocked with kind and message, done), OMP (working, blocked with the question's text, done; a pack profile links no notify extension and needs none), opencode (working, blocked as a question, then idle: its done is the plugin's record), Codex (working, blocked as a permission, done) and Devin; Freebuff, from the local build (`freebuff/patches/`): idle at launch, working, blocked as a question, done when a turn settles, cleared on exit | `agents`, each agent's states as printed by the run; Freebuff: idle, working, done and the clear on quit read from a pane (live, 2026-11-11); the question state is a unit test only |
| Jump to the next agent that needs you (palette; no key, by request: Cmd+Down walks the tabs) | `jump_agent`: waiting, then failed, then done, within the session; Rex's Activity sidebar (Cmd+.) covers every session | live |
| Save scrollback to `.agent-local/handoff/` and copy the path (Cmd+Shift+S) | `save_scrollback`: Rex's `format`, then `wsl/scrollback.py export`, then the clipboard. A pane on the alternate screen has one page of history, so the action names its foreground process and the helper puts a Claude Code session's conversation (user and assistant text, no tool calls) ahead of that page | live for a shell pane. The full-screen case, 2026-11-14: fake, and the helper run against a live Claude Code 2.1.322 pane wrote 10 user and 28 assistant turns where the capture held 29 lines; the key not pressed |
| Light and dark toggle (Cmd+Shift+T) | `toggle_appearance` flips the shared state file and queues `client.appearance.switch_mode` with that mode | run once each way against the app: the state file and Rex's appearance both changed and changed back; fake |
| Notification when an agent waits or fails | Two senders, one per case. Behind another app or a locked screen, Rex posts a status report itself, under its own name; by its settings reference a click opens the tab (Settings > Notifications > Program Activity, on without being set on this build). In front it shows only the tab's dot, so there `rex/watch.lua`, a `rex do --all` script, posts: a status record entering `blocked` or `error` becomes a macOS notification with the app, the kind and message, and the session and tab; once per pane per wait, so an agent and its hook do not double up. The watcher asks `lsappinfo` which app is in front and stays quiet when it is not Rex; an answer it cannot read counts as in front | live, from the notification daemon's log: with Rex behind WezTerm one notice, Rex's; with Rex in front one, the watcher's; before the front check both posted behind another app. `agents`: Claude Code's own record and its hook's, 6 s apart, made one notice, titled with the first record's app (`claude-code`); live: stubbed notifier against a scratch session; fake: `tests/terminal/fixtures/rex_watch_test.lua` |
| A light or dark toggle made in another terminal | `rex/watch.lua` reads the shared appearance word every 2 s and asks the app for `client.appearance.switch_mode`; needs Remote Control (gaps) | the same run: the app followed the file through the watcher's `client.appearance.switch_mode` within 5 s; fake |
| One watcher, restarted on reload | the last block of `rex/init.lua`: a load by a server ends any `rex do …/rex/watch.lua --all` of the user and starts one; `rex config check` and `rex do init.lua --action` leave it alone; it exits when the server goes away | fake; live: the check and a trial run left a running watcher alone, the kill pattern ended it, `rex do` exited on a dropped connection |
| Clear scrollback (Ctrl+Cmd+K) | `com.superlogical.terminal.clear`; Cmd+K stays Rex's session picker by request, and this chord has no Rex default | live: 205 lines cleared to the prompt line; key not pressed |
| Shortcut help (Cmd+/) | `shortcut_help` opens a floating pane running fzf over `rex keymap --json` (`wsl/rex_commands.py shortcuts`): every key `init.lua` binds outside key modes, then a fixed list of Rex defaults | live: list, filter, Enter and Esc close, focus returns; fake. App action titles need the pressing client's id, checked by running the program in a pane |
| Pick a pane by letter (Cmd+J), swap with a pane by letter (Cmd+Shift+J) | `pick_pane`, `swap_pane`: a floating fzf list of the tab's terminals (`wsl/rex_commands.py pick-pane`, Herdr's `choose`); the program runs `rex focus` / `rex swap` itself and restores focus, since Rex does not when a floating pane closes; one pane does nothing | live: jump, swap, Esc, q, Enter, a pane closed mid-list, single pane; fake |
| Open a path from the screen in fresh beside the pane (Cmd+Shift+O) | `open_path`: the keyboard form of Cmd+Shift+click. A floating fzf list (`wsl/rex_commands.py open-path`) of the files named in the pane's newest 300 lines, newest first, found with `quick-select.py`'s extraction and `open-file.py`'s `resolve_target` from the pane's cwd, then its git worktree root; the choice runs `rex split --split=right` with `fresh <path>:<line>:<col>` started in the worktree root (else the cwd), focused | live: list, `path:line:col`, a root-relative path, outside a repo, Esc, no paths (closes quietly); fake. Key not pressed |
| Quick select (Ctrl+Shift+Space; palette: Open a URL from the Screen) | `quick_copy`, `open_url`: a floating fzf list (`wsl/rex_commands.py quick-select`) of the paths, hashes and URLs in the pane's newest 300 lines, `quick-select.py`'s patterns; the choice is copied, or for a URL opened with `open-url.py` | fake |
| Double click, triple click and a drag copy the selection | Rex's Copy on selection (Settings > Terminal > Selection, off by default; `BOM.md` has the command), with its copy animation where WezTerm shows a toast | `mouse`: each copied with the setting on; with it off each only selected |
| Cmd+click opens a URL or an OSC 8 link | Rex's own | `mouse`: both fetched a local page through the browser |
| A program's mouse reports, and Shift+drag to select past them | Rex's own: clicks and the wheel go to a program that asks for them (SGR 1006), and Shift+drag selects and copies | `mouse` |
| OSC 52 clipboard writes | Rex's own; no prompt on this build | `mouse` |
| Click to focus a pane, drag a divider to resize | Rex's own | `mouse` |
| Typing keeps the scroll position | Rex's own; it has no setting for it | by screenshot: scrolled up 11 lines with the wheel, typed two characters that reached the shell, the view stayed |
| Scroll a page (Shift+PageUp, Shift+PageDown) | `client.scroll.page_up`, `client.scroll.page_down`; Rex binds neither by default | key test |
| Previous agent (palette; no key: Cmd+Up walks the tabs) | `previous_agent`: the panes of the session holding a status record in any state, in tab order then view order; focuses the one before the pressed pane and wraps; no other agent does nothing | live: order, wrap across tabs, a non-agent origin, no-op; fake. Key not pressed |
| Project workspace picker (palette: Switch Project Workspace) | `workspace`: a floating fzf list (`wsl/rex_commands.py workspace`) of the sessions and the directories `zoxide query -l` knows; a directory's session is the one labelled with the directory (home as `~`), created with `rex new <label> -c <dir>` when absent; the switch is the app's `session.select`, which needs Remote Control (gaps) | live: the list against real `rex ls` and zoxide, create and reuse with the select stubbed to refuse; fake; the switch works in the app (user, 2026-11-11) |
| Diff review, reviewr (Cmd+Shift+V) | `review`: reviewr's UI is an ordinary program (`herdr-reviewr <worktree>`, its README's "Without herdr"), so the action splits it to the right of the pane on the git worktree of the pane's cwd; pressed again, or from the review pane, it closes the tab's review panes (found by foreground process name), unsent comments with them; outside a worktree it does nothing | live: opened on a worktree (branch scope against main, file list drawn), second run closed it; fake. Key not pressed; Send and last turn not tried |
| A side pane opened by an agent (`skills/shared/scripts/side-pane.sh` `run`, `stage`, `close`; `side-diff.sh` goes through it) | `rex split` right of the caller's block (`REX_BLOCK`) in the caller's directory with `--focus=false`; `rex send` types a staged command without Enter; `rex block close` takes a block id only. tmux or Herdr inside a Rex pane keeps its own branch. `-s` goes only when `REX_SESSION` is exported, so a harness shell that kept only the block still splits and closes, and `TERM_PROGRAM=rex` alone anchors on the focused block, as `bin/agent-notify.sh` allows | live: run, stage, close and `side-diff.sh` from a scratch pane, focus stayed on the caller; a split and a close by block id with no `-s` (2026-12-04); fake (`tests/skills_shared/side_pane_test.py`) |
| Catppuccin Mocha, or Latte with the ink accents | `rex/themes/catppuccin-mocha` and `catppuccin-latte`, Ghostty-format files in WezTerm's slots, pinned to `theme/palette.json` by `tests/repo/palette_test.py`; `import_themes` queues `client.theme.import` for both, then Light theme and Dark theme are set by hand in Settings > Themes (`BOM.md`) | files tested against the palette; imported into the app through `client.theme.import`: Latte became the light theme and Mocha the dark one |
| Panes survive closing the window | Rex's server keeps sessions | Rex's design; not exercised |

### Rex gaps

| Behavior | Why |
|---|---|
| Font, 160x44, inactive-pane dimming | App settings (Terminal > Typography, Interface > Active Pane), not `init.lua`. `dt setup --rex` writes the font to the app's defaults (`BOM.md`), which the app reads only at launch: JetBrainsMono Nerd Font at 14 drew 17x37 px cells after a restart, where plain "JetBrains Mono", a family only WezTerm carries, silently fell back to Rex's own font (17x33). The weight (WezTerm's Medium), the window size and dimming are not set. Option reaches programs as Meta (key test); a left and right split is unverified |
| Pane tint and the orange/red/green tab colors | Rex owns presentation of a status record; the protocol carries state, not color |
| Appearance follow and the workspace switch need Remote Control | `rex/watch.lua` and the workspace picker can only ask the app when Remote Control is on (`BOM.md` has the command) and exactly one app is connected; without it the watcher retries with a doubling wait (up to about 8.5 min) and the picker says to press Cmd+K |
| Notification attribution while Rex is in front | the watcher's notice is posted with `osascript`, so macOS shows it as Script Editor's and applies Script Editor's notification settings, and clicking it does not focus the pane (Jump to the Next Agent in the palette, or Cmd+., does). Rex posts none of its own in front, and a script has no way to post as Rex |
| Previous agent order | Rex has no agent list; a pane counts while it holds a status record. Rex keeps a record after the process that wrote it exits (a hook's record outlives the hook at once), so `jump_agent` and `previous_agent` skip a pane whose foreground is a bare shell with no shell above it, the prompt after the agent quit; a wrapper script keeps its shell above it and still counts. What stays: an agent that exited while another program (an editor) is in the foreground, and a nested shell, still count until a `clear` record (live: foreground and ancestors read at the prompt and under a command; the stale record read after its writer exited; fake) |
| Copy mode (select text with the keyboard) | Rex documents none; the mouse selects, and quick select copies paths, hashes and URLs |
| Move a pane to another session | Rex has no action for it; Herdr's move to a new space has no counterpart |
| reviewr's Send and last-turn scope | both need Herdr's socket, which a Rex pane has none of; copy comments with `y` and paste them. Rex has no worktree claims either, so the review is of the pane's own cwd, the primary checkout for an agent that only claimed a worktree |
| Cmd+click and Cmd+Shift+click on a path | Rex has no mouse bindings in `init.lua` and no link rules. Its own Cmd+click hands the file to the app macOS picks for it (TextEdit for a `.txt`), with no line or column, where WezTerm opens the editor; Cmd+Shift+O lists the paths and opens one in fresh (`mouse`) |
| A plain click copies a link's text; `owner/repo#123` and Jira keys are links | a plain click on a URL copies nothing (`mouse`), and Rex links only what it detects itself. Quick select copies URLs, paths, hashes and `owner/repo#123` |
| Option+click moves the cursor | not in Rex: the click does not move it (`mouse`), as in WezTerm's Herdr default |
| Clone or fan-out of an agent a launcher started | the clone replays the command line (`wsl/program_clone_lease.py`), so what the launcher put in the environment is lost: a clone of `g-claude` started plain `claude` on the other account (`agents`). The code is shared, so every frontend should do the same; not run there |
| Tab label `<agent> · repo@branch · task` | Rex titles its tabs itself |
| Idle shells cleaned up | not built; Rex scripts can react to events (`rex do` with `rex.on`) |
| Codex's hook record | none appears under the shared app server, for the wait or for the end of the turn; Codex's own record carries both, with the kind, so nothing is lost. Cause (2026-11-11): the server (`codex app-server`) is a detached daemon with no tty, started from an earlier pane, so its environment holds that pane's `REX_BLOCK` (a closed block on the machine checked); the hook routes to `rex/notify.sh`, which finds no tty above it and writes nothing. The same shared-server limit as the Mac row of the agent table; `codex --no-daemon` runs the hook inside the pane |
| opencode done and failed under the shared service | opencode's own record goes working to idle with no done (live, 2026-11-11: a turn in a normal launch, then the record cleared on quit). The plugin now covers it: the service gets `REX_BLOCK` from the session's env (the way it gets a WezTerm pane), asks `rex block call process` for the block's shell and reads that process's tty with `ps`; `wezterm-notify` then writes the record there (`REX_NOTIFY_TTY`; live: a `done` and a `waiting` written from outside a pane reached its record). A launcher that drops `REX_BLOCK` leaves the service nothing to find. Fake: `wezterm/opencode/test.mjs`. End to end (live, 2026-11-11): with the service restarted on this checkout's plugin, a turn in a normal launch went working, idle, then an `agent-hook` `done` with `app=opencode`, and the record cleared on quit; the blocked path is the fake only. `~/.local/bin/wezterm-notify` links to the primary checkout's `bin/agent-notify.sh`, so no Rex hook reaches `rex/notify.sh` until this branch is merged there |
| Windows | the alpha Windows client renders a WSL Linux server over SSH (`BOM.md`, "Rex (opt-in, Windows client with a WSL server)"); that server binds the Mac chords on Alt, since `cmd` is Ctrl there and the shell wants it, and the client's own Ctrl chords for Rex's defaults stay as extras; the keys have not been pressed on the Windows client |

Rex defaults these bindings replace: Go to Directory and Find Previous (Cmd+Shift+G), toolbar layout (Cmd+Shift+S), next prompt (Cmd+Down), previous prompt (Cmd+Up), toggle sidebar (Cmd+/), split up and down (Cmd+Shift+Up/Down), split left and right (Cmd+Shift+Left/Right), line start and end (Cmd+Left/Right), close window (Cmd+Shift+W), best-fit split (Cmd+Enter) and its own close (Cmd+W). All stay in the command palette.

Against the native-candidate list under "Opt-in frontends": agent state through OSC 7501, an exact-argv launch and a focused-pane process query are met and exercised here; pane and tab styling exist as app settings; a stable release and Windows support reaching `wsl/` are not met.

## Orca (opt-in host)

Orca draws one terminal that runs the Herdr client (`wezterm/herdr/attach.sh`) and a browser tab beside it, where `av` pages open.
Every behavior is Herdr's, as under WezTerm: Orca adds none and has no column in the table above.
`orca/plugin` types, for each Mac chord WezTerm's Herdr mode binds, the bytes WezTerm sends for it: Herdr's prefix and the input in `herdr/bindings.json`.
`utils/tools/orca_plugin.py` writes the plugin and `orca/keybindings.json` from `docs/terminal-bindings.json`, so a chord changed for WezTerm changes here.
Evidence, 2026-11-17: `orca terminal send` drove a scratch Herdr session in Orca 1.4.250 with these bytes, and on Orca 1.4.261 the approved plugin's worker starts and answers; the Herdr client names its terminal `<space> - Herdr`, the title the worker looks for. No chord was pressed.

| Gap | Why |
|---|---|
| Orca before 1.4.254 | a plugin chord ran in app focus only, so none reached a focused terminal; the manifest asks for 1.4.254 |
| A chord pressed while focus is outside the Herdr terminal | the plugin cannot see focus: a chord Orca runs still goes to Herdr, so Cmd+W would close a Herdr pane, and the preset leaves no chord that closes a browser tab; whether Orca runs a plugin chord from a page is not checked |
| WezTerm's own default chords, which its Herdr mode re-points at Herdr: copy mode (Ctrl+Shift+X), quick select (Ctrl+Shift+Space), page scroll (Shift+PageUp, Shift+PageDown), Ctrl+Tab and the Ctrl+Shift ones | not forwarded: the plugin takes the chords of the binding reference, and these are not in it; type Herdr's prefix, then `[`, `Q`, `u` or `d` |
| Chords WezTerm handles itself: word-wise editing, Shift+Enter, shortcut help, fullscreen | not forwarded, since they never reach Herdr; Orca's own keys apply, unchecked |
| Light and dark | the plugin has no file access, so Orca's own colours do not follow `~/.local/state/dotfiles/appearance`; Herdr's do |
| Inline images | `wsl/inline-image.py` asks for Kitty transport only under WezTerm, and Orca's terminal is xterm.js |
| Right-click and wheel scrolling in the Herdr terminal | open upstream reports for a full-screen TUI in Orca's terminal; not checked here |
| A workspace with no Herdr terminal | the preset takes Orca's own shortcuts off the forwarded chords in every workspace, so there Cmd+T, Cmd+W, Cmd+D and the rest do nothing, and Orca says the plugin command failed |
| Plain Orca terminals, with the plugin off and no Herdr client | nothing is forwarded: every chord is Orca's own. Its sidebar lists worktrees, not agents, so the nearest thing to the agent chords (Cmd+Up, Cmd+Down) is its previous and next worktree, which Orca keeps on Cmd+Shift+Up and Cmd+Shift+Down while plain Cmd+Up and Cmd+Down scroll its terminal to the top and bottom. `BOM.md` (Orca) names two lines, set by hand, that put the two actions on both pairs; with them Cmd+Up and Cmd+Down also switch worktree inside Orca's text fields, and `dt setup --orca` takes them off again, since all four chords are forwarded ones. Evidence, 2026-11-17: Orca 1.4.261's own matcher takes Cmd+Up for previous worktree from a file with those lines and not from one without; the scroll, the text fields and Reload from disk are read in its code. No key was pressed |
| A Herdr terminal whose pane was given a title by hand in Orca | the worker finds the terminal by the title Herdr gives it, and Orca hands a plugin the pane title in its place (read in Orca's source, not tried) |
| Two Herdr terminals in one workspace | the plugin types into the one terminal titled `<space> - Herdr`, and into none when there are several |
| Windows | Mac chords only: Orca's `Mod` is Ctrl elsewhere, where these chords belong to the shell |

## Checking parity

1. Open the terminals, press `Cmd+/` in each, compare the lists.
   For Rex, `python3 tests/terminal/rex_uat.py` presses its shortcuts and checks them on the server; it takes the keyboard for about two minutes and stops when Rex is not in front.
2. `iterm2/install.sh --check` for the iTerm2 half; WezTerm reloads on save and `wezterm/tests/run.sh` covers the Lua.
3. In iTerm2 and the explicit WezTerm tmux/native backups, `wezterm-notify waiting`, `error` and `done` should tint, color the tab and badge orange, red, green.
   In Herdr these helpers must do nothing; exercise real agent prompts and completions to check Herdr's native detection, attention and notifications instead.
   On Windows, use the desktop probe for the native backup notification path.
   Existing WSL tint tests cover the explicit tmux backup, not Herdr.
4. On Windows, `pwsh -File wezterm/tests/run.ps1` covers the Windows-to-WSL crossing: argument quoting through `wsl.exe`, UNC files, Git, scrollback export, status files and the zsh hook.
   It cannot see key presses, rendering or toasts; check those by hand.
