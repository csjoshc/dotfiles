# Bootstrap operations guide

**Summary:** This guide covers bootstrap setup and the opt-in agent procedure for reconciling existing local settings.
Bootstrap does not overwrite existing VS Code settings; use the agent-assisted settings migration below when those need updating.

Mac setup: iTerm2 by default (WezTerm behind `--wezterm`), zsh, starship, a small Brewfile.
Node versions come from mise; choose a default with `mise use --global --pin node@<version>`, or run `mise install` in a project that declares its versions.
The shell also reads `.nvmrc` and `.node-version` through mise, without loading nvm; Python environments stay with uv.

Obsidian vaults are seeded by the shared engine in `lib/vaults.sh`.
On Mac, use `./bootstrap.sh --add-vault <vault-path>`; on Windows, `bootstrap.ps1 -AddVault` forwards through WSL.
Both preserve differing files unless the explicit update option is set; see `BOM.md` for capture and removal steps.

The Brewfile installs iTerm2, Obsidian, VS Code and OpenCode.
Bootstrap passes `--no-upgrade` to avoid requested upgrades; Homebrew may still upgrade dependencies needed for an installation.
Pass `--wezterm` to also install the `wezterm@nightly` cask (the stable cask is years old).
An existing WezTerm app is left alone; upgrade it deliberately with `brew upgrade --cask wezterm@nightly --greedy-latest`.
A bundle failure, including a conflict with a hand-installed app, lets the remaining setup continue but marks the run incomplete and exits nonzero.
Resolve the reported failures before rerunning; bootstrap does not assume every failure is an app conflict.
First launch may need right-click > Open.
iTerm2 config is the Dynamic Profile and AutoLaunch script from `iterm2/`. WezTerm still reads `~/.config/wezterm/wezterm.lua`, which the script always symlinks, so editing the repo file edits the live WezTerm config even when WezTerm is not the default install.

With `--wezterm`, panes run in a background mux server (`unix_domains` in `wezterm.lua`), so closing a window detaches and leaves processes such as a Claude session running. Reopen WezTerm to reattach. Cmd+W (close pane or tab) still ends that pane's process. Windows opened before this was enabled are not in the server. Stopping the server (`pkill wezterm-mux-server`) kills every pane in it. After editing `wezterm.lua`, a running server may need a restart to see the change; do that only when no work is running in it. Not enabled on Windows.


`wezterm/wezterm.lua` is a thin entry point; the config lives in `wezterm/lib/` (linked next to it by `bootstrap.sh`), one module per concern.
`look.lua` is appearance and dimming, `session.lua` is the mux server and scrollback, `agent_status.lua` is the tab colors, badge, notifications and the jump key, `panes.lua` is fan-out and immediate pane close, and `shortcuts.lua` is every key binding plus the Cmd+/ helper.
`platform.lua` says which OS this is.
WezTerm watches the module files, so editing one reloads the config.

iTerm2 is the default terminal. `iterm2/install.sh` writes a Dynamic Profile (Catppuccin Mocha, JetBrains Mono 14, 160x44, 20k scrollback), makes it the default profile, and sets the app prefs in `PREFERENCES` in `iterm2/lib/iterm_profile.py` (GPU renderer, whole-pane dimming). AutoLaunch gets a small shim that runs a copy of the daemon under `~/Library/Application Support/bootstrap/iterm2/`, so switching branches cannot break it; rerun the installer to update that copy. A replaced profile is backed up to `iTerm2/bootstrap-backups/`, never inside DynamicProfiles. `iterm2/install.sh --check` reports what is missing or stale. The profile binds the WezTerm shortcut table from one list that also feeds the Cmd+/ help: Cmd+D and Cmd+Shift+D split into the bootstrap profile in the same folder, rename, broadcast, close tab, break-out, zoom and Cmd+Ctrl arrows (move the divider) are native iTerm2 menu actions, and clone, fan-out, jump-to-agent, scrollback and help are Python RPCs on Cmd+E, Cmd+Shift+E/G/A/S and Cmd+/. Cmd+J and Cmd+Shift+J have no iTerm2 equivalent. The profile is opaque; inactive panes and background windows get a whole-pane dim (0.28). While another app is in front, the daemon raises the shared dimming amount to 0.36, making inactive panes and windows more distinct. `wezterm-notify` in an iTerm pane uses Session Status (tab dot + subtitle), OSC 11 tint, dock attention, and OSC 9 banners. The daemon needs iTerm2's Python runtime once (Scripts > Manage > Install Python Runtime). After that it starts with iTerm2, and the installer swaps in an updated daemon on a running iTerm2 by itself. WezTerm stays available via `--wezterm`.

