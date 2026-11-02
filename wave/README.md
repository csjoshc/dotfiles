# Wave Windows trial

Wave is opt-in alongside WezTerm and Windows Terminal.
The supported adapter targets official Wave 0.14.5, package `CommandLine.Wave`.
It neither changes the default terminal nor launches a GUI during installation or verification.
Mac and Linux desktop acceptance is outside this trial.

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

Committed runtime files are copied into `%LOCALAPPDATA%/dotfiles/wave/<full-source-commit>/`.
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
