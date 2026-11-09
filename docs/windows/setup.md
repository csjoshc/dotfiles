# Windows setup (parity doc)

**Summary:** One host pairing — Windows owns the GUI, WSL owns Ubuntu runtime. Do not list Windows as a fourth host type. See [bootstrap](./../setup.md) for general commands.

## WezTerm installation on Windows

Clone this repository and run:

```powershell
pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1           # install everything
pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1 -DryRun   # preview changes
pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1 -Check    # health report
pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1 -AgentHooks  # write Claude hooks from managed.json
```

It installs WezTerm nightly and Git via winget, creates a directory junction at `%USERPROFILE%\.config\wezterm` pointing to the repo's `wezterm/` directory (no developer mode required), and adds an empty `local.lua`. If a real directory exists there it is moved aside. Check agent hooks with `-Check`; install hooks with `-AgentHooks`.

## Windows modifier map

The host modifier mapping lives in `wezterm/lib/platform.lua`. The resulting key chords appear in `docs/terminal-bindings.md`. The test file `wezterm/tests/windows_test.lua` loads the config as Windows on a Mac and asserts that every Mac shortcut has a Windows counterpart.

## WezTerm backend behavior

The shared tmux frontend runs on Windows with the tmux server inside WSL. A native fallback uses `idle_windows.lua` plus the native WSL bridge status files. In fallback mode, the 30-minute idle window rule counts PowerShell and cmd panes without child processes as idle. See `PARITY.md` for per-backend behavior and `docs/windows-verification.md` for Windows acceptance gates.

---

*See also: [bootstrap overview](./../setup.md) · [terminals doc](./../terminals.md)*
