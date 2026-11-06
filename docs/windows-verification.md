# Windows port verification

Run these checks from the repository root after changing Windows or WSL code:

- `pwsh -File windows/tests/run.ps1` runs native PowerShell, `dt`, terminal evidence and syntax checks.
- `pwsh -File wezterm/tests/run.ps1` checks native fallback, the Windows tmux default, and the real Windows/WSL boundary.
- `pwsh -File windows/tests/run.ps1 -AllFrontends` runs those checks with the native bridge and shared WSL suite.
- `bash wsl/tests/run.sh` — Linux runtime contracts, run inside WSL.
- `bash wsl/tests/run.sh --acceptance` — WSL live compiler and tmux acceptance, run inside WSL.
- `python windows/tests/wsl_bridge.py -v` — native bridge, WSL path and startup-vault checks.
- `pwsh -File tools/dt.ps1` - read-only status for the configured host, Windows Terminal and WSL environment.

## Interactive checks

- `pwsh -File windows/tests/obsidian_acceptance.ps1` checks the Obsidian renderer and registered startup vaults. Launch Obsidian normally before running it.
- Set `WEZTERM_TEST_TMUX_GUI=1` and run `python -X utf8 -B wezterm/tests/windows_tmux_test.py -v` from a Windows desktop to test moving a live WSL pane into another window. The test owns its WezTerm process and tmux socket.
- `python windows/tests/notifications_live.py -v` sends real WinRT notifications. Run it only on an interactive Windows desktop; it removes only its own test toast.

The WSL test suite needs a Git checkout because it exercises repository enrollment. Offline contracts do not establish authenticated agent workflows, native keyboard or mouse input, or real remote vault synchronization. See [the Windows guide](windows.md) for setup behavior and platform differences.

## Local results

2026-11-05, WSL2 Ubuntu-24.04 (DESKTOP-8VVG9PU): tmux 3.6a, Git 2.56.0, Node 24.22.0, PowerShell 7.6.9 and WezTerm nightly 20261010.
`a55cc6d` (#126) is the last tree a green CI run covered; `c4d4ec3` was `origin/main`.

| Check | `a55cc6d` | `c4d4ec3` |
|---|---|---|
| `bash wsl/tests/run.sh --strict`, Linux home | pass, 3 skipped, 317 tests | 2 failures, 3 skipped |
| `bash wsl/tests/run.sh --strict`, `/mnt/c` checkout | pass, 2 skipped, 317 tests | 2 failures, 2 skipped |
| `bash lib/check.sh wsl-base` | DRIFT on every link (worktree-relative) | identical after normalizing the path, minus the link #135 removed |
| `tests/bootstrap/link_helpers_test.py` | file absent | 4 passed |
| git isolation, `tests/git`, commit-msg guard | - | 67 passed |
| `bash tests/run.sh --strict --skills` | that file: 37 passed | 35 failed, 634 passed |
| `tests/git` and `main_guard_test.py`, `-m "not e2e"` | - | 62 passed |
| `pwsh -File wezterm/tests/run.ps1` | - | pass, 0 failing suites |
| `pwsh -File windows/tests/run.ps1` | - | pass, 1 skip (Linux-only case) |

The `origin/main` failures in each suite are test-side regressions, filed as #173 (`wsl`) and #174 (`skills`).
Those runs skip two cases everywhere (macOS `KERN_PROCARGS2`, and the known `test_tmux_exit` flake in #57); the Linux-home run also skips the Windows-mounted-checkout case.

Run these with `BOOTSTRAP_TMUX_FRONTEND` and `TMUX` cleared.
In a WezTerm tmux pane the inherited frontend marker suppresses `wsl/tmux.conf`'s root Alt bindings inside the suite's private servers, and 17 tests fail on that alone.

Not covered here: the jittery Windows Terminal click (a person has to click) and `side-pane.sh` from a WezTerm WSL pane (no `wezterm` CLI on this machine's `PATH`).
Git for Windows has no `init.templateDir`, so its template check does not apply.
The WSL template blocks `git update-ref -d refs/heads/main`, and a linked-worktree commit warns about a dirty or off-`main` primary checkout.
