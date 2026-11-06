# Orca optional setup

**Summary:** Orca is an opt-in desktop terminal host with a phone companion.
An agent uses `dt --json` to discover this component, then reconciles this bill of materials against the selected machine with the user's approval.
`dt` does not install Orca, modify profiles, grant plugin access or prove runtime parity.

## Choose the scope first

| Scope | macOS | Windows desktop with WSL agents |
|---|---|---|
| Stock desktop and phone | Use the official app and native settings; no custom plugin required | Use the official Windows app; keep development tools and guarded agents in WSL |
| Appearance and native shortcuts | Reconcile the authored preset through native settings | Reuse portable appearance values only; retain native Windows shortcuts until reviewed |
| Custom Dotfiles plugin | Experimental; requires the pinned native patch below | Not accepted on Windows or the Windows/WSL boundary; do not load the Mac preset as a port |
| Clone and fan-out | Known normal-profile login-wrapper failure; not working parity | Unverified; the current Python bridge does not establish native Windows process ownership |
| Phone access | Pair with the desktop app; no second `orca serve` process is required | Same intended desktop-host arrangement; actual Windows/phone acceptance is still required |

Linux discovery includes WSL; it is not a claim that a standalone Linux desktop installation has been validated.
Do not install the experimental layer merely because the scanner lists it.

## Scan and hand off to an agent

From the approved primary checkout:

| Environment | Read-only scan |
|---|---|
| Mac or WSL, with `dt` installed | `dt --json` |
| Mac or WSL, without the command link | `python3 -B tools/dt.py --json` |
| Native Windows, with Python and PowerShell available | `pwsh -NoProfile -File tools/dt.ps1 --json` |

The `orca` record points here and has no automatic apply command.
A noninteractive `dt up` leaves this risk-ask component unapplied unless explicitly selected for consent.
An unknown or changed record means the source has not been acknowledged on that machine, not that an installation should be forced.
Source fingerprints include this guide and the adjacent configuration, plugin, patch and adapters.

Ask the agent to read this file, choose the desktop/phone or experimental scope, inventory prerequisites and show the proposed changes before applying them.
Require it to report unsupported capabilities rather than substitute different behavior.
Do not run whole-machine bootstrap from a feature worktree.
For publication review, a linked worktree may be scanned, but `dt up` must run from the primary checkout.

## Bill of materials

| Item | Source or owner | Reconciliation |
|---|---|---|
| Desktop app and phone companion | https://github.com/stablyai/orca | Use the project's official platform downloads; record app version and selected profile |
| Mac stock installer | `brew install --cask stablyai/orca/orca` | Optional; bare `orca` is the unrelated Plotly cask |
| Windows host and WSL foundation | [Root BOM](../BOM.md), [Windows guide](../docs/windows.md), `bootstrap.ps1` and `bootstrap-wsl.sh` | Reuse existing setup, distro selection and guard checks; do not create a second toolchain |
| Terminal font | JetBrains Mono Nerd Font | Verify the installed family name; the Mac preset uses `JetBrainsMono NF` |
| Preferences | [settings.json](settings.json) | Desired keys only, not a full profile |
| Mac native shortcuts | [keybindings.json](keybindings.json) | Merge approved `platforms.darwin` entries; there is no authored Windows override set |
| Experimental worker | [plugin/orca-plugin.json](plugin/orca-plugin.json), `plugin/*.mjs` | Load from the full approved dotfiles checkout, not a copied plugin directory |
| Process, lease and notification adapters | `workflows.py`, `status.py`, existing `wsl/`, `iterm2/lib/agent.py` and `wezterm/` adapters | Keep adjacent sources; do not create duplicate lease or hook owners |
| Agent registrations | [harness/managed.json](../harness/managed.json), `harness/apply.py` | The sole writer of repo-owned registration keys; preserve other hooks and guards |
| Native extensions | [native.patch](native.patch) | Apply only to the pinned source below; no prebuilt custom Windows app is provided |

Orca stays outside the default Brewfile and Windows app installation set.
Existing iTerm2 and WezTerm setups remain available.
Do not commit app bundles, generated profiles, pairing links, credentials or sessions.

## Desktop and phone setup

1. Confirm OS, host versus WSL execution, checkout revision, installed app, selected HOME and selected app-data/profile directory.
   Check whether a user session is running; do not restart it without approval.
   Ask before installing or replacing an existing app or conflicting configuration.
