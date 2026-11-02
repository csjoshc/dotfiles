# Wave trial (Windows and Mac)

Wave is opt-in alongside WezTerm, iTerm2 and Windows Terminal.
The supported adapter targets official Wave 0.14.5: package `CommandLine.Wave` on Windows, cask `wave` on Mac.
It neither changes the default terminal nor launches a GUI during installation or verification.
Linux desktop acceptance is outside this trial.
The commands, badges, export and clone/fan-out refusal are identical on both platforms; install, config and hook wiring differ.

## Mac

```sh
brew install --cask wave
wave/install.sh --dry-run
wave/install.sh
wave/install.sh --check
wave-launch
```

`bootstrap.sh` runs the same installer when `/Applications/Wave.app` exists.
The installer owns keys in `settings.json` and `termthemes.json` under the release's configuration directory (usually `~/.config/waveterm`), preserves everything else, and refuses a conflicting owned value without `--replace-owned`.
It refuses any Wave version other than 0.14.5.
`~/.local/bin/wave-launch` starts Wave with `WAVETERM_NOPING=1`; a Wave opened any other way still sends its diagnostics ping.
Option is configured as Meta for Opt+Backspace, and `wave/local.zsh` binds Wave's Option+arrow sequences (`ESC [ 1;3 D/C`) to word motion because Wave cannot remap keys the way iTerm2 and WezTerm do.

Wave 0.14.5 does not apply connection init scripts to local shells, so there is no connection entry.
Instead `zsh/zshrc` sources `wave/local.zsh` when `WAVETERM_BLOCKID` is set, which registers the shell exactly like the WSL hook.
Local blocks honor `cmd:cwd`, so no startup `cd` workaround is needed.
Process identity uses `ps`, `lsof` and `KERN_PROCARGS2` where Windows uses `/proc`; the owner token is the same shell PID, start time and controlling PTY.
The shared `wezterm-notify` hook target routes a registered Wave shell to `wave/cli.py status`, so existing Claude, Codex and OMP hooks need no extra link; a Wave shell inside tmux keeps the tmux handling.
`wave/tests/run.sh` runs the ownership, hook and config tests on macOS against a real PTY and fake `wsh`.

Verified key by key in a live Wave 0.14.5 session on macOS (System Events keystrokes, `wsh` state snapshots, a raw byte probe and screenshots; not an automated suite).
`tools/wave-mac-reference.json` holds one record per behavior, and `docs/terminal-bindings.md` shows them next to iTerm2 and WezTerm.
Wave 0.14.5 has no key remapping, so every difference below is a gap or a shell-side bridge, not something to configure.

Works, with Wave's own chord:
- Tabs: Cmd+T, Cmd+1..3, Cmd+[ and Cmd+] (and the Shift aliases), F2 rename, Cmd+Shift+W close.
- Panes: Cmd+D and Cmd+Shift+D split; Ctrl+Shift+S then an arrow splits in that direction with checked placement; Ctrl+Shift+arrows and H/J/K/L move focus; Ctrl+Shift+1..9 jumps to a block; Cmd+M magnifies; Cmd+W closes; Cmd+N makes a terminal block; Ctrl+Shift+I broadcasts typed input to every terminal block.
- Terminal: Cmd+K clears, Cmd+F searches, Cmd+C and Cmd+V copy and paste (multi-line paste stays unsubmitted in Claude Code), Cmd+= Cmd+- Cmd+0 change font size, Cmd+Left and Cmd+Right send Ctrl-A and Ctrl-E, Ctrl+Cmd+F toggles full screen, Cmd+Shift+N opens a new window.
- Editing: Shift+Enter inserts a newline in Claude Code and OMP, Opt+Backspace deletes a word, and Opt+Left and Opt+Right move by word through `wave/local.zsh`.
- Triggers: `wave status` and the shared `wezterm-notify` hook path draw amber, red and green badges on the registered block and its tab; a block's own focus clears its badge, and a lower-priority state needs a `clear` first.

Gaps (no equivalent, checked as no-ops or absent from the release source):
- Cmd+Shift+A opens the Wave AI panel, so there is no agent-jump chord and the iTerm/WezTerm muscle memory is a hazard.
- Cmd+Backspace delivers plain DEL, so line-start delete cannot be bridged; use Ctrl+U.
- No pane next/previous cycle, pane resize, swap, pick, move to tab or window, tab reordering, command palette, shortcut help, keyboard selection or quick select.
- Clone and fan-out are refused; Cmd+Return forwards CR instead of toggling full screen.

Still manual: Cmd+4 to 9 and Ctrl+Shift+3 to 9 (only 1 to 3 and 1 to 2 were exercised), Ctrl+Left and similar chords that macOS Spaces intercepts, and image or path click behavior.

## Windows

## Install and launch

From the committed integration worktree, run the narrow installer rather than full bootstrap:

```powershell
pwsh -NoProfile -File wave/install.ps1 -Distro Ubuntu-24.04 -DryRun
pwsh -NoProfile -File wave/install.ps1 -Distro Ubuntu-24.04
pwsh -NoProfile -File wave/install.ps1 -Distro Ubuntu-24.04 -Status
```

