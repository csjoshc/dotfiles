# Windows port verification

Run these checks from the repository root after changing Windows or WSL code:

- `pwsh -File windows/tests/run.ps1` — native PowerShell contracts and syntax checks.
- `pwsh -File wezterm/tests/run.ps1` — Windows-to-WSL argument and directory integration checks.
- `bash wsl/tests/run.sh` — Linux runtime contracts, run inside WSL.
- `bash wsl/tests/run.sh --acceptance` — WSL live compiler and tmux acceptance, run inside WSL.
- `python windows/tests/wsl_bridge.py -v` — native bridge, WSL path and startup-vault checks.
- `pwsh -File bootstrap.ps1 -Status` — read-only status for the configured host, Windows Terminal and WSL environment.

## Interactive checks

- `pwsh -File windows/tests/obsidian_acceptance.ps1` checks the Obsidian renderer and registered startup vaults. Launch Obsidian normally before running it.
- `python windows/tests/notifications_live.py -v` sends real WinRT notifications. Run it only on an interactive Windows desktop; it removes only its own test toast.

The WSL test suite needs a Git checkout because it exercises repository enrollment. Offline contracts do not establish authenticated agent workflows, native keyboard or mouse input, or real remote vault synchronization. See [the Windows guide](windows.md) for setup behavior and platform differences.
