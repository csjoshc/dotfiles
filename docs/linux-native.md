# Native Linux developer host

Status: migration plan. The first committed slice reports host identity in `dt --json`; it does not provision Linux.
This plan describes the target and the checks required before making the new machine an everyday agent host.

## Decision and boundaries

Support three **physical host types**: macOS, Windows with WSL, and native Linux.
Windows and WSL are one host with two execution environments. Windows owns the GUI and host provisioning; WSL owns the Ubuntu toolchain and agents.
Do not present WSL as a fourth, independently configured computer.
Native Linux owns both its Linux runtime and its optional KDE desktop.
An SSH session on Linux is not a separate host type.

The first machine is a refurbished x86-64 mini PC, roughly $200, with an SSD and at least 16 GB RAM; 32 GB is preferable for concurrent agents.
Start with an Ubuntu-based KDE distribution that satisfies the current `wsl/lib/packages.sh` Ubuntu 24.04+ requirement.
Verify the exact OS release and package names on the real machine before enabling automated installation.

This is a new host, not a replacement for the Mac or the Windows/WSL workstation.
Existing hosts must continue to boot and run agents while Linux support is developed.

```mermaid
flowchart LR
    Mac["macOS host"]:::service --> MacBoot["bootstrap.sh"]:::library
    subgraph Pair["Windows + WSL: one host"]
        Win["Windows GUI and bootstrap.ps1"]:::service --> Wsl["WSL Ubuntu runtime"]:::library
    end
    subgraph Native["Native Linux host"]
        KDE["KDE desktop and Linux services"]:::service --> LinBoot["bootstrap-linux.sh"]:::library
    end
    Wsl --> WslBoot["bootstrap-wsl.sh"]:::library
    WslBoot --> Shared["Shared Linux packages, shell, Git, packs and agent setup"]:::library
    LinBoot --> Shared
    classDef service fill:#3B82F640,stroke:#3B82F6,stroke-width:1.5px
    classDef library fill:#0284C740,stroke:#0284C7,stroke-width:1.5px
```

The diagram shows planned ownership, not a claim that `bootstrap-linux.sh` exists.

## Current code to preserve

| Area | Current owner | Planned boundary |
| --- | --- | --- |
| Mac packages and links | `bootstrap.sh`, `Brewfile`, `lib/links.sh` | No change to Mac installation |
| Windows host | `bootstrap.ps1`, `windows/` | Windows stays paired with WSL |
| Ubuntu package releases | `wsl/lib/packages.sh`, `wsl/packages.apt`, `wsl/packages.tsv` | Share the Ubuntu implementation, not a second downloader |
| Linux home and packs | `wsl/lib/shell.sh`, `wsl/lib/config.sh`, `wsl/lib/packs.sh` | Extract only the paths needed by a second Linux consumer |
| Agents | `harness/apply.py`, `harness/managed.json`, `skills/sync/sync.py` | Reuse owned settings; notification delivery differs by environment |
| Terminal sessions | `wezterm/lib/`, `wezterm/tmux/`, `wezterm/herdr/` | Keep session ownership in tmux or Herdr, not KDE |
| Local file and URL actions | `wsl/open-file.py`, `wsl/open-url.py`, `wsl/open-image.py` | Linux desktop uses native handlers; remote SSH must not silently open the server's GUI |
| Drift | `tools/dt.py`, `components.json` | Native Linux checks must not run WSL-only apply commands |

Some files under `wsl/` already implement generic Linux behavior. Do not rename that tree wholesale while Windows Terminal retirement is in progress.

## Sequenced delivery

Each step merges independently; its acceptance must not depend on unfinished steps.

### Identify the host without changing installs

Add read-only host identity to `dt --json`.
The host is `mac`, `windows-wsl`, or `linux`; runtime is `mac`, `windows`, `wsl`, or `linux`.
Use the Linux kernel release to identify WSL so an SSH session without `WSL_DISTRO_NAME` is still classified correctly.
Unknown systems report `unsupported` rather than pretending to be Linux.

Acceptance: native Linux, WSL, Windows, Mac and unsupported inputs have unit tests.
Existing `components.json` platform filtering, `dt up`, and all bootstraps behave as before.
The identity is diagnostic, not a permission or security boundary.

### Extract the shared Ubuntu setup

Wait until the Windows Terminal retirement changes have merged before editing overlapping `wsl/` code.
Keep `bootstrap-wsl.sh` as the WSL entry point and its Windows-path handling intact.
Introduce a shared Linux package/configuration layer by moving code only where the native entry point needs it.
Preserve release checksum validation, version checks, backup-before-link behavior, pack ordering and local secrets.

