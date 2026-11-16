---
tags: [linux, planning]
---
# Native Linux developer host

**Status:** migration plan.
The first committed slice reports host identity in `dt --json`; it does not provision Linux yet.
This page tracks the target and checks before making the machine an everyday agent host.

## Boundaries

- **macOS** - one physical host, bootstrapped by `bootstrap.sh`.
- **Windows + WSL** - one host.
  Windows owns GUI; WSL owns Ubuntu runtime.
  Do not count WSL as a separate computer.
- **Native Linux** - owns its Linux runtime and optional KDE desktop.
  SSH sessions are sessions, not host types.

The first box is a refurbished x86-64 mini PC (~$200, 16+ GB RAM, SSD).
Start with Ubuntu-based KDE that satisfies the `linux/wsl/packages.sh` requirement (Ubuntu 24.04+).
Verify OS release and package names on actual hardware before automating installation.
This host supplements existing ones; they stay functional while Linux support is developed.

```mermaid
flowchart LR
    Mac["macOS host"]:::service --> MacBoot["bootstrap.sh"]:::library
    subgraph Pair["Windows + WSL: one host"]
        Win["Windows GUI and bootstrap.ps1"]:::service --> Wsl["WSL Ubuntu runtime"]:::library
    end
    subgraph Native["Native Linux host"]
        KDE["KDE desktop and Linux services"]:::service --> LinBoot["bootstrap-linux.sh (planned)"]:::library
    end
    Wsl --> WslBoot["bootstrap-wsl.sh"]:::library
    WslBoot --> Shared["Shared Linux packages, shell, Git, packs, agent setup"]:::library
    LinBoot --> Shared
    classDef service fill:#3B82F640,stroke:#3B82F6;
    classDef library fill:#0284C740,stroke:#0284C7;
```

The diagram shows planned ownership.
`bootstrap-linux.sh` does not exist yet.

## Current code to preserve

| Area | Current owner | Boundary |
|---|---|---|
| Mac packages and links | `bootstrap.sh`, `packages/Brewfile`, `utils/lib/links.sh` | No change |
| Ubuntu package releases | `linux/wsl/packages.sh`, wsl/*.tsv | Share Linux code, not a second downloader |
| Linux home and packs | `linux/wsl/shell.sh`, config.sh, packs.sh | Extract only paths needed by a second Linux consumer |
| Agents | `harness/apply.py`, managed.json, utils/lib/skills.sh (skillshare) | Reuse owned settings; notification delivery differs by environment |
| Terminal sessions | `wezterm/lib/`, tmux/, herdr/ | Keep session ownership in tmux or Herdr |
| File and URL openers | wsl/open-file.py, open-url.py, open-image.py | Linux desktop uses native handlers; remote SSH must not forward to the server's GUI |
| Drift detection | `utils/tools/dt.py`, components.json | Native Linux checks must not run WSL-only apply commands |

Some files under `wsl/` already implement generic Linux behavior.
The setup layers are in `linux/`: `linux/lib` is shared, and `linux/wsl` keeps the WSL names over it, so `wsl/` holds only what runs after setup.
Do not rename wholesale while Windows Terminal retirement is in progress.

## Delivery steps

The six steps are in [sequenced delivery](./linux-native-plan.md).

## Cutover gates

| Gate | Required evidence | Failure response |
|---|---|---|
| Shared Linux extraction | WSL bootstrap/link/agent parity and Windows integration tests | Revert the shared extraction; leave WSL adapter in place |
| Native bootstrap | Disposable-home tests and a fresh real-host run | Do not apply desktop or host services; correct the failing Linux layer |
| KDE frontend | Local GUI acceptance and SSH-only acceptance | Keep working SSH + tmux path; do not change Linux default backend |
| Remote-ready | External reconnect, reboot/recovery, backup restore drill | Do not treat the box as the sole location of important work |

One coherent branch per step.
Do not merge the Windows Terminal cleanup into the Linux stack as incidental work.
No stage should require Nix, Ansible, containerizing all developer tools, or a permanent parallel copy of the WSL installer.

## Open decisions (settle on the actual box)

- Distro/release, WezTerm repository source, and KDE remote desktop choice after live testing.
- Herdr versus tmux as Linux's default agent host, including multi-client attach and notification behavior.
- Full-disk encryption and unattended reboot trade-off; documented SSH recovery path.
- Snapshot/backup scope, retention, and a tested restore procedure.
- Maximum useful concurrent agents for 16 GB vs 32 GB; base the limit on measured swap.