Warp is opt-in: install it by hand, and `bootstrap.sh` runs `warp/install.sh` whenever `/Applications/Warp.app` exists.
Warp keeps its state and your choices in the same files, so the installer owns keys, not files: the `SETTINGS` keys in `~/.warp/settings.toml` (the bootstrap theme, JetBrains Mono Nerd Font 14 Medium, 160x44 windows, inactive-pane dimming, left Option as Meta, Starship prompt, OSC 52 writes, new sessions open a shell, telemetry and crash reports off) and the `BINDINGS`/`UNBIND` actions in `~/.warp/keybindings.yaml`, all in `warp/lib/warp_config.py`.
It also writes the Catppuccin Mocha theme to `~/.warp/themes/bootstrap.yaml`. Changed files are backed up to `~/.warp/bootstrap-backups/` first; `warp/install.sh --check` reports drift.
Settings and the theme apply live; key bindings load when Warp starts, so quit and reopen it after an install that changes them.
Warp gets the shared tab keys (Cmd+Left/Right, Cmd+Shift+Left/Right, Cmd+Shift+L, Cmd+Shift+W) and Cmd+B broadcast; splits, pane focus, resize, zoom and Cmd+/ are Warp's defaults already.
Clone, fan-out, pick, swap, break-out and scrollback export have no Warp key, and `keybindings.yaml` cannot send raw text or run a named workflow. Warp's closest command-macro equivalent is a YAML Workflow under `~/.warp/workflows/` or a repository's `.warp/workflows/`: it is searchable with `Ctrl+Shift+R` or `Cmd+P` and inserts a command into Warp's input for review before execution. Bootstrap does not manage these files; [Warp workflow setup](https://docs.warp.dev/terminal/entry/yaml-workflows) covers them. `warpctrl` scripting remains feature-flagged per account. Agent status reaches Warp as a desktop notification only (`wezterm-notify` sends OSC 777), not as a tint, tab color or badge. `PARITY.md` lists each gap; `warp/README.md` has the footguns.

`wezterm-notify waiting|error|done` (linked to `~/.local/bin`) flags the calling pane.
The pane gets a tinted background (orange for waiting, red for error, green for done), its tab turns the same color with a bell, warning triangle or check before the title, and a `N waiting` / `N failed` / `N done` badge shows at the right of the tab bar.
Waiting outranks error, which outranks done, in the tab color and in the jump key.
All of it clears when you focus the pane with WezTerm in front.
A pane in an unfocused window stays flagged until you come back to it.
When WezTerm is not the focused window, a new status also raises a macOS notification ("Agent is waiting" / "Agent failed" / "Agent finished", naming the tab).
Only a status that arrives while the window is unfocused notifies, only if it is under 30 seconds old, and each status notifies once.
Mute one kind by deleting its key from `NOTIFY` in `wezterm/lib/agent_status.lua`.
Two macOS settings cannot be scripted, so do them once by hand: allow notifications for WezTerm (System Settings, Notifications), and if a Focus mode is on, add WezTerm to that Focus's allowed apps or banners are held back.
WezTerm requests a provisional permission, so a notification can arrive quietly in Notification Center; promote it there to get banners.
Each notification is kept for ten minutes, then WezTerm removes it.
Run `./bootstrap.sh --agent-hooks` to wire it into Claude Code, or add the hooks by hand.
The flag adds only what is missing to `~/.claude/settings.json`, keeps your other hooks and settings, and saves the original as `settings.json.pre-bootstrap.<timestamp>` first.
It is off by default because that file holds personal settings.
The hooks it adds are:

    "hooks": {
      "Notification": [{ "matcher": "^(permission_prompt|elicitation_dialog|elicitation_url_dialog|agent_needs_input)$", "hooks": [{ "type": "command", "command": "$HOME/.local/bin/wezterm-notify waiting" }] }],
      "StopFailure":  [{ "hooks": [{ "type": "command", "command": "$HOME/.local/bin/wezterm-notify error" }] }],
      "Stop":         [{ "hooks": [{ "type": "command", "command": "$HOME/.local/bin/wezterm-notify done" }] }]
    }

