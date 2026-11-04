# Windows port verification

Run these checks from the repository root after changing Windows or WSL code:

- `pwsh -File windows/tests/run.ps1` runs native PowerShell, `dt`, terminal evidence and syntax checks.
- `pwsh -File wezterm/tests/run.ps1` checks native fallback, the Windows tmux default, and the real Windows/WSL boundary.
- `pwsh -File windows/tests/run.ps1 -AllFrontends` runs those checks with the native bridge and shared WSL suite.
- `bash wsl/tests/run.sh` — Linux runtime contracts, run inside WSL.
- `bash wsl/tests/run.sh --acceptance` — WSL live compiler and tmux acceptance, run inside WSL.
- `python windows/tests/wsl_bridge.py -v` — native bridge, WSL path and startup-vault checks.
- Legacy `bootstrap.ps1 -Status` (now retired; use `pwsh -File tools/dt.ps1`) - recorded read-only verification of the host, Windows Terminal and WSL environment.

## Interactive checks

- `pwsh -File windows/tests/obsidian_acceptance.ps1` checks the Obsidian renderer and registered startup vaults. Launch Obsidian normally before running it.
- Set `WEZTERM_TEST_TMUX_GUI=1` and run `python -X utf8 -B wezterm/tests/windows_tmux_test.py -v` from a Windows desktop to test moving a live WSL pane into another window. The test owns its WezTerm process and tmux socket.
- `python windows/tests/notifications_live.py -v` sends real WinRT notifications. Run it only on an interactive Windows desktop; it removes only its own test toast.

The WSL test suite needs a Git checkout because it exercises repository enrollment. Offline contracts do not establish authenticated agent workflows, native keyboard or mouse input, or real remote vault synchronization. See [the Windows guide](windows.md) for setup behavior and platform differences.