2. Reuse the platform foundation from the root BOM.
   On Windows, inspect `./bootstrap.ps1 -DryRun` before any approved reconciliation.
   Native Windows agent command guards are not supported by this repo; use the documented WSL harness setup and checks.
   Do not silently install Mac scripts into Windows locations or treat a WSL HOME as the desktop app's HOME.
3. Use native settings to apply approved portable appearance values from `settings.json`.
   On Windows, exclude `terminalMacOptionAsAlt`; verify the font name and review shortcut policy rather than translating every Cmd chord to Ctrl.
   Preserve credentials, accounts, projects, sessions and unrelated preferences.
   Never overwrite internal JSON or SQLite persistence.
   Desktop Terminal mode fits the CLI workflow; the preset selects blank shells but does not override `agentDefaultSurface`.
   Phone chat view is a separate choice for supported terminal agents, not a requirement to launch desktop Chat UI.
   The pinned build supports Claude/Codex terminal chat views but not Devin; WSL projects fall back to terminal launches, and phone chat availability must be checked on the actual host.
4. Inspect the effective agent hooks and guards before launching a real agent.
   Stock builds do not implement this patch's external-ownership controls.
   If the selected build cannot preserve the existing registrations, stop that integration and report the blocker rather than disable guards.
   An isolated evaluation is not permission to alter normal agent configuration.
5. Add a parent directory as a folder workspace when the goal is a terminal container over several repositories.
   Do not also import every child repository unless the user wants those projects in the sidebar.
   A folder workspace does not create isolated worktrees for those repositories.
   Agents may manage their own leases, but Orca's original workspace context does not automatically follow a changed agent cwd.
6. Pair the phone through the desktop app's Mobile settings.
   Keep pairing material private and verify the intended device.
   Test attaching to an actual supported agent, sending a harmless input, reconnecting and retaining the session.
   The desktop must remain available; do not promise phone acceptance from desktop-only tests.

The project Setup script prepares a new worktree; it is not a replacement for shell initialization or a fix for process ownership.
Choose one owner for worktree creation and cleanup.
Before deleting a lease, preserve changed and untracked files and stop or relocate agents using it.
Deleting a directory does not necessarily clear conversation history.

## Experimental Mac native build

This is the reproducible source path for the locally tested custom app, not a prerequisite for stock desktop/phone use.
The custom clone/fan-out defect described below remains unresolved.

- Upstream: https://github.com/stablyai/orca at `v1.4.250`, commit `b98a0fba16561fadc06868fe3e8710781d705efd`.
  Use a separate source checkout/worktree at that base.
  Run `git apply --check <dotfiles>/orca/native.patch`, then apply the patch.
  Do not apply it to an arbitrary newer release.
- Use upstream's declared pnpm version, frozen dependency installation, mobile-web dependencies and native toolchain.
  Verify `pnpm --version` against `packageManager`.
  Do not change release-age controls, global package-manager configuration or security checks.
  Run upstream `pnpm run tc`, the affected hook/plugin tests and `pnpm run build:mac`.
- Build/evaluate with a disposable HOME, `SHELL=/bin/sh`, `ORCA_DISABLE_MACOS_LOGIN_SHELL=1` and `ORCA_BACKGROUND_LAUNCH=1`, without release credentials or release-channel flags.
  Preserve the packaged terminal-host smoke test.
  These isolation settings deliberately bypass the normal macOS login launcher and cannot prove normal-profile cloning.
  Use upstream's local build identity and ad-hoc signing, not a production release identity.
- Validate the packaged app before replacement.
  With explicit approval, preserve the existing bundle and profile backup, record the version and resource hash, and replace the selected app.
  Keep rollback material outside the repository.
  Do not accept stock updater/cask replacement over the custom build without rebasing and revalidating the patch.

To regenerate the patch, include reviewed new upstream files using `git add -N -- <explicit-reviewed-paths>` before exporting the diff.
Run `git diff --binary --full-index v1.4.250 -- | sed 's/^ $//' > <dotfiles>/orca/native.patch` in that source worktree.
The blank-context normalization avoids trailing whitespace without changing patch applicability.
Recheck application against a clean pinned base.

## Experimental Mac profile activation

