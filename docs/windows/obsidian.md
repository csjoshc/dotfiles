---
tags: [windows, obsidian]
---
# Windows Obsidian vaults

## Requirements

Windows installs Obsidian and native Git.
The Obsidian 1.12.7+ installer is required for its native CLI, along with any higher minimum from shared plugin manifests; incompatible existing installations require explicit updating.
Quit Obsidian before applying setup so its process cannot overwrite the native startup registry.

## Startup vaults

An ordinary host setup reads `%APPDATA%/obsidian/obsidian.json` and updates the shared configuration in each vault marked open for the next normal icon launch.
If none is open, it selects the latest registered existing vault; a new workstation gets `%USERPROFILE%/Documents/Obsidian/Main`.
The registry keeps other vault entries and settings, with backups.

Seed and register a different vault, and select it for later Start menu or taskbar launches:

```powershell
./bootstrap.ps1 -AddVault 'C:\Notes\My Vault'
```

The host converts its path and calls the portable vault engine in WSL.
Native vault copies are real files; bootstrap's registry links stay in Linux home.
Git for Windows can use the resulting repository.

## Runtime checks

Bootstrap enables the native CLI, starts Obsidian without launch overrides, waits for `Obsidian.com`, disables Restricted mode, and compares loaded plugin IDs with the copied community-plugin list.
Setup fails if plugins do not load or an overridden config folder ignores `.obsidian`.
It leaves Obsidian open; subsequent normal launches restore the registered startup vault with these settings.
For read-only registration and file checks, run `python -B utils/tools/dt.py` from the primary checkout.
That check does not launch Obsidian or replace setup's runtime verification.
- CLI: https://help.obsidian.md/cli
- Configuration folders: https://help.obsidian.md/Files+and+folders/Configuration+folder

## Add, update, capture, remove

Explicit add/update/capture/remove use the shared vault engine: missing-only for `-AddVault`, explicit `-Update` to overwrite shared defaults, preserved per-vault Git settings, disabled first-open auto synchronization for existing folders, and disabled push/pull without a remote.
`-CaptureVault` writes shared changes back to the winning layer; review its Git diff.
`-RemoveVault` unregisters from bootstrap without deleting notes; native Obsidian history remains.
A later normal host setup enrolls startup vaults again.
Normal application setup updates shared defaults in the startup vaults automatically.
Local app/workspace settings remain local.
First Windows enrollment pauses inherited Git settings before launch, with prior settings backed up outside the vault; unfinished Git operations block setup.
Configure native Git credentials/identity and review the checkout before deliberately re-enabling synchronization.

The per-project notes store is in [notes store](#notes-store).

## Notes store

Per-project agent notes stay on the Windows filesystem: Obsidian can open a `\\wsl$\<distro>\home\<user>\notes` vault, but change watching and file locking over that share are unreliable, so the vault is `%USERPROFILE%\notes`, one folder per repo, registered with `-AddVault` (see above).
A WSL agent links that folder from the Windows mount instead of the `~/notes/<repo>` that `BOM.md#obsidian` describes for Mac and Linux:

```sh
ln -s /mnt/c/Users/<user>/notes/<repo> .agent-local/notes
```

Line endings, permissions and Git behavior follow the `/mnt/c` filesystem, and obsidian-git commits from the native side.
### Link check

The shared `notes-store-check` helper validates the link before agents use the store: it rejects missing, real, dangling and non-directory links, and WSL targets outside `/mnt/`.
`tests/bootstrap/notes_store_test.py` covers those failures, valid links and quiet/explicit-checkout use; its `/mnt/c` acceptance case runs on WSL and skips on hosts without that mount.
The `wsl` suite runs this shared behavior suite natively on Linux and WSL, and elsewhere in the gate's Ubuntu container (`tests/container/run.sh`).
These checks do not verify native Windows onboarding or real Obsidian indexing, change watching and synchronization for the notes store; `dt` does not check its link.

*See also: [Windows setup](./setup.md) · [Windows index](../windows.md)*