Write `$HOME` out as your actual home path if you add them by hand.
Other agents can call `wezterm-notify waiting`, `error` and `done` from their own hooks the same way; `PARITY.md` lists which agent raises which flag.
Codex gets `done` through `~/.local/bin/wezterm-notify-codex` (linked from `wezterm/codex-notify.sh`) as the `notify` command in `~/.codex/config.toml`; Codex sends no approval or failure event, so its panes never turn orange or red.
`notify` holds one command, so an existing client is chained after `--then` and receives the same arguments (see the script header).
opencode v2 gets the same flags from a plugin, `wezterm/opencode/wezterm-notify.js`, which `bootstrap.sh` links into `~/.config/opencode/plugins/`.
A permission prompt or a question flags the pane as waiting, a failed run flags it as error, and a finished top-level session flags it as done.
Sub-agent sessions never flag done, and their prompts flag the pane of the session that started them.
Restart the opencode service (`opencode service restart`) after linking or editing the plugin, since the service loads it once.
The background service (`opencode serve --service`) is shared by every pane, so its own `WEZTERM_PANE` is stale.
Each TUI sends the service its env when a session starts, so the plugin runs `echo $WEZTERM_PANE` as a shell owned by that session through `opencode api` and flags the pane that comes back.
The lookup happens on every event, so a session resumed in another pane flags the new one.
The plugin also drops the service's stale `WEZTERM_PANE`, so a session that has no env of its own flags nothing instead of the wrong pane.
With `opencode --standalone` the server runs inside the pane, so the plugin uses that pane's `WEZTERM_PANE` directly.
Known limits in service mode:
- Only the opencode TUI sends its env. Sessions from `opencode run`, an IDE or another API client flag nothing.
- The service keeps the env in memory, so after a service restart a pane flags again only once its TUI has reconnected.
- A session that keeps running after its TUI exits flags the pane it had, which may be gone.
- A question or permission prompt only flags when opencode raises a `form.created` or `permission.asked` event, and an interrupted run flags nothing.
- Run `node wezterm/opencode/test.mjs` (also part of `wezterm/tests/run.sh`) for the unit tests; they use a fake opencode, so the end-to-end path needs a manual check.

OMP is the managed terminal agent. Bootstrap installs the pinned binary; config defaults are in `BOM.md` and are set only when missing, so profile settings, theme, MCP configuration, credentials, sessions, and history stay in place.
OMP runs with `tui.mouse=false`, so WezTerm handles every click in its pane.
A click on a link, path or folder copies it and shows a "Copied link" toast; Cmd+click opens a URL in the browser and a file or folder in VS Code.
Click and drag is WezTerm's native selection, and a double or triple click copies the word or line with a toast.
In an app that captures the mouse, such as Claude Code fullscreen, the app owns click and drag; Cmd is the bypass key, so Cmd+click still reaches WezTerm, and Shift does not bypass.

After linking, bootstrap checks that `opencode` is installed and reminds you to run `opencode service restart` from a fresh shell, since the service loads plugins once.
MCP consumers in opencode load only named variables through `~/dotfiles/skills/shared/credential_exec.py` from their declared work or personal source; do not source either credential file into the global shell.
The OpenCode desktop app is in the Brewfile; `bootstrap.sh` installs the CLI from the upstream V2 installer into `~/.opencode/bin` when missing.
This uses a prebuilt per-user binary, so the CLI does not depend on Homebrew's Xcode or Command Line Tools selection.
Skill sync manages only the top-level V2 permission rules that allow `external_directory` and `read` access to `~/dotfiles/skills/*`.
It preserves unrelated rules and removes recognized allow rules for the retired `~/.skills` path.
Run `python3 ~/dotfiles/skills/sync/sync.py --audit` to check permissions and links without writing; run it without `--audit` to repair them.
Keep other OpenCode permission choices in `~/.config/opencode/opencode.json`; the sync does not replace them.

Alerts raised by programs inside the terminal are suppressed (`notification_handling = "NeverShow"`); the agent notifications above are separate and unaffected.

`wezterm/docs/api-gotchas.md` records the WezTerm Lua traps found along the way; read it before changing `lib/`.

`tests/run.sh` runs every suite: the terminal-agnostic bootstrap tests in `tests/`, the iTerm2 tests, the Warp merge and installer tests, then `wezterm/tests/run.sh` (skipped when WezTerm is not installed).
The runtime group includes `tests/example_tool_test.py`, which copies the canonical `~/dotfiles/skills/shared/credential_exec.py` into a synthetic HOME; set `CREDENTIAL_EXEC_HELPER` to an actual helper path when testing a skills worktree.
A missing helper fails the test rather than skipping it.
`wezterm/tests/mutants.sh` checks that the WezTerm tests can fail by breaking one behavior at a time in a temp copy.
The WezTerm suite runs the tab and badge logic against mocked windows and panes, then drives `notify.sh` against real panes in a throwaway mux server (your running WezTerm is untouched).
Run it after changing `wezterm.lua` or `notify.sh`.

The config adds iTerm2-style keys on macOS: Cmd+Left/Right (previous/next tab), Opt+Left/Right
(word), Cmd/Opt+Backspace (delete line/word), Cmd+D and Cmd+Shift+D (splits), Cmd+[ ] and
Cmd+Opt+arrows (pane focus), Cmd+Shift+Enter (zoom pane), Cmd+W closes the pane, Cmd+K clears.
Press Cmd+/ for a filterable list of every shortcut, generated from the same table the bindings come from.
Cmd+N opens a new window; Cmd+Shift+N moves the active pane into a new window with its running session.
Cmd+Shift+A jumps to the agent that most needs you: the longest-waiting pane, else the longest-finished one, switching tabs if needed.
Also on macOS: Cmd+Shift+G fans the current pane out into an even grid sized to the room it has (cwd is inherited), Cmd+J and Cmd+Shift+J jump to or swap with a pane by letter, Cmd+Ctrl+arrows resize panes, Cmd+Shift+B breaks a pane out into its own tab, and Cmd+Shift+L renames a tab.