Acceptance: existing WSL tests and native Windows acceptance still pass.
A disposable Linux home produces the same WSL-owned links and agent configuration as before.
No Windows executables are selected as Linux tools.

### Add native Linux bootstrap

Introduce `bootstrap-linux.sh` for supported Ubuntu-based systems; no separate install framework.
Reuse packages, shell, Git, packs and skill sync. Add an explicit `linux` harness profile only where its managed keys differ.
Keep installers idempotent, with dry-run and actionable errors for unsupported distributions or architectures.
Do not change the default shell or install a GUI for a remote-only user without an explicit setup choice.

Acceptance: fresh-home bootstrap, rerun, dry-run and failure-path checks pass on Linux.
A real KDE machine can clone the repo, bootstrap, open zsh, attach a tmux session and run agent commands.
No secret values enter Git or process output.

### Add the optional KDE desktop adapter

Link native WezTerm config and install a compatible Linux build from a reviewed package source.
Test Herdr and tmux before setting a Linux default; `wezterm/lib/frontend.lua` currently defaults Linux to the native backend.
Implement desktop file/URL open, clipboard, fonts, notifications and appearance through Linux facilities where appropriate.
Detect an absent GUI session. Do not forward a remote SSH click into an arbitrary server-side desktop.

Acceptance: opening a file with a line number and a browser URL works locally under KDE.
SSH-only use succeeds without a running Plasma session.
WezTerm shortcuts, dark/light appearance and agent status are tested on the physical desktop.

### Make the box safe to leave running

Document Tailscale plus SSH access, private-network policy, recovery SSH, and the distinction between a KDE login and a system service.
SSH is the recovery path; remote desktop is optional and must not be required after reboot.
Configure no-suspend-on-AC and BIOS power restoration on the machine, not by silently changing laptop defaults.
Keep tmux or Herdr sessions independent of a GUI connection.
A host reboot kills normal processes; restoring an agent after reboot requires a separate, tested resume policy, not a claim that tmux survives reboot.

Decide before rollout: full-disk encryption versus unattended reboot, backup destinations and retention, credentials needed for restore, and whether any user service needs lingering.
Never expose SSH/RDP directly to the public internet or enable unattended desktop login just to make remote desktop work.
Keep machine-specific addresses, credentials and pack data outside this repository.

Acceptance: disconnect/reconnect from another computer and a phone without losing a running tmux task.
After a power interruption, the machine is reachable by the chosen recovery method.
Restore a repo and its non-secret state from backup onto a spare disk or test home.
Record resource use with representative parallel agent sessions on the actual RAM configuration.

### Finish drift, documentation and acceptance

Teach `dt` native Linux component selection instead of reusing the current `linux` tag that means WSL in practice.
Check the native bootstrapped links, required packages, selected terminal backend and remote-host prerequisites.
Retain Windows host aggregation of WSL status rather than showing them as unrelated hosts.
Update `BOM.md`, `PARITY.md`, `docs/operations.md`, test routing and the README only where existing claims become false.

Acceptance: a native Linux CI job checks pure/config contracts, with an Ubuntu 24.04 job retained for WSL compatibility.
The physical KDE machine passes shell/agent/terminal acceptance and long-running reconnect tests.
Windows PowerShell and WSL acceptance run on a real paired host; Mac strict tests run on a Mac.
CI alone cannot prove KDE session, power recovery or remote desktop behavior.

## Cutover gates and failure handling

| Gate | Required evidence | Failure response |
| --- | --- | --- |
| Shared Linux extraction | WSL bootstrap/link/agent parity and Windows integration tests | Revert the shared extraction; leave WSL adapter in place |
| Native bootstrap | Disposable-home tests and a fresh real-host run | Do not apply desktop or host services; correct the failing Linux layer |
| KDE frontend | Local GUI acceptance and SSH-only acceptance | Keep a working SSH + tmux path; do not change the Linux default backend |
| Remote-ready | External reconnect, reboot/recovery and backup restore drill | Do not treat the box as the sole location of important work |

Use a separate branch for each coherent change. Do not merge the Windows Terminal cleanup into the Linux stack as incidental work.
No stage should require Nix, Ansible, containerizing all developer tools, or a permanent parallel copy of the WSL installer.

## Open decisions to settle on the actual box

- Distro/release, package repository for native WezTerm, and KDE remote desktop choice after a live test.
- Herdr versus tmux as Linux's default agent host, including multi-client attach and notification behavior.
- Full-disk encryption and unattended reboot tradeoff; documented SSH recovery path.
- Snapshot/backup scope, retention and a tested restore procedure.
- Maximum useful concurrent agents for 16 GB versus 32 GB; base the limit on measured swap and memory use.