Without `-Distro`, the adapter checks the existing distro environment overrides, then selects a single non-Docker registered distro.
Multiple candidates require an explicit selection.
WSL2, `/usr/bin/zsh`, and `/usr/bin/python3` must already exist in that distro.
The existing per-user font adapter installs JetBrainsMono Nerd Font if the Windows font is missing.
Wave's MSI is installed silently; its verified `runAfterFinish` custom action requires `UILevel >= 4`, which silent mode avoids.

Launch manually with the installed stable launcher:

```powershell
pwsh -NoProfile -File "$env:LOCALAPPDATA/dotfiles/wave/launch.ps1"
```

Select **Dotfiles WSL** in the widget sidebar.
This creates a native connection to the selected distro using its zsh login shell and existing shared startup files.
Wave installs its own `wsh` helper inside that distro on first connection.
No account or AI subscription is required for terminal operation.
Normal new-block and split shortcuts inherit the source block's connection and reported cwd.
There is no supported setting for an arbitrary WSL widget to become the application's first startup block.

The launcher sets `WAVETERM_NOPING=1` in the Windows Wave process environment.
`telemetry:enabled=false` alone does not suppress Wave's separate diagnostics ping.
Launching Wave through an unrelated desktop shortcut does not inherit the launcher's guarantee.
An already-running Wave instance must be fully closed manually before a newly launched process can inherit that variable.
Installation never closes an existing instance.

## Configuration and deployment

The adapter follows the release's configuration directory precedence: a valid legacy `WAVETERM_HOME` or `~/.waveterm` with `wave.lock`, then `WAVETERM_CONFIG_HOME`, then `XDG_CONFIG_HOME/waveterm`, then `~/.config/waveterm`.
The maintained configuration owns specific keys in `settings.json`, the selected connection, the `dotfiles-mocha` theme, and the `dotfiles-wsl` widget.
Unrelated keys and other connections survive reconciliation.
Linked files/directories, malformed JSON, duplicate keys, invalid managed object shapes, and concurrent edits are refused.
Existing owned values that differ produce a managed-key diff and stop before replacement.
After reviewing and approving that exact diff, use `-ReplaceOwned` to reconcile those values.
Existing files receive `.pre-wave.<timestamp>` backups before writes.
`-DryRun` and `-Status` never write configuration, snapshots, or launchers.

Committed runtime files are copied into `%USERPROFILE%/.local/share/dotfiles/wave/<full-source-commit>/`.
The installer verifies actual WSL readability and notification-helper execution permission before changing configuration.
This machine's AppData snapshot was invisible to WSL, so Windows-only existence checks cannot establish runtime availability.
The snapshot includes the native Wave scripts and their required shared Linux module, with source commit and SHA256 hashes in `manifest.json`.
Deployment rejects dirty Wave source and validates existing snapshots against committed bytes.
Configuration sources the snapshot directly, so the trial does not depend on a disposable worktree remaining present.
The stable launcher remains outside that worktree too.
`installation.json` records deployed source, created paths, and configuration backups.

The appearance is Catppuccin Mocha with JetBrainsMono Nerd Font and 20,000 scrollback lines.
Wave 0.14.5 source permits up to 50,000 display scrollback lines; older documentation's smaller cap is stale.
Display scrollback capacity does not prove complete export of an arbitrarily long session.
OSC52 clipboard writes are enabled for explicitly requested handoff exports, including a non-focused originating block.
The installer and automated checks never access the real clipboard.

## Restore

Close Wave manually before restoring configuration.
Inspect `%LOCALAPPDATA%/dotfiles/wave/installation.json` to identify the actual configuration directory and backups.
For each existing configuration file, restore its earliest `.pre-wave.<timestamp>` backup to return to the pre-trial content.
For each configuration file listed as newly created, remove that exact file only after preserving any changes made during the trial.
Remove the stable `launch.ps1` if newly created, or restore its recorded backup if replaced.
The versioned runtime snapshots can remain inert after removing their startup references.
Wave itself can be removed through Windows Installed Apps; no default terminal or unrelated configuration needs restoring.

## Commands and native limits

In a native Dotfiles WSL block, `wave inspect` prints the validated owner token.
Run these commands yourself; `wave shell` focuses the new block.

```sh
wave inspect
wave shell
wave status waiting
wave status clear
wave export
```

When an agent occupies the source block, open a second block in the same WSL connection and use an explicit source UUID:

```sh
wsh blocks list --json --view term
wave shell --block SOURCE_UUID
wave status waiting --block SOURCE_UUID
wave export --block SOURCE_UUID
```

The UUID comes from native block enumeration, never the focused terminal's display title.
Identity validation checks tab, connection, shell PID, start time, controlling PTY and the registered shell generation before operations.
The adapter rejects stale owners and never retries an uncertain creation receipt.
Wave 0.14.5 ignores its requested WSL cwd when spawning, so the startup hook explicitly changes to verified native `cmd:cwd` before registration.
The isolated startup regression checks the real child process cwd with spaces and Unicode.
A creation receipt still does not prove the actual Wave child passed native acceptance.