## Wave on Mac (opt-in trial)

`brew install --cask wave`, then `wave/install.sh --dry-run` and `wave/install.sh`; `bootstrap.sh` does the same when the app exists.
Check drift with `wave/install.sh --check`; start Wave through `wave-launch` so the diagnostics opt-out applies.
The shell hook lives in `zsh/zshrc`, so a new Wave block registers itself; `wave/README.md` owns commands, unverified local-block assumptions and acceptance steps.
Clone and fan-out are refused for the same inherited-identity reason as on Windows; use iTerm2 or WezTerm for them.

## Wave on Windows (opt-in trial)

Use only `pwsh -NoProfile -File wave/install.ps1 -Distro Ubuntu-24.04` from a clean, committed branch to install the trial.
Preview with `-DryRun`, inspect drift with `-Status`, and review any managed-key diff before using `-ReplaceOwned`.
Do not run full bootstrap from a feature worktree.
The installer snapshots committed runtime bytes under `%USERPROFILE%/.local/share/dotfiles/wave/<commit>/`, checks real WSL access, and preserves unrelated configuration keys.
Launch manually through `%LOCALAPPDATA%/dotfiles/wave/launch.ps1` so the Windows process inherits the diagnostics opt-out, then select the Dotfiles WSL widget.
The default terminal stays unchanged.
`wave/README.md` owns exact commands, hook-routing limits, restoration and manual acceptance.
Native clone/fan-out are blocked by inherited child identity in Wave 0.14.5; do not interpret passing offline tests as native parity.

## WezTerm on Windows

WezTerm is the Windows terminal; the same `wezterm/` config runs there with every shortcut translated, not a subset.
`wezterm/lib/shortcuts.lua` holds one binding table written in Mac chords and `wezterm/lib/platform.lua` maps each chord:

| Mac chord | Windows / Linux chord |
|---|---|
| Cmd | Ctrl+Shift |
| Cmd+Shift | Ctrl+Shift+Alt |
| Cmd+Opt | Ctrl+Alt |
| Cmd+Ctrl (resize) | Alt+Shift |
| Opt, Shift | Alt, Shift |

So Cmd+D is Ctrl+Shift+D, Cmd+Shift+G (fan out) is Ctrl+Shift+Alt+G, Cmd+Opt+arrows is Ctrl+Alt+arrows, and Ctrl+Shift+/ lists them all.
The four zsh editing keys (Cmd+Backspace, Opt+arrows, Opt+Backspace) stay Mac-only; PSReadLine already has Ctrl+arrows and Ctrl+Backspace.
Ctrl+click opens a link or file and bypasses a TUI's mouse capture, where the Mac uses Cmd.
`C:\path\file.ts:42` output is clickable; VS Code is found at its per-user or Program Files install.
`wezterm/tests/windows_test.lua` loads the config as Windows on a Mac and fails when a Mac shortcut has no Windows counterpart.

The shell is PowerShell 7 (`pwsh`) if installed, otherwise Windows PowerShell.
There is no mux server on Windows: closing the window ends its panes, as in Windows Terminal, and the idle-tab pruner never runs.
Instead `idle_windows.lua` closes a window once every pane in it has been a bare shell (no running command, no agent flag) for 30 minutes without a break, unless the window is focused or the last one; `IDLE_SECONDS` in that file sets the wait.
A WSL pane counts as bare while its zsh sits at the prompt: `wsl.zsh` writes `busy` into the pane's record around each command, and a program started by clone or fan-out is busy from the start.
A PowerShell or cmd pane counts as bare with no child process, so a long in-process command such as `Start-Sleep` looks idle to it, which is why the wait is long.

Install: clone this repo, then `pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1` (add `-DryRun` to preview, `-Check` for a health report).
It installs WezTerm nightly and Git through winget, makes `%USERPROFILE%\.config\wezterm` a directory junction to `wezterm/` (no developer mode needed; a real directory there is moved aside), and creates an empty `local.lua`.
`bootstrap.sh` itself does not run on Windows; the rest of this repo (zsh, iTerm2, packs) is Mac-only.

Agent status on Windows goes through files instead of escape sequences: a hook has no tty to write to and ConPTY strips OSC 1337.
`wezterm/notify.ps1 waiting|error|done` writes `%LOCALAPPDATA%\wezterm-agent-status\<pane id>` and `agent_status.lua` reads those files each tick, so tab colors, the badge, notifications and the jump key work the same.
`install.ps1 -AgentHooks` points the Claude Code hooks at `pwsh -NoProfile -ExecutionPolicy Bypass -File <checkout>\wezterm\notify.ps1 waiting` (and `error`, `done`), and `-Check` reports whether they are in place; `--agent-hooks` does not run on Windows.
The pane tint (OSC 11) has no Windows equivalent.
Clone and fan-out relaunch the program with `pwsh -NoExit -Command`; the worktree lease needs `treehouse` on PATH or in the winget, scoop or cargo bin folders, else they open a plain shell and say why.

