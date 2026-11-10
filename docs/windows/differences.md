---
tags: [windows, parity]
---
# Windows-only differences

## Obsidian plugins

`windows/lib/host.ps1` declares Windows-skipped and Windows-removed plugins.
The shared vault engine in `utils/lib/vaults.sh` receives those lists through `BOOTSTRAP_SKIP_PLUGINS` and `BOOTSTRAP_REMOVE_PLUGINS`.
Skipped ids remain per-vault; removed ids are pruned from the enabled list by the engine.
The engine's default skips only `obsidian-excalidraw-plugin`, so Mac behavior is unchanged.
Because the Importer plugin is removed from Windows vaults, its `minAppVersion: 1.13.0` does not raise the compatibility floor; Obsidian 1.12.7+ suffices unless another shared plugin demands more.

## WSL command lines

Distro names with spaces require `--distribution-id` for `wsl.exe` command lines.

## Remaining rollout work

The implementation has local contract coverage.
A full workstation run still needs successful package/build acceptance and a normal Start menu/taskbar launch check.
With Obsidian closed, run the host setup, then the drift check and acceptance inside WSL:

```sh
pwsh -File ./bootstrap.ps1
python -B utils/tools/dt.py
bash wsl/tests/run.sh --acceptance
```

No manual profile selection or vault copying is part of the intended setup.

## agent-browser

`agent-browser` 0.41.0 is verified on Windows and Ubuntu-24.04: the manifest installer verifies the Linux release digest, Chrome for Testing launches after the declared NSS/audio packages are installed, and the local-page live test checks refs and off-list navigation rejection.
Run the live test in WSL, or with native Python on Windows:

```sh
python3 -B -m unittest discover -s wsl/tests -p agent_browser_live.py
```

`--headed` also works through WSLg.
SSO uses a separate Linux profile with owner sign-in; Windows Chrome authentication is not imported.
The native named-profile timeout remains a recorded gap in `PARITY.md`.

## Out of scope

Agent authentication, native Git credentials and real remote vault synchronization require the user's accounts.
OpenCode Desktop is outside this rollout.

*See also: [Windows index](../windows.md) · [PARITY.md](../../PARITY.md)*
