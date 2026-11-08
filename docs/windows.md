# Windows and WSL setup

Windows Terminal and WezTerm run login zsh in Ubuntu WSL2.
WezTerm defaults to Herdr, with explicit tmux/native backups.
Linux owns development tools, shell configuration, Git, multiplexers, private packs and agent configuration; Windows owns desktop applications.
Earlier tmux contract results do not establish Herdr Windows or visual acceptance.

## Entry points

| Mode | Preview command | Ownership |
|---|---|---|
| Windows host | `pwsh -File ./bootstrap.ps1 -DryRun` | WSL handoff, then native applications and settings |
| Linux setup | `bash ./bootstrap-wsl.sh --dry-run` | Linux HOME, apt prerequisites, checked upstream binaries in `~/.local` |
| Mac setup | `./bootstrap.sh --dry-run` | Existing Homebrew/iTerm2 setup, unchanged |

Remove dry-run to apply setup. The host requires PowerShell 7.3+, App Installer/WinGet, and initialized WSL2 Ubuntu 24.04+. For a missing distro, run `wsl --install -d Ubuntu-24.04`, reboot if requested, and launch Ubuntu once to create its Linux user. Bootstrap never resets, converts or deletes distributions. Select another supported distro with `-Distro`.

The host executes Linux setup before installing desktop applications. Compatible existing tools are preserved; incompatible versions fail before provisioning.
On a normal host run, `bootstrap.ps1` invokes the existing `wezterm/install.ps1` last, after the WinGet app list and native app configuration, so a WezTerm failure still fails the run without skipping the other apps. That installer owns WezTerm nightly and its config junction; `-SkipApps` skips it and `-DryRun` only reports the planned call. Required versions/providers live in [the Linux manifest](../wsl/packages.tsv), [apt list](../wsl/packages.apt) and [host manifest](../windows/packages.json).

The host dry-run does not execute Linux setup. Run the Linux preview for its detailed plan. Live setup runs from the primary checkout. Linked worktrees support read-only previews and tests. `-NoPackages` / `--no-packages` configure already installed tools and initialize the existing Linux Node provider before installing the command guard. `-NoSync` / `--no-sync` skip external agent sync. `-SkipApps` skips the desktop layer on an ordinary host run.