`install.ps1` and `notify.ps1` were written on a Mac and have not run on Windows yet (2026-10-26).
The Lua side is covered by `windows_test.lua`; the two scripts need one Windows run before they are trusted.

```sh
./bootstrap.sh --dry-run   # show what would change
./bootstrap.sh
```

The shared skills source lives under `skills/` in this repository.
Clone and update `~/dotfiles` through its normal Git workflow; bootstrap does not clone or pull a separate skills checkout.

Existing files are moved to `*.pre-bootstrap.<timestamp>`, never deleted. The Brewfile only adds.

## Unified checkout cutover

After the unified repository is merged and pulled into `~/dotfiles`, run `~/dotfiles/bootstrap.sh --fix-links` to repoint managed links from `~/bootstrap`, migrate an existing `~/.local/bin/gh` guard link, and refresh the managed block in `~/.gitconfig`.
The Git config update backs up the file first and preserves settings outside its marked block.
Then run `python3 ~/dotfiles/skills/sync/sync.py` to repoint harness skill links and `python3 ~/dotfiles/skills/sync/sync.py --audit` to verify them.
Run `python3 ~/dotfiles/skills/hooks/register-gate.py --dry-run`, review the planned hook links, apply with `python3 ~/dotfiles/skills/hooks/register-gate.py`, then verify with `--check`.
On macOS, run `iterm2/install.sh --check` and `warp/install.sh --check` when Warp is installed; `bootstrap.sh --status` checks the WezTerm source links.
If iTerm2 reports a stale installed daemon snapshot, inspect the settings diff and backups, then rerun `iterm2/install.sh` and check again.
In WSL, run `bash ~/dotfiles/bootstrap-wsl.sh --status`, then verify a fresh login shell with `zsh -lic 'command -v zsh; git config --get-all include.path'`.
On Windows, run `pwsh -File ./bootstrap.ps1 -DryRun` from the new primary checkout, inspect the WSL path it forwards, then run setup and `-Status`.
The Windows Git guard link is migrated only when it targets `%USERPROFILE%\bootstrap` exactly; verify the WezTerm junction with `pwsh -File ./wezterm/install.ps1 -Check`.
Codex project trust entries are local configuration and must be moved from old checkout paths to `~/dotfiles` while preserving their trust level.
For each active project checkout with a `.skills` root, run `python3 ~/dotfiles/skills/sync/sync.py --project <project-path>` or the matching Windows Python command, then verify `.skills` is a real directory containing per-skill links.
Before deleting `~/.skills`, inspect all other home-directory symlinks into it; the sync tool only repairs platform roots listed in `skills/shared/SYMLINK_MAP.md`.
Repoint skill roots with per-skill links while preserving native entries, or remove obsolete links after confirming their consumer.
Inspect backup and temporary roots too; preserve their files, but remove or re-home confirmed stale symlinks into the retired checkout.
Keep the old checkouts until every platform's repair and audit completes cleanly and any old worktrees are archived or closed.
The `~/bootstrap` and `~/.skills` recognition in the repair code is transitional; remove it only after every machine using this config has passed the same checks.

## What is tracked vs. local

| Tracked here (generic) | Local only (never in this repo) |
|---|---|
| `AGENTS.md`: bootstrap-specific rules; `agents/AGENTS.md`: the global instruction file behind `~/AGENTS.md` | `~/.agent-local/memory.md`: facts about this machine (accounts, hosts) |
| `zsh/zshrc` -> `~/.zshrc` | `~/.zshrc.d/*.zsh`: work tools, proxies, accounts, personal PATH additions |
| `zsh/starship.toml` | secrets and tokens |
| `git/gitconfig`, included from `~/.gitconfig` (LFS, push); `~/.gitconfig` itself is a local file with a block bootstrap writes (gh path, SSH signing if the key exists); `git/ignore` linked as `~/.config/git/ignore` (local planning dirs) | `~/.gitconfig.local`: name, email, per-account `includeIf`; template in `git/gitconfig.local.example` |
| `wezterm/wezterm.lua` | `~/.config/wezterm/local.lua`: per-machine WezTerm overrides |
| The keys in `warp/lib/warp_config.py` | everything else in `~/.warp/settings.toml` and `~/.warp/keybindings.yaml` |
| `secrets/work.env.example`, `secrets/personal.env.example` (names only; the tracked base declares none) | `~/.config/secrets/work.env`, `~/.config/secrets/personal.env`: the corresponding values; pack overlays declare the names |

