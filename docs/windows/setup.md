---
tags: [windows, setup]
---
# Windows setup

Windows owns the GUI and WSL owns the Ubuntu runtime; together they are one host.
Do not list Windows as a fourth host type.
General commands are in [setup](../setup.md).

## WezTerm installation on Windows

Clone this repository and run:

```powershell
pwsh -ExecutionPolicy Bypass -File windows\install-wezterm.ps1           # install everything
pwsh -ExecutionPolicy Bypass -File windows\install-wezterm.ps1 -DryRun   # preview changes
pwsh -ExecutionPolicy Bypass -File windows\install-wezterm.ps1 -Check    # health report
pwsh -ExecutionPolicy Bypass -File windows\install-wezterm.ps1 -AgentHooks  # write Claude hooks from managed.json
```

It installs WezTerm nightly and Git via winget, creates a directory junction at `%USERPROFILE%\.config\wezterm` pointing to the repo's `wezterm/` directory (no developer mode required), and adds an empty `local.lua`.
Junctions at `%USERPROFILE%\.config\herdr` and `%USERPROFILE%\.config\wsl` point to the repo's `herdr/` and `wsl/` directories: a junction's `..` is lexical on Windows, so the config reaches those folders only through them.
When the source is in WSL, the same junctions point to the runtime assets under `%LOCALAPPDATA%\dotfiles\terminal`.
The installer preserves `local.lua` and the frontend selection when it refreshes those assets.
WezTerm runs its Linux helpers from the WSL checkout.
If a real directory exists at one of the junction paths it is moved aside.
`-Check` reports agent hooks; `-AgentHooks` installs them.

## Entry points

| Mode | Preview command | Ownership |
|---|---|---|
| Windows host | `pwsh -File ./bootstrap.ps1 -DryRun` | WSL handoff, then native applications and settings |
| Linux setup | `bash ./bootstrap-wsl.sh --dry-run` | Linux HOME, apt prerequisites, checked upstream binaries in `~/.local` |
| Mac setup | `./bootstrap.sh --dry-run` | Existing Homebrew/iTerm2 setup, unchanged |

Remove the dry-run flag to apply setup.
The host requires PowerShell 7.3+, App Installer/WinGet, and initialized WSL2 Ubuntu 24.04+.
For a missing distro, install it, reboot if requested, and launch Ubuntu once to create its Linux user:

```powershell
wsl --install -d Ubuntu-24.04
```

Bootstrap never resets, converts or deletes distributions.
Select another supported distro with `-Distro`.

The host executes Linux setup before installing desktop applications.
Compatible existing tools are preserved; incompatible versions fail before provisioning.
On a normal host run, `bootstrap.ps1` invokes the existing `windows/install-wezterm.ps1` last, after the WinGet app list and native app configuration, so a WezTerm failure still fails the run without skipping the other apps.
That installer owns WezTerm nightly and its config junctions; `-SkipApps` skips it and `-DryRun` only reports the planned call.
Required versions/providers live in [the Linux manifest](../../wsl/packages.tsv), [apt list](../../wsl/packages.apt) and [host manifest](../../windows/packages.json).

The host dry-run does not execute Linux setup.
Run the Linux preview for its detailed plan.
Live setup runs from the primary checkout.
Linked worktrees support read-only previews and tests.
## Flags

- `-NoPackages` / `--no-packages` configure already installed tools and initialize the existing Linux Node provider before installing the command guard.
- `-NoSync` / `--no-sync` skip external agent sync.
- Normal bootstrap makes the Qwen inference profile available in WSL; `-LocalLlm` / `--local-llm` installs the model weights and server for a WSL inference host.
- To publish an inference host, check `tailscale serve status`, then run `tailscale serve --bg --https=8443 8089` on the host OS after `qwen-38 up` in WSL. Restrict the tailnet policy to intended clients on TCP 8443. To use it from a client, run `qwen-38 connect https://<inference-host>.<tailnet>.ts.net:8443` in WSL. This configures the model endpoint only; it does not connect to a remote development machine.
- `-SkipApps` skips the desktop layer on an ordinary host run.

## Drift after a pull

Review host and WezTerm drift natively, and Linux layers in WSL:

```sh
python -B utils/tools/dt.py   # Windows host
dt                      # inside WSL
```

See [drift detection](../dt.md) for applying and acknowledging changes.

## Windows modifier map

The host modifier mapping lives in `wezterm/lib/platform.lua`.
The resulting key chords appear in `utils/tools/generated/terminal-bindings/index.md`.
The test file `wezterm/tests/windows_test.lua` loads the config as Windows on a Mac and asserts that every Mac shortcut has a Windows counterpart.

## Backends

The tmux and Herdr backends and the native fallback are in [terminal](./terminal.md#backend).
The idle-window rule is in [agent status](./agent-status.md#idle-window-behavior).
Acceptance gates are in [verification](./verification.md).

---

*See also: [setup](../setup.md) · [terminals](../terminals.md) · [Windows index](../windows.md)*