Follow [the general settings migration rules](../docs/operations.md#agent-assisted-settings-migration) as well as this sequence.
The native editable shortcut file is `<selected HOME>/.orca/keybindings.json`, not necessarily inside app-data.

1. Reconcile the four notifier links against the approved checkout: `wezterm/notify.sh`, `wezterm/codex-notify.sh`, `wezterm/opencode/wezterm-notify.js` and `wezterm/omp/wezterm-notify.js`.
   Reconcile owned notifications through `harness/apply.py`, including `devin.notify`.
   Check existing safety and merge guards; do not replace other hooks.
   A temporary worktree deployment requires explicit approval and a removal step: repoint the plugin and adapters to primary after merge before removing that worktree.
2. While the selected runtime is stopped, use that patched app's CLI with its exact `ORCA_USER_DATA_PATH`.
   Run `orca agent hooks ownership --agent claude --mode external --json` and repeat for each approved Claude-family, Devin, Codex, OpenCode and OMP provider using its CLI provider ID.
   These change installation ownership, not permissions.
   Keep status ingestion enabled.
   If maintenance refuses the profile format or an active runtime, stop; do not edit internal persistence.
3. Read only the authored preference names through Settings or the existing `settings.get` bridge.
   Show key-level differences and obtain approval.
   Apply through Settings or `settings.set`, and individual shortcuts through Settings > Shortcuts or `keybindings.setAction`.
   If editing the user-editable shortcut file, back it up, merge only approved platform entries and reload through Shortcuts.
   Keep the Cmd+1/Ctrl+1 tab/workspace swap together.
   Obtain approval before changing terminal-first to Orca-first ownership.
4. Read values back and compare again; matching values require no write.
   Preserve unrelated overrides and native migration fields.
   Use a disposable project to check appearance and shortcuts without changing the user's clipboard or closing existing sessions.
5. Enable the plugin system through the selected app.
   Run `orca plugin validate <dotfiles>/orca/plugin --json`, then `orca plugin dev load <dotfiles>/orca/plugin --json`.
   Review the returned grants and obtain explicit approval before repeating with `--approve <fingerprint>`.
   The trusted Node worker has the user's machine access, and same-access edits reload automatically.
   Its shared appearance controller makes shared dark/light state authoritative over Orca's prior theme choice; include this in consent.
6. Verify `orca plugin list --json`, the actual executable/version/profile, Python 3, Git and Treehouse availability in the desktop worker, and a cold restart.
   The registered source path must remain available.
   A running worker alone does not prove its commands work.
   The user performs visible/Dock and real keyboard checks; agent-launched tests remain hidden.

After the approved setup and activation are actually checked, `dt up orca --yes orca --activate orca` acknowledges the source revision from the primary checkout.
This is a ledger acknowledgement, not installation or live-profile verification.
Do not acknowledge missing Windows capabilities as working.

## Verification and known limits

| Check | Command or acceptance |
|---|---|
| Node plugin tests | `tests/run.sh --orca` |
| Python adapter/policy tests | `uv run pytest -q -p no:xdist orca/tests` |
| Generated shortcut reference | `python3 tools/terminal_bindings.py --check` |
| Existing isolated stock probe | `python3 -B tests/terminal/platforms/orca_probe.py --scratch <private-scratch>` |
| Stock worktree/cwd inheritance | Add `--worktrees` to that probe; its gaps are not custom-plugin acceptance |
| Actual use | Selected profile, physical shortcuts, normal shell launch, real-agent permissions/status and phone reconnect |

The installed Mac profile has persisted preferences and loaded the plugin; the user confirmed Cmd+Shift+T changes light/dark.
Cmd+E, Cmd+Shift+E and Cmd+Shift+G failed in actual use.
The process bridge does not handle the normal protected `/usr/bin/login` parent of the user shell; inspecting that root raises EPERM.
Do not request elevated privileges or disable macOS login attribution to hide the defect.
Agent clones also do not establish saved-conversation fork parity.

Cmd+Shift+N still invokes native new-worktree creation.
Moving the existing pane to a new tab is the accepted replacement, but that binding change has not shipped here.
The experimental plugin's current pane-to-tab command uses Cmd+Shift+B.
Windows/WSL runtime, real-provider permission lifecycles and full foreground acceptance remain unverified.
[PARITY.md](../PARITY.md) and the [generated binding reference](../docs/terminal-bindings.md) own the remaining behavior inventory.