`~/.zshrc` sources `~/.zshrc.d/*.zsh` in name order, before the autosuggestion and
syntax-highlighting plugins (highlighting must load last). `local.lua` should
`return function(config) ... end`.

## Line endings

`.gitattributes` keeps text LF in the index and checkout, except `.bat` and `.cmd`, which check out as CRLF.
Binary files are detected automatically and are not converted.
`.editorconfig` declares the same editor policy; bootstrap installs `editorconfig.editorconfig` for VS Code.
It sets no indentation, encoding, whitespace trimming, or final-newline rules.
This policy applies to this repo, not every repo on the machine; do not set a global `files.eol` or change global Git conversion settings.
When patching other repositories or local application config, preserve their existing endings and encoding unless the requested migration explicitly changes them.
Never run a repository-wide renormalization as part of an unrelated setup task.
Verify with `python3 -B -I tests/line_endings_test.py`; it exercises Git with both Windows-style and non-converting `core.autocrlf` settings.

## Agent-assisted settings migration

**Entry point:** ask the agent, “Reconcile bootstrap's editor settings and Node runtime on this machine; show conflicting values before changing them.”
This procedure is opt-in, not another bootstrap flag, and is not run automatically by `bootstrap.sh`.
The shell installer remains macOS-only; the manual editor procedure covers macOS, Windows, Linux, and remote editor profiles.

### Before changing any local file

1. Identify the requested application, OS, active profile, and whether the target is local, WSL, SSH, or a container.
   Resolve symlinks and identify their owner; do not write through a managed link into another repository.
2. Read the current file and the relevant tracked defaults.
   Show a key-level proposed change list, not the whole file, and ask about conflicting user choices.
   Do not expose tokens, account details, or other unrelated values.
3. If there is no approved difference, stop without writing or creating a backup.
   Otherwise, make a timestamped sibling backup preserving permissions, and record the original encoding, BOM, line endings, and final-newline state.
4. Re-read before writing and stop if another process changed the file.
   Apply minimal edits with a parser appropriate to the format, such as JSONC rather than plain JSON for VS Code.
   Preserve comments, unrelated keys, and the recorded byte-format properties; never rewrite the whole file through a generic serializer.
5. Validate syntax, compare unrelated parsed values against the backup, and confirm the diff contains only approved changes.
   Recompute the proposed migration to prove a second run would do nothing.
   Report the backup path and any reload required; do not restart applications or restore over concurrent edits without approval.

### VS Code: patch the selected profile

Use **Preferences: Open User Settings (JSON)** to establish the actual file.
These are default-profile locations, not permission to patch every matching file:

| Host | Default settings file |
|---|---|
| macOS | `~/Library/Application Support/Code/User/settings.json` |
| Windows | `%APPDATA%\Code\User\settings.json` |
| Linux | `$XDG_CONFIG_HOME/Code/User/settings.json`, or `~/.config/Code/User/settings.json` when unset |

Named profiles, portable installations, Insiders, and remote settings can use different locations.
Do not copy the macOS path or `terminal.integrated.defaultProfile.osx` into a Windows profile.

Read desired values from `vscode/settings.json`; do not maintain a second defaults table here.
For the toolchain migration, reconcile only these keys:

- `python.defaultInterpreterPath`, `editor.formatOnSave`, `editor.defaultFormatter`, `prettier.requireConfig`, and `telemetry.telemetryLevel`.
- `editor.codeActionsOnSave`: migrate the legacy `source.formatDocument`/`source.fixAll` setup only when approved, while retaining unrelated actions.
  If converting an array to an object, retain each unrelated action as `"explicit"` rather than dropping it.
- Only the `*.md` entry of `workbench.diffEditorAssociations`, preserving other associations.
- Only the `editor.defaultFormatter` field in `[typescript]` and `[typescriptreact]` when it still equals the old `vscode.typescript-language-features` override.
  Remove that approved override so the shared formatter applies; preserve other language-specific settings and ask before changing a different formatter.

Install missing IDs from `vscode/extensions.txt` using `code --install-extension <id>`, adding `--profile <name>` for a named profile.
Check with `code --list-extensions --profile <name>`; omit the profile argument for the default profile.
Do not uninstall unlisted extensions or alter workspace settings, Settings Sync, themes, keybindings, or credentials.
Verify a Markdown diff opens as source and a configured TS/TSX project uses its intended formatter.
For an existing Python workspace, check **Python: Select Interpreter** separately: changing the default does not replace an already-selected interpreter.

### Node: migrate before retiring the old runtime

Before opening a shell with the new startup config, record `node --version`, `npm --version`, and `npm ls --global --depth=0` from the old environment.
Locate active binaries with `command -v node npm` on POSIX shells or `Get-Command node,npm` in PowerShell.
Inspect project version declarations and existing mise tool selections without printing unrelated environment or registry credentials.
Preserve an existing mise selection; ask if it conflicts with the requested migration.