`wave clone` and `wave fan-out` refuse before allocating a lease.
Wave 0.14.5 `wsh run` copies the source identity and authentication environment into its child, and the supported CLI cannot safely start a sanitized paused block.
There is no native clone, independently leased fan-out, resumed-session replay or equivalent grid claim.
Use WezTerm for those workflows.

Waiting, error and done appear as amber, red and green block badges, in that priority order.
Processing, idle and clear remove the badge; ready aliases done.
Badges do not tint panes/tabs, raise desktop toasts or provide ordered navigation.
Wave's release source rolls badges up to tab headers and clears non-PID-linked badges when their block gains focus.
Those inherited behaviors await native acceptance; the adapter adds no separate acknowledgment policy.
Alt+Shift+A toggles Wave AI, so it cannot be the agent-jump chord.
Major application shortcuts are hardcoded; the generated six-target binding map records inherited keys and gaps.
Ctrl+Shift+I is Wave's inherited multi-input toggle for basic terminals, awaiting native agent acceptance.

Exports save only the history currently retained by the frontend, under the Git root's `.handoff/`, or the home directory's `.handoff/` outside Git.
The local Git exclude file keeps `.handoff/` untracked without editing repository ignore rules.
Saved files are private and uniquely named.
Only after a successful save does the verified source PTY receive an OSC52 request containing the raw absolute Linux path.
No shell quotes, transcript content or Windows path conversion go into the clipboard payload.
Wave supplies no clipboard acknowledgment or complete-lifetime transcript receipt.

The startup hook routes environment-aware notification clients through the snapshot's `notify.sh`.
Nested tmux deliberately delegates to the existing installed notification owner.
Existing Claude hooks use the fixed `~/.local/bin/bootstrap-notify` path; intercepting that link requires an explicit preview and retains its original target as `~/.local/state/dotfiles/wave/notify-fallback`.
Without that optional link change, use explicit `wave status` and environment-aware OMP notifications; Claude's fixed hooks stay with the existing dispatcher.
OpenCode's service adapter currently recognizes tmux and Windows Terminal ownership only, and native Codex lifecycle hooks require a proven tmux TUI.
Their automatic native Wave status integration is a gap; a manual status command is not automatic hook parity.

Local/WSL sessions have no claimed restart survival; durable SSH sessions do not establish it.
Image viewers, click behavior, full-screen agent input, Shift+Enter, multiline paste, selection, clipboard and word editing require native acceptance.

## Manual acceptance

- [ ] Launch through the stable launcher and select Dotfiles WSL in Ubuntu-24.04.
- [ ] Confirm Mocha, font, prompt and normal shared shell startup.
- [ ] From a non-home directory, split and run `wave shell`; verify each child with `pwd -P` and `/proc/$$/cwd`.
- [ ] Run the CLI agents actually used; check Shift+Enter, multiline paste, Ctrl+C, selection, copy/paste and word editing.
- [ ] Confirm clone and fan-out report the release blocker without creating leases or children.
- [ ] Trigger waiting/error/done in an explicitly targeted background block and clear it manually.
- [ ] Verify available agent hooks separately from explicit manual status commands and review documented gaps.
- [ ] Export scrollback, paste the raw Linux path and open the saved file.
- [ ] Close children and confirm unrelated sessions remain alive.
- [ ] Review the Wave rows in `PARITY.md` and generated bindings before choosing the trial for daily use.

## Offline verification

`pwsh -NoProfile -File wave/tests/run.ps1` runs portable configuration/deployment tests and parses the PowerShell entry points.
Linux ownership, PTY, startup cwd, dispatcher, badge and export checks run with `bash wave/tests/run.sh` inside WSL.
Those checks use isolated processes and a source-backed fake `wsh`, not the real clipboard or a visible Wave instance.
Windows-created worktree Git files contain Windows absolute paths that Linux Git cannot resolve; run aggregate Git-dependent verification from an archived-source Linux test directory instead of rewriting shared Git metadata.

## Release evidence

Configuration keys and connection fields:
https://github.com/wavetermdev/waveterm/blob/v0.14.5/pkg/wconfig/settingsconfig.go

Configuration path precedence:
https://github.com/wavetermdev/waveterm/blob/v0.14.5/emain/emain-platform.ts

New-block connection/cwd inheritance:
https://github.com/wavetermdev/waveterm/blob/v0.14.5/frontend/app/store/keymodel.ts

Terminal scrollback limit:
https://github.com/wavetermdev/waveterm/blob/v0.14.5/frontend/app/view/term/term.tsx

Diagnostics opt-out:
https://docs.waveterm.dev/telemetry

Official Windows package:
https://github.com/microsoft/winget-pkgs/blob/master/manifests/c/CommandLine/Wave/0.14.5/CommandLine.Wave.installer.yaml
