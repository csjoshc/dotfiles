# Native Linux developer host

**Status:** migration plan. The first committed slice reports host identity in `dt --json`; it does not provision Linux yet. This page tracks the target and checks before making the machine an everyday agent host.

## Boundaries

- **macOS** — one physical host, bootstrapped by `bootstrap.sh`.
- **Windows + WSL** — one host. Windows owns GUI; WSL owns Ubuntu runtime. Do not count WSL as a separate computer.
- **Native Linux** — owns its Linux runtime and optional KDE desktop. SSH sessions are sessions, not host types.

The first box is a refurbished x86-64 mini PC (~$200, 16+ GB RAM, SSD). Start with Ubuntu-based KDE that satisfies the `wsl/lib/packages.sh` requirement (Ubuntu 24.04+). Verify OS release and package names on actual hardware before automating installation. This host supplements existing ones; they stay functional while Linux support is developed.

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

The diagram shows planned ownership. `bootstrap-linux.sh` does not exist yet.

## Current code to preserve

| Area | Current owner | Boundary |
|---|---|---|
| Mac packages and links | `bootstrap.sh`, `Brewfile`, `lib/links.sh` | No change |
| Ubuntu package releases | `wsl/lib/packages.sh`, wsl/*.tsv | Share Linux code, not a second downloader |
| Linux home and packs | `wsl/lib/shell.sh`, config.sh, packs.sh | Extract only paths needed by a second Linux consumer |
| Agents | `harness/apply.py`, managed.json, lib/skills.sh (skillshare) | Reuse owned settings; notification delivery differs by environment |
| Terminal sessions | `wezterm/lib/`, tmux/, herdr/ | Keep session ownership in tmux or Herdr |
| File and URL openers | wsl/open-file.py, open-url.py, open-image.py | Linux desktop uses native handlers; remote SSH must not forward to the server's GUI |
| Drift detection | `tools/dt.py`, components.json | Native Linux checks must not run WSL-only apply commands |

Some files under `wsl/` already implement generic Linux behavior. Do not rename wholesale while Windows Terminal retirement is in progress.

## Sequenced delivery

Each step merges independently; acceptance must not depend on unfinished steps.

1. **Identify the host without changing installs.** Add read-only host identity to `dt --json`. Values: `mac`, `windows-wsl`, or `linux`. Classify WSL by kernel release so SSH sessions without `WSL_DISTRO_NAME` are correct. Unknown systems report `unsupported` rather than pretending to be Linux. Acceptance: unit tests cover native Linux, WSL, Windows, Mac, and unsupported inputs; existing platform filtering, `dt up`, and all bootstraps behave as before.

2. **Extract the shared Ubuntu setup.** Wait for Windows Terminal retirement changes to merge first. Keep `bootstrap-wsl.sh` as the WSL entry point with its Windows-path handling intact. Introduce a shared Linux package/configuration layer only where the native entry point needs it. Preserve checksum validation, version checks, backup-before-link behavior, pack ordering, and local secrets. Acceptance: WSL tests still pass; a disposable Linux home produces the same links as before; no Windows executables selected as Linux tools.

3. **Add native Linux bootstrap.** Introduce `bootstrap-linux.sh` for supported Ubuntu-based systems. Reuse packages, shell, Git, packs, and skill sync from shared layers. Add an explicit `linux` harness profile only where managed keys differ. Idempotent installs with dry-run and actionable errors for unsupported distributions or architectures. Do not change the default shell or install a GUI without an explicit choice. Acceptance: fresh-home bootstrap, rerun, dry-run, and failure paths pass on Linux; a real KDE machine can clone, bootstrap, open zsh, attach tmux, and run agent commands.

4. **Optional KDE desktop adapter.** Link native WezTerm config and install a reviewed Linux package. Test Herdr and tmux before setting a default; `wezterm/lib/frontend.lua` currently defaults Linux to the native backend. Implement file/URL open, clipboard, fonts, notifications, and appearance through Linux facilities where appropriate. Detect absent GUI session — remote SSH clicks must not silently open the server-side desktop. Acceptance: opening a file with a line number and a browser URL works locally under KDE; SSH-only use succeeds without Plasma desktop running.

5. **Make the host safe to leave running.** Document Tailscale plus SSH access, private-network policy, recovery SSH, and the difference between KDE login and system services. SSH is the recovery path; remote desktop is optional and never required after reboot. Configure no-suspend-on-AC and BIOS power restoration on the machine itself (not laptop defaults). Keep tmux/Herdr sessions independent of GUI. After reboot, a separate tested resume policy restores agents; tmux does not survive reboot alone. Decide before rollout: full-disk encryption vs. unattended reboot, backup destinations and retention, and credentials needed for restore. Do not expose SSH/RDP to the public internet or enable unattended desktop login just for remote desktop access. Acceptance: disconnect/reconnect from another computer without losing a tmux task; after power interruption the machine is reachable via recovery method; restore repo and non-secret state from backup to spare disk.

6. **Final drift, documentation, and acceptance.** Teach `dt` native Linux component selection instead of reusing the `linux` tag that currently means WSL. Check native-bootstrapped links, packages, terminal backend, and remote-host prerequisites. Retain Windows host aggregation of WSL status. Update `BOM.md`, `PARITY.md`, test routing, and README only where existing claims become false. Acceptance: a native Linux CI job checks pure/config contracts; the physical KDE machine passes shell/agent/terminal acceptance and reconnect tests; CI alone cannot prove KDE session, power recovery, or remote desktop behavior.

## Cutover gates

| Gate | Required evidence | Failure response |
|---|---|---|
| Shared Linux extraction | WSL bootstrap/link/agent parity and Windows integration tests | Revert the shared extraction; leave WSL adapter in place |
| Native bootstrap | Disposable-home tests and a fresh real-host run | Do not apply desktop or host services; correct the failing Linux layer |
| KDE frontend | Local GUI acceptance and SSH-only acceptance | Keep working SSH + tmux path; do not change Linux default backend |
| Remote-ready | External reconnect, reboot/recovery, backup restore drill | Do not treat the box as the sole location of important work |

One coherent branch per step. Do not merge the Windows Terminal cleanup into the Linux stack as incidental work. No stage should require Nix, Ansible, containerizing all developer tools, or a permanent parallel copy of the WSL installer.

## Open decisions (settle on the actual box)

- Distro/release, WezTerm repository source, and KDE remote desktop choice after live testing.
- Herdr versus tmux as Linux's default agent host, including multi-client attach and notification behavior.
- Full-disk encryption and unattended reboot trade-off; documented SSH recovery path.
- Snapshot/backup scope, retention, and a tested restore procedure.
- Maximum useful concurrent agents for 16 GB vs 32 GB; base the limit on measured swap.