1. Run `mise --version` to confirm installation.
   With the chosen version approved, run `mise use --global --pin node@<version>`; do not substitute the latest release or copy another machine's default blindly.
2. Reinstall required global CLIs at their recorded versions under the selected runtime, using `mise exec node@<version> -- npm install --global <package>@<version>`.
   Test each CLI before removing its old PATH entry; do not copy `node_modules`, authentication files, or private registry configuration.
3. Use the tracked zsh integration on macOS; for a PowerShell profile, evaluate `mise activate pwsh` with the shell syntax shown by `mise activate --help`.
   Patch the actual `$PROFILE` only after approval, preserving its other contents.
   WSL uses its own Linux runtime and shell configuration, not the Windows Node installation.
4. Verify `node --version` and the CLI versions in a fresh shell, then enter and leave a project with a declared Node version and verify selection changes correctly.
   Install missing declared versions with `mise install`; approve trust only after inspecting the project config.
5. Retire the old activation and PATH entries only after verification, and repeat the checks without them.
   Keep old installations until deletion is explicitly approved; they must not remain an active fallback.

For another application's migration, add a concrete subsection naming its config source, permitted fields, conflict rules, and verification steps before applying it.
Do not treat this procedure as permission to merge arbitrary settings.

### Git guards and harness hooks

