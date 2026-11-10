---
tags: [windows, tests]
---
# Windows verification

Run these from the repository root after changing Windows or WSL code.

## Checks

| Check | Command | What a pass establishes |
|---|---|---|
| Native contracts | `pwsh -File windows/tests/run.ps1` | Real PowerShell, provider fixtures, native app filesystem/config behavior |
| WezTerm and WSL end to end | `pwsh -File windows/tests/run.ps1 -AllFrontends` | Native contracts, native WezTerm transport/runtime, real Windows/WSL bridge acceptance, and shared WSL contracts each run once; requires native WezTerm and the configured WSL tools |
| Linux contracts | `bash wsl/tests/run.sh` | Real disposable homes/Git/worktrees/tmux, shell/profile and vault behavior; package/network fixtures |
| Windows/WSL bridge | `python windows/tests/wsl_bridge.py -v` | Real path conversion, WSL vault copy and native Git interoperability |
| Live builds | `bash wsl/tests/run.sh --acceptance` | Packages present, real C build and tmux |
| WezTerm Windows gate | `pwsh -File wezterm/tests/run.ps1` | Native fallback, the Windows tmux default and the real Windows/WSL boundary |
| Host and WSL status | `python -B utils/tools/dt.py` | Read-only status for the configured host and WSL environment |
| Native memory callbacks | `python -m unittest discover -s windows/tests -p '*memory_live.py' -v` | Installed PowerShell cwd-only Unicode loading and a real native Codex SessionStart turn; requires signed-in Codex and trusted hooks |

## Interactive checks

- `pwsh -File windows/tests/obsidian_acceptance.ps1` checks the Obsidian renderer and registered startup vaults; launch Obsidian normally first.
- To test moving a live WSL pane into another window, run this from a Windows desktop; the test owns its WezTerm process and tmux socket:

```sh
WEZTERM_TEST_TMUX_GUI=1 python -X utf8 -B wezterm/tests/windows_tmux_test.py -v
```

The WSL suite needs a Git checkout because it exercises repository enrollment.
Offline contracts do not establish authenticated agent workflows, native keyboard or mouse input, or real remote vault synchronization.

## Prerequisites

Native tests require Python 3 and PowerShell 7.3+.
Linux tests require Python 3, uv, Git, jq, zsh and tmux.
The bridge requires Windows, an initialized distro and Linux jq.
## Off Linux

Off Linux, `tests/run.sh` runs the shared Linux suite and the PowerShell contracts (under Linux pwsh) in a throwaway Ubuntu container (`tests/container/run.sh`); Linux pwsh results do not verify Windows behavior.
Native-only tests, `windows/tests/wsl_bridge.py`, `pwsh -File wezterm/tests/run.ps1` and desktop acceptance run by hand on Windows.
None of these checks establishes authenticated agent/Obsidian synchronization or GUI acceptance.

## Live acceptance

Live acceptance builds in a temporary directory and uses a private tmux socket.
Missing prerequisites fail it; they are not skipped or counted as successful builds.
See [results](./verification-results.md) for local results.
GitHub release metadata now supplies the OMP asset and SHA-256; full package installation and live workstation builds still need workstation acceptance.

*See also: [results](./verification-results.md) · [Windows index](../windows.md) · [pack template](../../work_template/README.md)*

