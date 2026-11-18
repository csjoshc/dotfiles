---
tags: [linux, planning]
---
# Native Linux sequenced delivery

Each step merges independently; acceptance must not depend on unfinished steps.
The current headless Ubuntu workflow and terminal acceptance steps are in [headless Ubuntu setup](./linux-native.md).

1. **Identify the host without changing installs.** Add read-only host identity to `dt --json`.
   Values: `mac`, `windows-wsl`, or `linux`.
   Classify WSL by kernel release so SSH sessions without `WSL_DISTRO_NAME` are correct.
   Unknown systems report `unsupported` rather than pretending to be Linux.
   Acceptance: unit tests cover native Linux, WSL, Windows, Mac, and unsupported inputs; existing platform filtering, `dt up`, and all bootstraps behave as before.

2. **Extract the shared Ubuntu setup.** Wait for Windows Terminal retirement changes to merge first.
   Keep `bootstrap-wsl.sh` as the WSL entry point with its Windows-path handling intact.
   Introduce a shared Linux package/configuration layer only where the native entry point needs it.
   Preserve checksum validation, version checks, backup-before-link behavior, pack ordering, and local secrets.
   Acceptance: WSL tests still pass; a disposable Linux home produces the same links as before; no Windows executables selected as Linux tools.

3. **Add native Linux bootstrap.** Introduce `bootstrap-linux.sh` for supported Ubuntu-based systems.
   Reuse packages, shell, Git, packs, and skill sync from shared layers.
   Add an explicit `linux` harness profile only where managed keys differ.
   Idempotent installs with dry-run and actionable errors for unsupported distributions or architectures.
   Do not change the default shell or install a GUI without an explicit choice.
   Acceptance: fresh-home bootstrap, rerun, dry-run, and failure paths pass on Linux; a real KDE machine can clone, bootstrap, open zsh, attach tmux, and run agent commands.

4. **Optional KDE desktop adapter.** Link native WezTerm config and install a reviewed Linux package.
   Test Herdr and tmux before setting a default; `wezterm/lib/frontend.lua` currently defaults Linux to the native backend.
   Implement file/URL open, clipboard, fonts, notifications, and appearance through Linux facilities where appropriate.
   Detect absent GUI session - remote SSH clicks must not silently open the server-side desktop.
   Acceptance: opening a file with a line number and a browser URL works locally under KDE; SSH-only use succeeds without Plasma desktop running.

5. **Make the host safe to leave running.** Document Tailscale plus SSH access, private-network policy, recovery SSH, and the difference between KDE login and system services.
   SSH is the recovery path; remote desktop is optional and never required after reboot.
   Configure no-suspend-on-AC and BIOS power restoration on the machine itself (not laptop defaults).
   Keep tmux/Herdr sessions independent of GUI.
   After reboot, a separate tested resume policy restores agents; tmux does not survive reboot alone.
   Decide before rollout: full-disk encryption vs. unattended reboot, backup destinations and retention, and credentials needed for restore.
   Do not expose SSH/RDP to the public internet or enable unattended desktop login just for remote desktop access.
   Acceptance: disconnect/reconnect from another computer without losing a tmux task; after power interruption the machine is reachable via recovery method; restore repo and non-secret state from backup to spare disk.

6. **Final drift, documentation, and acceptance.** Teach `dt` native Linux component selection instead of reusing the `linux` tag that currently means WSL.
   Check native-bootstrapped links, packages, terminal backend, and remote-host prerequisites.
   Retain Windows host aggregation of WSL status.
   Update `BOM.md`, `PARITY.md`, test routing, and README only where existing claims become false.
   Acceptance: a native Linux CI job checks pure/config contracts; the physical KDE machine passes shell/agent/terminal acceptance and reconnect tests; CI alone cannot prove KDE session, power recovery, or remote desktop behavior.


*See also: [native Linux host](./linux-native.md#cutover-gates)*