Read `BOM.md#git-guards` for the shared runtime files and desired links.
Reconcile only the agent-owned parts listed there (the `gh` guard link, `init.templateDir`, the selected repositories' effective hooks for every stub in `git/template/hooks/`) and registrations of `~/dotfiles/skills/hooks/merge-gate.py`.
The `/sync hooks` procedure in `~/dotfiles/skills/shared/HOOK_PRINCIPLES.md` owns harness discovery, registration formats and coverage reporting.
Do not replace `core.hooksPath`, an existing template, another pre-push hook, or unrelated agent settings.
Show the integration needed and ask before changing an existing conflicting value or hook.
Install from the approved checkout after merge, not the feature worktree.

Use local disposable repositories and a stub GitHub CLI to verify blocking without contacting a real remote.
Then confirm registration and a harmless blocked command in a fresh harness session.
Report configuration presence separately from demonstrated enforcement; when verification is deferred, leave that status explicit.
No GitHub ruleset changes or service restarts are part of this migration.

## Global agent memory

`~/AGENTS.md` is the single global instruction file for every coding agent; it is a link to `agents/AGENTS.md` here, so every machine runs the same rules and an edit is a commit.
The repo root `AGENTS.md` adds bootstrap-specific rules.
`~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md` and `~/.gemini/GEMINI.md` point at `~/AGENTS.md`.
`~/.claude/CLAUDE.md` is a one-line `@` import, created only if missing.
Edit `~/AGENTS.md` for global rules and the repo root `AGENTS.md` for bootstrap-specific rules.
It reads skills from the versioned `skills/` subtree and runs `skills/sync/sync.py` to reconcile native skill links.
Updating skills uses the same Git branch and PR as the rest of the dotfiles repo.

## Secrets

**Summary:** Reconcile one consumer end to end, then repeat for every installed harness.
Use the existing pack layout, native configuration and the smallest necessary runtime adapter; a universal profile compiler is not required.

The ownership model is prose, not a new configuration schema:
- **Pack:** owns private definitions, account choices and setup instructions; the public base never names or fetches it.
- **Definition:** reusable skill, instruction or tool description, separate from authenticated state.
- **Consumer:** the actual harness or tool process, including its native/gateway variant and explicit personal/work context.
- **Binding:** one consumer's permitted tool, account, secret reference and permissions; never infer account ownership from a directory or harness name.

Desired ownership layout, using the existing pack convention:

```text
~/dotfiles/                generic setup and this procedure
~/dotfiles/skills/                  shared definitions; not a work-content import for personal consumers
~/AGENTS.md                 shared instructions
~/.agent-local/memory.md   shared machine facts, not employer facts
<private-pack>/
  BOM.md                    private accounts, consumer bindings and verification steps
  shell/*.zsh               optional runtime launchers; no secret values
  skills/                   private definitions for permitted consumers
  mcp/                      private tool definitions; secret references only
  <private instruction>     employer memory; work consumers only
~/.zshrc.d/                 existing pack-owned shell links
<native consumer config>    targeted references, preserving local settings and authentication
<approved secret store>     credentials outside repositories and instruction files
```

This is the target state, not a claim that installed links or memory imports already satisfy it.
Pack installation leaves private skill definitions in the pack for native reconciliation.
It refuses existing shared imports into that pack; skill sync also refuses external skill definitions in the shared store before changing consumers.
Verify the approved native skill readers, then obtain approval to retire old shared imports and disallowed consumer links before retrying setup or sync.
Keep employer-specific names, endpoints and instructions in the private pack.
Work may reuse non-secret personal definitions, not personal authenticated state by default; Codex is personal-only.
Inspect transitive skill and memory imports, preserve Codex `.system`, and do not clone native OAuth/browser/model-account stores between contexts.

Credential access must work on macOS and Linux under WSL; do not depend on macOS Keychain.
Prefer an existing cross-platform credential manager or native lookup that satisfies that requirement; verify actual storage and access behavior.
Where unavailable, use an explicitly owned private file as a plaintext fallback, not as encryption.
On WSL, use the Linux-side consumer and credential path; do not assume Windows-mounted files enforce Linux ownership or mode checks.
Never export a store globally, print values, copy them into config, or fall back across accounts or to inherited credentials.
Retrieve only the needed credentials for the consumer; a small shared runtime helper earns its place when native support cannot enforce that boundary.
Same-user shell/file access is not isolated by links, environment filtering or this procedure.

### Reconciliation prompt

> Reconcile one named consumer using this contract, its installed documentation and the private pack's BOM.
> Identify its actual launcher, configuration/import roots, account, credential backend and permitted operation without displaying secret values.
> Use an existing deterministic command for a stable operation; otherwise make a targeted agentic edit using the file's native format.
> Show the exact diff and rollback path first; preserve permissions, authentication, comments and unrelated settings.
> Verify one read-only operation through the real consumer, expected account/tool restrictions, and absence of unrelated credential injection.
> Exercise missing credentials in a separate synthetic candidate: fail closed without launching or falling back; never empty the live store.
> Reconcile again to prove no further edits are needed, and check that the existing installer/import path will not undo the fix.
> Record command, outcome and any unproved boundary in the private BOM or local handoff; stop before the next consumer if the slice fails.
> Obtain explicit approval for live edits, model-backed probes, restarts, credential retirement and deletion; only then repeat for the next installed harness.

Do not add a registry, profile language, probe framework or full harness matrix before a concrete repeated runtime need justifies it.
Keep permanent tests for runtime boundaries and actual regressions, not for one-time setup prose.

### Existing file-backed readers

Until individually migrated, existing consumers use `~/dotfiles/skills/shared/credential_exec.py` and the pack's `shell/example.zsh` pattern.
Their stores are `~/.config/secrets/{personal,work}.env` (files 600, directory 700); `./bootstrap.sh --secrets` maintains names and modes without overwriting values.
Existing MCP definitions use `~/.secrets/mcp.json` plus private `mcp.d` drop-ins; reader details remain in `~/dotfiles/skills/sync/mcp.md`.
CLI login state and an MCP's account are independent; verify the consumer's actual identity.
Keep deployed reader paths intact until their replacements pass; keep full bootstrap, pack setup and live sync paused during that migration.
Rotate at the owning store, relaunch only affected consumers with approval, verify them, then obtain approval to revoke the old credential.

## Layers and packs

One `~/dotfiles` repo holds bootstrap and shared skills; registered private packs plug into its setup.
`./bootstrap.sh` runs four phases in order: base (brew, shell, git, terminal), shared skills (use the checked-out `skills/` tree), packs (every registered pack, in `NN` order), then sync (skill links and a missing local MCP definition file).
Native MCP bindings are agent-reconciled using the credential contract above; bootstrap never invokes the legacy MCP generator.
A pack is a private folder laid out by convention (`Brewfile`, `skills/`, `shell/*.zsh`, `secrets/*.example`, `mcp/*.json`, `git/gitconfig.local.example`, `wezterm/local.lua`, `obsidian/`, optional `pack.sh`); `work_template/` is the skeleton and its README is the contract.
Register one with `./bootstrap.sh --add-pack ~/acme-pack [--order 35]`; the default order is 50, and the same number prefixes the pack's files in `~/.zshrc.d`, `templates.d` and `mcp.d`.
Within each credential source, reading order is base, then packs by `NN`, and a repeated secret name keeps its first line, so that source's base wins.
Overlay filenames ending in `personal.env.example` target personal; all other `*.example` files, including legacy private-pack overlays and `work.env.example`, remain work-owned.
`~/.zshrc.d` bands: 00-49 are your own machine files, 50-89 are packs, 90+ load last.
`./bootstrap.sh --status` shows the layers and link health, and `--remove-pack <name>` removes a pack's links.
Bootstrap never overwrites a real file a pack wants; it reports `SKIP`.

The `~/dotfiles` repo carries a gitleaks pre-commit config.
Run `./bootstrap.sh --git-hooks` once per machine to enable its hooks; it only runs `pre-commit install`.

## Deliberately left out

- Kun's `cc`/`co` aliases that skip permission prompts.
- nix and Homebrew `zap` cleanup.
- A Windows installer. `wezterm.lua` branches on OS, but `bootstrap.sh` is macOS only.

Planned additions, with the reasoning for each, are in [todo.md](todo.md).