After a pull, use `python -B tools/dt.py` to review host and WezTerm drift and `dt` in WSL to review the Linux layers.
See [operations](operations.md#after-a-pull-dt) for applying and acknowledging changes.

## Terminal and development workflow

Bootstrap makes `Bootstrap Ubuntu-24.04` the default in Windows Terminal stable's actual user settings (Store and unpackaged locations), launching `zsh -l` in Linux home. The profile commandline passes the distro name unquoted: Store wsl.exe does not dequote its arguments, so a quoted `--distribution "Ubuntu-24.04"` fails with `Wsl/Service/WSL_E_DISTRO_NOT_FOUND` even though the distro exists. Store distro names contain no spaces, but never quote the distro name in wsl.exe commandlines. It clears startup actions and selects `firstWindowPreference: defaultProfile`, so a normal Start menu/taskbar launch opens this shell instead of a saved layout or another profile. Other profiles/settings remain; existing JSONC comments/formatting are retained in a timestamped backup, while the rewritten file uses JSON. Existing tabs keep their running processes; open a new tab or window after setup. A custom shortcut that explicitly passes a different profile/command still overrides app defaults; ordinary application icons need no replacement. This configures Terminal's profile, not Windows' separate OS-wide console-host selection. [Startup settings](https://learn.microsoft.com/en-us/windows/terminal/customize-settings/startup). VS Code gets missing-only Windows defaults and Remote WSL, with login zsh as its Linux terminal profile. Existing settings/keybindings are preserved.

Keep Linux development checkouts under Linux home, such as `~/Projects`, rather than building through `/mnt/c`.
The unified dotfiles checkout is the exception: keep one Windows-readable checkout at `%USERPROFILE%\dotfiles`, because `bootstrap.ps1` passes its own checkout path into WSL.
When the source is under `/mnt/`, WSL setup creates `~/dotfiles` as a relative alias to that same checkout so existing skills and agent instructions resolve consistently; do not clone a second copy in Linux home.
The WSL home links may cross onto the Windows filesystem, and Git is shared between native Windows and WSL, so do not run concurrent Git operations against this checkout.

Windows Terminal's managed appearance and positional Alt bindings come from [windows/terminal.json](../windows/terminal.json); its command palette includes the generated shortcut help. Native WezTerm uses [its existing frontend modules](../wezterm/lib/shortcuts.lua) and opens the explicit WSL domain even from a PowerShell maintenance pane. Both preserve plain Ctrl+C/V for shell and CLI behavior. Alt+T opens a tab; Alt+D and Alt+Shift+D split right and below. Frontend rendering, process lifetime and supported actions have separate acceptance evidence; installed settings alone do not prove input dispatch.

WezTerm launches `wezterm/herdr/attach.sh` inside the configured WSL domain.
Herdr must be installed inside Linux first; see `BOM.md` for the manual prerequisite and drift check.
Closing the GUI detaches its client; the server keeps its work.
Set `WEZTERM_FRONTEND=tmux|native` for an explicit backup, or put the selected word in `%USERPROFILE%\.config\wezterm\frontend`.
The old `native` marker still works when no selector file is present.
Restart WezTerm after switching; do not stop a server that holds work.
The Windows installer links the primary checkout, so the backend becomes available when the source reaches local `main`.

Windows Terminal's font installs per-user (HKCU Fonts registry and files under `%LOCALAPPDATA%\Microsoft\Windows\Fonts`), without machine-wide elevation.

In Windows Terminal, use `tmux new-session -A -s main` for persistent sessions. Closing Terminal disconnects; WSL shutdown/reboot ends the processes. Standard tmux navigation remains available, with cwd-aware splits; `tmux select-layout tiled` arranges panes, and zoxide's `z`/`zi` handle directory discovery. Terminal-level shortcut parity with Mac iTerm2 is applied; remaining gaps are in `PARITY.md`.

`bootstrap-clone <program> [arguments...]` leases another worktree through treehouse and starts exact argv in a new tmux pane.
Outside a Git repository, clone and fan-out launch fresh programs in the same directory without initializing Git or acquiring a lease.
A Git inspection error or a missing/invalid lease still fails without launching the agent in the source checkout.
Return leases with treehouse when finished.
`bootstrap-notify waiting|done|clear` uses the calling native/tmux target, but does nothing inside Herdr.
Herdr owns attention and notifications; OpenCode resolves that ownership from each TUI session, not the shared service's startup environment.

`--agent-hooks` / `-AgentHooks` opt into merging Claude and Codex notification hooks with backups through `harness/apply.py` (WSL) or `wezterm/install.ps1` (native, reading `harness/managed.json`). Native `install.ps1` writes only `~/.claude/settings.json`; pack profiles (`~/.config/bootstrap/harness.d/`) are a macOS and WSL feature, since packs do not install on native Windows. Other clients can call the common notification helper; client-specific event integration and Windows toasts are not claimed. OMP's missing-only profile defaults are retained. Claude/OpenCode CLI authentication and desktop-to-WSL MCP routing remain separate client setup; bootstrap does not invent credentials or point Windows clients at Linux executables. OpenCode Desktop is excluded from the Windows scope by request; no editor dependency or native OpenCode Desktop installation is required.

## Packs, secrets and Git

Linux packs retain ordered shared drop-ins.
Add `packages.linux` with one Ubuntu apt package per line, and optionally `pack.linux.sh` for Linux actions.
Linux never runs a pack's Mac `pack.sh` or Brewfile.
Shared `.zsh`, secrets templates, MCP overlays and Obsidian assets retain overlay ordering/ownership.
Private skill definitions remain in the pack for approved native consumers; legacy shared skill imports block setup until their readers are migrated and the imports are retired.
Unregistering prunes owned links and preserves sources.

Use `bash ./bootstrap-wsl.sh --add-pack ~/private-pack --order 35` in Linux, or `./bootstrap.ps1 -AddPack C:\Projects\private-pack -Order 35` for a Windows-readable pack. Shared skills are versioned under `~/dotfiles/skills`; pack setup follows the checked-out repo, then skill/MCP sync runs.

`--secrets` creates/appends names in Linux `~/.config/secrets/work.env`, retaining values and enforcing 700/600 modes. Values are never printed. Source secrets only in the process/launcher that needs them, following the pack template. Native apps do not inherit Linux secrets automatically.

Git configuration stays a physical local file with a shared include. Configure native Windows and Linux identities/credentials separately; no identity/signing key is guessed. Git LFS and ShellCheck are in the Linux package base. `--git-hooks` / `-GitHooks` opt into pre-commit installation with working gitleaks. The WSL installer also enables the read-only `dt` report after merges and rebases. Installation failures fail setup.

`bootstrap-wsl.sh` links the shared Git guards (branch, ref, main-checkout and agent-attribution) and the Git hook template into Linux `~/.config/git/` on every setup, independently of `--git-hooks`.
It also links `git tidy` as `~/.local/bin/git-tidy`, as on macOS.
It leaves `init.templateDir` and existing repository hooks for manual reconciliation.
With no existing custom template, select it with `git config --global init.templateDir ~/.config/git/template`; preserve a different template and integrate its hooks after review.
New repositories then inherit every executable stub in `git/template/hooks/`.
For existing repositories, integrate those stubs without overwriting existing hooks, including pre-commit; run each before an existing terminal `exec` or `exit`.
The `gh` guard (`~/.local/bin/gh`) stays an agent step, as on macOS (`BOM.md#git-guards`), because shadowing `gh` changes every call.
Until an agent links it, `gh pr` bodies skip the agent-attribution check and only the harness merge gates stop an agent merge.

### Committing from Windows and WSL

A checkout shared by Windows and WSL also shares its Git hooks, including across linked worktrees. `pre-commit install` records the installing environment's Python path; installing it in one environment does not make the hook portable to the other. For a WSL-installed hook, run commits from WSL with `pre-commit` and the configured hook tools available there. Use the same worktree and staged changes, for example:

```sh
cd /mnt/c/Users/Me/Projects/example-project  # or the path to your worktree
git status
git commit -m "your message"
```

If WSL Git reports `not a git repository` in a linked worktree created by Windows Git, its `.git` file may contain a Windows path.
Translate that path and scope the overrides to each Git command:

```sh
git_meta=$(wslpath -u "$(sed 's/^gitdir: //' .git)")
git --git-dir="$git_meta" --work-tree="$PWD" status
git --git-dir="$git_meta" --work-tree="$PWD" commit -m "your message"
unset git_meta
```

Do not export these overrides into test runners: fixtures that create repositories would operate on the source repository instead.
Run those suites from a worktree created by the Git installation running the tests.

Run the full Python static gate in WSL: native Windows mypy reports missing POSIX APIs in the Mac test harnesses. If a Windows commit fails with `pre-commit not found`, leave the staged changes in place and retry the commit in that worktree from WSL as above. Run `pre-commit install` in WSL to select its interpreter before retrying. Reinstalling changes the hook for all worktrees sharing that hooks directory; preserve any existing hook integrations when doing so. Do not bypass the hook. The Windows runtime gate still runs natively with `pwsh -File wezterm/tests/run.ps1`.

## Obsidian vaults

Windows installs Obsidian and native Git. The Obsidian 1.12.7+ installer is required for its native CLI, along with any higher minimum from shared plugin manifests; incompatible existing installations require explicit updating. Quit Obsidian before applying setup so its process cannot overwrite the native startup registry.

An ordinary host setup reads `%APPDATA%/obsidian/obsidian.json` and updates the shared configuration in each vault marked open for the next normal icon launch. If none is open, it selects the latest registered existing vault; a new workstation gets `%USERPROFILE%/Documents/Obsidian/Main`. The registry keeps other vault entries and settings, with backups.

Use `./bootstrap.ps1 -AddVault 'C:\Notes\My Vault'` in PowerShell to seed/register a different vault and select it for subsequent normal Start menu/taskbar launches. The host converts its path and calls the portable vault engine in WSL. Native vault copies are real files; bootstrap's registry links stay in Linux home. Git for Windows can use the resulting repository.

Bootstrap enables the native CLI, starts Obsidian without launch overrides, waits for `Obsidian.com`, disables Restricted mode, and compares loaded plugin IDs with the copied community-plugin list.
Setup fails if plugins do not load or an overridden config folder ignores `.obsidian`.
It leaves Obsidian open; subsequent normal launches restore the registered startup vault with these settings.
For read-only registration and file checks, run `python -B tools/dt.py` from the primary checkout.
That check does not launch Obsidian or replace setup's runtime verification.
CLI: https://help.obsidian.md/cli
Configuration folders: https://help.obsidian.md/Files+and+folders/Configuration+folder

Explicit add/update/capture/remove use the shared vault engine: missing-only for `-AddVault`, explicit `-Update` to overwrite shared defaults, preserved per-vault Git settings, disabled first-open auto synchronization for existing folders, and disabled push/pull without a remote. `-CaptureVault` writes shared changes back to the winning layer; review its Git diff. `-RemoveVault` unregisters from bootstrap without deleting notes; native Obsidian history remains. A later normal host setup enrolls startup vaults again. Normal application setup updates shared defaults in the startup vaults automatically. Local app/workspace settings remain local. First Windows enrollment pauses inherited Git settings before launch, with prior settings backed up outside the vault; unfinished Git operations block setup. Configure native Git credentials/identity and review the checkout before deliberately re-enabling synchronization.

Per-project agent notes stay on the Windows filesystem: Obsidian can open a `\\wsl$\<distro>\home\<user>\notes` vault, but change watching and file locking over that share are unreliable, so the vault is `%USERPROFILE%\notes`, one folder per repo, registered with `./bootstrap.ps1 -AddVault 'C:\Users\<user>\notes'`.
A WSL agent links that folder from the Windows mount, `ln -s /mnt/c/Users/<user>/notes/<repo> .agent-local/notes`, instead of the `~/notes/<repo>` that `BOM.md#obsidian` describes for Mac and Linux; line endings, permissions and Git behavior follow the `/mnt/c` filesystem, and obsidian-git commits from the native side.
The shared `notes-store-check` helper validates the link before agents use the store: it rejects missing, real, dangling and non-directory links, and WSL targets outside `/mnt/`.
`tests/bootstrap/notes_store_test.py` covers those failures, valid links and quiet/explicit-checkout use; its `/mnt/c` acceptance case runs on WSL and skips on hosts without that mount.
The `wsl` suite runs this shared behavior suite natively on Linux and WSL, and elsewhere in the gate's Ubuntu container (`tests/container/run.sh`).
These checks do not verify native Windows onboarding or real Obsidian indexing, change watching and synchronization for the notes store; `dt` does not check its link.

## Windows-only differences

Obsidian plugin selection: `windows/lib/host.ps1` declares Windows-skipped and Windows-removed plugins; the shared vault engine in `lib/vaults.sh` receives those lists through `BOOTSTRAP_SKIP_PLUGINS` and `BOOTSTRAP_REMOVE_PLUGINS`. Skipped ids remain per-vault; removed ids are pruned from the enabled list by the engine. The engine's default skips only `obsidian-excalidraw-plugin`, so Mac behavior is unchanged. Because the Importer plugin is removed from Windows vaults, its `minAppVersion: 1.13.0` does not raise the compatibility floor; Obsidian 1.12.7+ suffices unless another shared plugin demands more.

WSL zsh does not report its directory to Windows Terminal, so duplicate actions there open in the profile's starting directory.
Agent jump and other pane macros run through the shared tmux bindings.
Distro names with spaces require `--distribution-id` for `wsl.exe` command lines.

## Verification

| Check | Command | What a pass establishes |
|---|---|---|
| Native contracts | `pwsh -File windows/tests/run.ps1` | Real PowerShell, provider fixtures, native app filesystem/config behavior |
| Both Windows frontends | `pwsh -File windows/tests/run.ps1 -AllFrontends` | Native contracts, native WezTerm transport/runtime, real Windows/WSL bridge acceptance, and shared WSL contracts each run once; requires both frontends and the configured WSL tools |
| Linux contracts | `bash wsl/tests/run.sh` | Real disposable homes/Git/worktrees/tmux, shell/profile and vault behavior; package/network fixtures |
| Windows/WSL bridge | `python windows/tests/wsl_bridge.py -v` | Real path conversion, WSL vault copy and native Git interoperability |
| Live builds | `bash wsl/tests/run.sh --acceptance` | Packages present, real C build and tmux |
| Native memory callbacks | `python -m unittest discover -s windows/tests -p '*memory_live.py' -v` | Installed PowerShell cwd-only Unicode loading and a real native Codex SessionStart turn; requires signed-in Codex and trusted hooks |

Native tests require Python 3 and PowerShell 7.3+. Linux tests require Python 3, uv, Git, jq, zsh and tmux. The bridge requires Windows, an initialized distro and Linux jq.
Off Linux, `tests/run.sh` runs the shared Linux suite and the PowerShell contracts (under Linux pwsh) in a throwaway Ubuntu container (`tests/container/run.sh`); Linux pwsh results do not verify Windows behavior.
Native-only tests, `windows/tests/wsl_bridge.py`, `pwsh -File wezterm/tests/run.ps1` and desktop acceptance run by hand on Windows.
None of these checks establishes authenticated agent/Obsidian synchronization or GUI acceptance.

Live acceptance builds in a temporary directory and uses a private tmux socket. Missing prerequisites fail it; they are not skipped or counted as successful builds. See [verification](windows-verification.md) for local results. GitHub release metadata now supplies the OMP asset and SHA-256; full package installation and live workstation builds still need workstation acceptance.

See also: [Mac operations](operations.md), [pack template](../work_template/README.md).

## Remaining rollout work

The implementation has local contract coverage.
A full workstation run still needs successful package/build acceptance and a normal Start menu/taskbar launch check.
Run `pwsh -File ./bootstrap.ps1` with Obsidian closed, then `python -B tools/dt.py` and `bash wsl/tests/run.sh --acceptance` inside WSL.
No manual profile selection or vault copying is part of the intended setup.

`agent-browser` 0.41.0 is verified on Windows and Ubuntu-24.04: the manifest installer verifies the Linux release digest, Chrome for Testing launches after the declared NSS/audio packages are installed, and the local-page live test checks refs and off-list navigation rejection. Run `python3 -B -m unittest discover -s wsl/tests -p agent_browser_live.py` in WSL, or the same command with native Python on Windows. `--headed` also works through WSLg. SSO uses a separate Linux profile with owner sign-in; Windows Chrome authentication is not imported. The native named-profile timeout remains a recorded gap in `PARITY.md`.

Agent authentication, native Git credentials and real remote vault synchronization require the user's accounts. OpenCode Desktop is outside this rollout.
