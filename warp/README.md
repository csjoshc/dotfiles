# Warp footguns

Read before editing anything here. The iTerm2 list is `iterm2/README.md`, the WezTerm one `wezterm/docs/api-gotchas.md`.
Facts below come from Warp's open-source client (https://github.com/warpdotdev/warp); recheck them after a Warp upgrade that changes behavior.

## Files

- Bootstrap owns keys, not files: `SETTINGS` in `~/.warp/settings.toml`, `BINDINGS` and `UNBIND` in `~/.warp/keybindings.yaml`, plus the whole of `~/.warp/themes/bootstrap.yaml`.
  A managed key changed in Warp's Settings comes back on the next `warp/install.sh`; change it in `lib/warp_config.py` instead.
- `settings.toml` hot-reloads and Warp patches it key by key, keeping comments.
  The installer patches lines the same way, then re-parses and refuses any result other than "old file plus managed values"; a layout it cannot patch (dotted keys, a managed key written as its own table) stops the run with nothing written.
- `keybindings.yaml` is read only at launch: quit and reopen Warp after an install that changed it.
  Every edit in Settings > Keyboard shortcuts rewrites the whole file (comments and order are lost), and a file Warp cannot parse is treated as empty, so its next edit keeps only that one binding.
  The installer refuses anything that is not a flat `action: keys` map rather than guess.
- Removing an entry from `BINDINGS` or `UNBIND` does not remove it from the live file; delete the line in `~/.warp/keybindings.yaml` too.
- Backups go to `~/.warp/bootstrap-backups/`, never `themes/`: Warp loads every YAML file under `themes/`, including subfolders and links.

## Keys

- Warp gives its focused input editor and a running command priority over workspace shortcuts. Bootstrap unbinds conflicting Home/End and selection actions and the running-command cursor actions for Cmd+Left/Right and Cmd+Shift+Left/Right, so those chords switch or move tabs; Ctrl+A/E still move to the input line's start/end.
- Two actions on one key have no defined winner. When a binding takes a key Warp already uses, add the old action to `UNBIND`.
- Cmd+Shift+W also belongs to a standard macOS Close menu item that cannot be rebound. Check once after an upgrade that it closes the tab, not the window.
- Key bindings can only invoke Warp's built-in actions; they cannot invoke a particular workflow or emit text. YAML Workflows are searchable commands, not send-text macros.
  Full-screen apps get Warp's own encodings: Option+arrows send `CSI 1;3D`/`CSI 1;3C` (not `ESC b`/`ESC f`), Cmd+Backspace sends nothing, and Shift+Enter sends `CSI 13;2u` only after the app enables the kitty keyboard protocol.
- `extra_meta_keys.left_alt` turns left Option into Meta everywhere, so it no longer composes symbols; right Option still does.
- Warp's input editor replaces ZLE at the prompt: zsh `bindkey` widgets (autosuggest-accept, fzf) run only inside full-screen apps.

## Workflows and macros

- Warp's closest built-in command macro is a YAML Workflow. Personal files live in `~/.warp/workflows/`; repository-scoped files live in `.warp/workflows/`. Warp searches these through Workflows (`Ctrl+Shift+R`) or the Command Palette (`Cmd+P`), then inserts the command into the input editor for review/editing before execution.
- These file-based workflows stay local; Warp Drive workflows and aliases are a separate account-backed feature. Bootstrap does not install or manage workflow files.
- A key in `keybindings.yaml` can invoke only a built-in Warp action. It cannot invoke a specific workflow, send text or emulate terminal key sequences in full-screen apps.

See [Warp YAML Workflows](https://docs.warp.dev/terminal/entry/yaml-workflows) and [Warp Drive Workflows](https://docs.warp.dev/knowledge-and-collaboration/warp-drive/workflows).


## Scripting and notifications

- Warp's agent layer is its own: `cli_agent_sessions/plugin_manager` installs hooks into Claude Code, Codex and Gemini and drives `notifications.preferences.is_needs_attention_enabled` / `is_agent_task_completed_enabled`, the tab dot (`appearance.tabs.show_indicators_button`) and the agent panel (`workspace:toggle_agent_management_view`). `SETTINGS` pins those on; `notifications.preferences` is patched per key so sound and the password-prompt toast stay yours. No failed event exists.
- Third-party agents (Devin, Claude Code, oh-my-pi, OpenCode) in a Warp pane read their own files; Warp adds nothing and needs nothing. Warp's own Agent reads the repo root and cwd `AGENTS.md` (all caps; `WARP.md` wins if both exist; registered in `warp.sqlite` `project_rules`) but never `~/AGENTS.md`: its Global Rules live in Warp Drive, not a file, so the global memory file only reaches it through a Global Rule that points at `~/AGENTS.md`. Not set up here; nobody uses that agent.
- The input editor re-wraps pasted text and can insert spaces or breaks inside a long command (PR #72's squash subject landed as `opt    -in`). Stage short commands, or paste into the rich input (`Ctrl+G`).
- `shift-cmd-A` for the agent panel was not checked against Warp's default table (defaults are not stored as strings in the binary); if Settings > Keyboard shortcuts shows a conflict, add the loser to `UNBIND`.
- `keys.ctrl_tab_behavior_setting = "activate_prev_next_tab"` is a setting, not a binding: Ctrl+Tab is the only key it applies to. The other values, `cycle_most_recent_session` and `cycle_most_recent_tab`, open a switcher popup.
- `wezterm-notify` reaches Warp through OSC 777 only (Warp also parses OSC 9); the binary has no handler for OSC 11, OSC 1337 SetUserVar or the iTerm2 status escapes (strings scan of 0.2026.10.21, not a live test), so there is no tint, tab color or badge. Warp's Notifications setting decides whether the toast shows.
- Warp Control (`warpctrl`, Settings > Scripting, `workspace:install_warpctrl`) is a hidden mode of the `stable` binary selected by its wrapper, gated by a per-account server feature flag ("disabled by feature flag" in the binary). It can split panes, create tabs and stage input, but no key binding can run it. Nothing in bootstrap depends on it; recheck the flag before building on it.
  Checked 2026-10-28 against the public source (`specs/warp-control-cli/`, `crates/local_control/src/catalog.rs`): 84 actions, `pane.split` takes only a direction, `input.insert`/`input.replace` never submit, and `session.inspect` has no cwd, so clone and fan-out cannot be hands-free. Undocumented on docs.warp.dev and named provisional. The one clean win once enabled is `tab.color.set`/`tab.rename` from the agent hooks, which would close the tab-color gap in `PARITY.md`.

## Theme and look

- `theme = { custom = { name, path } }` must match the YAML `name:` and the path under `themes/` exactly, or Warp silently falls back to Dark.
- Selection color, split dividers and block highlights are derived by Warp, not themeable.
- `font_name` is the family name (`JetBrainsMono Nerd Font`); iTerm2's PostScript name does not match.
- Scrollback is per command block (`terminal.maximum_grid_size`, default 50k rows), so it is left at Warp's default rather than iTerm2's 20k.

## Not managed

- `general.login_item` (Warp adds itself as a login item), the AI switch, Warp Drive and vertical tabs are personal choices left to Settings.
- Logged in, Warp copies telemetry and crash-report flags from its server copy only to switch them off, so the managed `false` values hold either way.
