---
tags: [windows, terminal, wezterm]
---
# Windows terminal and workflow

Native WezTerm runs login zsh in Ubuntu WSL2 and is the only managed Windows frontend.
Install steps are in [setup](./setup.md).

## Windows Terminal
Windows bootstrap neither installs Windows Terminal nor touches its user settings, profiles and shortcuts; WezTerm is the only managed frontend.
An existing Windows Terminal installation, and anything an earlier bootstrap run wrote there (profile, fragment, bindings), stays until you remove it.
So does the Start Menu shortcut an earlier run created for its toasts, `%APPDATA%\Microsoft\Windows\Start Menu\Programs\Bootstrap Terminal Notifications.lnk`; nothing uses it now.
VS Code still gets missing-only Windows defaults and Remote WSL, with login zsh as its Linux terminal profile.
Existing settings and keybindings are preserved.

## Checkout layout

Keep Linux development checkouts under Linux home, such as `~/Projects`, rather than building through `/mnt/c`.
The unified dotfiles checkout is the exception: keep one Windows-readable checkout at `%USERPROFILE%\dotfiles`, because `bootstrap.ps1` passes its own checkout path into WSL.
When the source is under `/mnt/`, WSL setup creates `~/dotfiles` as a relative alias to that same checkout so existing skills and agent instructions resolve consistently; do not clone a second copy in Linux home.
The WSL home links may cross onto the Windows filesystem, and Git is shared between native Windows and WSL, so do not run concurrent Git operations against this checkout.

## Input

Native WezTerm uses [its existing frontend modules](../../wezterm/lib/shortcuts.lua) and opens the explicit WSL domain even from a PowerShell maintenance pane.
It retains Ctrl+C/V for shell and CLI behavior.
Frontend rendering, process lifetime, and supported actions require native acceptance; installed settings alone do not prove input dispatch.

## Backend

WezTerm launches `wezterm/herdr/attach.sh` inside the configured WSL domain.
Herdr must be installed inside Linux first; see `BOM.md` for the manual prerequisite and drift check.
Closing the GUI detaches its client; the server keeps its work.
Select a backup backend with an environment variable, or put the selected word in `%USERPROFILE%\.config\wezterm\frontend`:

```sh
WEZTERM_FRONTEND=tmux   # or native
```

The old `native` marker still works when no selector file is present.
Restart WezTerm after switching; do not stop a server that holds work.
The Windows installer links the primary checkout, so the backend becomes available when the source reaches local `main`.
The tmux backend needs a WSL-side server; native mode has no Herdr worktree fan-out or sidebar attention.

## Fonts

WezTerm's JetBrainsMono Nerd Font installs per-user (HKCU Fonts registry and files under `%LOCALAPPDATA%\Microsoft\Windows\Fonts`), without machine-wide elevation.

## Helpers

`bootstrap-clone` leases another worktree through treehouse and starts exact argv in a new tmux pane.
Outside a Git repository, clone and fan-out launch fresh programs in the same directory without initializing Git or acquiring a lease.
A Git inspection error or a missing/invalid lease still fails without launching the agent in the source checkout.
Return leases with treehouse when finished.
`bootstrap-notify waiting|done|clear` uses the calling native/tmux target, but does nothing inside Herdr.
Herdr owns attention and notifications; OpenCode resolves that ownership from each TUI session, not the shared service's startup environment.

Agent hook installation is in [hooks](../hooks.md#harness-hooks).
