---
tags: [linux, planning]
---
# Native Linux sequenced delivery

Each step merges independently; acceptance must not depend on unfinished steps.
Steps 1–3 merged; the first host is the headless Raspberry Pi 400 ([always-on Pi agent host](./linux-pi-host.md)).
The KDE desktop adapter and the desktop-side safety work remain, retargeted to a later box.

1. **Identify the host without changing installs. (done)**
   `dt` reports host identity in `dt --json` through `utils/tools/host_platform.py`.
   Values: `mac`, `windows-wsl`, or `linux`.
   WSL is classified by kernel release so SSH sessions without `WSL_DISTRO_NAME` are correct.
   Unknown systems report `unsupported` rather than pretending to be Linux.

2. **Extract the shared Ubuntu setup. (done)**
   `linux/lib/` holds the shared layers: packages, config, shell, packs and agents.
   `bootstrap-wsl.sh` stays the WSL entry point with its Windows-path handling intact.
   Checksum validation, version checks, backup-before-link behavior, pack ordering, and local secrets are preserved.

3. **Add native Linux bootstrap. (done)**
   `bootstrap-linux.sh` supports Ubuntu 24.04 or newer on arm64 and x86-64, with `--dry-run`, and refuses a WSL kernel and unsupported distributions.
   `linux/native/` reuses packages, shell, Git, packs, and skill sync from `linux/lib/`.
   `linux-base`, `linux-harness` and `python-tooling` are the `dt` components for the host.
   The bootstrap does not change the default shell or install a GUI.
   Codex, OpenCode and the Paseo CLI install from npm under a minimum-release-age window.

4. **Optional KDE desktop adapter.** Link native WezTerm config and install a reviewed Linux package.
   Test Herdr and tmux before setting a default; `wezterm/lib/frontend.lua` defaults Linux to the native backend.
   Implement file/URL open, clipboard, fonts, notifications, and appearance through Linux facilities where appropriate.
   Detect absent GUI session - remote SSH clicks must not silently open the server-side desktop.
   Acceptance: opening a file with a line number and a browser URL works locally under KDE; SSH-only use succeeds without Plasma desktop running.

5. **Make the host safe to leave running.**
   The headless half is done on the Pi: Tailscale plus `ssh://` access, tailnet policy, and OpenSSH kept as the tested recovery route are in [native Linux host](./linux-native.md) and [always-on Pi agent host](./linux-pi-host.md).
   For a desktop box, document the difference between KDE login and system services.
   Remote desktop is optional and never required after reboot.
   Configure no-suspend-on-AC and BIOS power restoration on the machine itself (not laptop defaults).
   Keep tmux/Herdr sessions independent of GUI.
   After reboot, a separate tested resume policy restores agents; tmux does not survive reboot alone.
   Decide before rollout: full-disk encryption vs. unattended reboot, backup destinations and retention, and credentials needed for restore.
   Do not expose SSH/RDP to the public internet or enable unattended desktop login just for remote desktop access.
   Acceptance: disconnect/reconnect from another computer without losing a tmux task; after power interruption the machine is reachable via recovery method; restore repo and non-secret state from backup to spare disk.

6. **Final drift, documentation, and acceptance.**
   `dt` selects native Linux components rather than reusing the `linux` tag that once meant WSL; `linux-base` and `linux-harness` already carry that selection.
   The Pi's own BOM host steps, drift checks and acceptance run are tracked in [always-on Pi agent host](./linux-pi-host.md).
   Retain Windows host aggregation of WSL status.
   Update `BOM.md`, `PARITY.md`, test routing, and README only where existing claims become false.
   Acceptance: a native Linux CI job checks pure/config contracts; a physical desktop machine passes shell/agent/terminal acceptance and reconnect tests; CI alone cannot prove a GUI session, power recovery, or remote desktop behavior.


*See also: [native Linux host](./linux-native.md) · [always-on Pi agent host](./linux-pi-host.md)*
