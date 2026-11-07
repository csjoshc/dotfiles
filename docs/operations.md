# Bootstrap operations guide

**Summary:** This guide covers bootstrap procedures and the reasons behind them; facts about what a machine needs live in their owners.
`BOM.md` owns what is installed and linked, `PARITY.md` owns terminal behavior and gaps, `harness/managed.json` owns agent config keys, and each component README owns its footguns.
Bootstrap does not overwrite existing VS Code settings; use the agent-assisted settings migration below when those need updating.

## Setup

```sh
./bootstrap.sh --dry-run   # show what would change
./bootstrap.sh
```

Apps, casks and pins: `BOM.md#tools` and `BOM.md#apps`.
Bootstrap passes `--no-upgrade` to `brew bundle` to avoid requested upgrades; Homebrew may still upgrade dependencies needed for an installation.
An existing WezTerm app is left alone; upgrade it deliberately with `brew upgrade --cask wezterm@nightly --greedy-latest`.
A bundle failure, including a conflict with a hand-installed app, lets the remaining setup continue but marks the run incomplete and exits nonzero.
Resolve the reported failures before rerunning; bootstrap does not assume every failure is an app conflict.
First launch may need right-click > Open.
Existing files are moved to `*.pre-bootstrap.<timestamp>`, never deleted.

Node versions come from mise; choose a default with `mise use --global --pin node@<version>`, or run `mise install` in a project that declares its versions.
The shell also reads `.nvmrc` and `.node-version` through mise, without loading nvm; Python environments stay with uv.

The shared skills source lives under `skills/` in this repository.
Clone and update `~/dotfiles` through its normal Git workflow; bootstrap does not clone or pull a separate skills checkout.

Obsidian vaults: `BOM.md#obsidian` on Mac, `docs/windows.md#obsidian-vaults` on Windows; both go through `lib/vaults.sh`.
Per-project agent notes: one vault at `~/notes`, one folder per repo (`~/notes/<repo>`), reached from the checkout through a symlink; layout and link rule in `BOM.md#obsidian`, creation in `skills/onboard/SKILL.md` step 0h.

## After a pull (dt)

Run `dt` after `git pull` in macOS or WSL.
In native Windows PowerShell, run `python -B tools/dt.py` from the primary checkout.
Pass `--json` for machine-readable output.
It lists each component as `ok`, `changed`, `unknown`, `drift`, `pending-activation` or `skip`, with the reason and how the change becomes live.
`dt up [<id>...]` applies what changed and records it in `~/.local/state/dotfiles/applied.json` only after the component's own check passes.
Restarting a live service is never automatic: `up` leaves it `pending-activation` with a hint, and `dt up --activate <id>` records that you did it.
A component with `risk: ask` needs explicit `--yes <id>`.
`dt lint` fails when a tracked file belongs to no component, which is how a new directory cannot go unnoticed.
The manifest is `components.json`; one component is one set of owned paths plus the check, apply and activation for them.
`vscode` and `obsidian` are notify-only: a change shows up as `pending-activation` with the migration hint, and `dt` writes nothing there.
Windows and WSL each use a ledger under their own home.
A missing ledger shows the components as `unknown`.
The native Windows planner checks host and WSL setup and can apply WezTerm configuration.
Use WSL `dt` for Linux runtime and agent configuration.
The `harness` (Mac) and `wsl-harness` components check managed registrations and defaults through `harness/apply.py --check`.
These checks do not launch agents or verify effective execution.
On drift, use `dt up harness` or `dt up wsl-harness`; `harness/apply.py` remains the only writer of managed registrations.
The `herdr-reviewr` component (Mac) is report only: it skips a machine without the reviewr plugin and prints the pinned reinstall command for an off-pin one, which `dt up` never runs because it is a networked third-party build.
Claude and OMP include pack-declared profiles; select an OMP profile with `OMP_PROFILE` or `omp --profile <name>`.
See [OMP profiles](#omp-profiles) for supported directories and profile selection.
Run `python3 -B ~/dotfiles/harness/<harness>_probe.py` separately for isolated CLI runtime evidence, where `<harness>` is `codex`, `claude`, `omp` or `opencode`.
It uses the installed CLI, a local scripted model, a disposable Git repository and a fresh profile containing only managed guards.
The probe excludes inherited credentials, user hooks, extensions, MCP servers, named-profile settings and remote or custom config sources.
It checks an allowed shell command and separate merge-gate and cc-safety-net denials.
This proves isolated CLI routing; it does not verify the effective user profile, Codex hook trust, system policy, model credentials or executable health during status.
Codex trust is granted only inside the disposable probe profile; use `/hooks` in the real Codex profile to review its trust.
These checks cover CLI shell tools, not Desktop, nested code-mode calls, MCP tools or Devin.
Native Windows guard integrations remain unsupported; use WSL agents and run `dt` there.
The Windows host adapter runs the WSL `dt` planner and native owner checks; it never calls setup scripts.
Its component permits 120 seconds for the nested checks; `DT_CHECK_TIMEOUT` overrides component timeouts.
Run apply operations from the primary checkout.
A moved or recloned checkout needs `dt up --adopt-repo` once.
`./bootstrap.sh --git-hooks` and `./bootstrap-wsl.sh --git-hooks` opt into a read-only `post-merge` and `post-rewrite` report.
Run Git in the environment that installed the shared checkout's pre-commit hook.
`dt` preserves the non-failing `secrets:` advice for missing or empty declared names; no values are printed.
Status reads literal assignments without sourcing env files; shell expressions are reported as unverified.
Bootstrap status flags are retired on all platforms; use `dt` or `python -B tools/dt.py`.

## OMP profiles

OMP is the app name used throughout this repository; its executable is `omp`.
The default profile lives in `~/.omp/agent`; named profiles live in `~/.omp/profiles/<name>/agent`.
Select a named profile with `OMP_PROFILE=<name>` or `omp --profile <name>`.
An empty `OMP_PROFILE` or the value `default` selects the default profile; the CLI flag takes precedence.

The harness supports only this directory layout and `OMP_PROFILE`; custom config-root and agent-directory overrides and legacy profile selectors are unsupported.
Remove old overrides from shell configuration, `.env` files and pack launchers before using this setup, and move custom OMP profiles into the standard layout.
Update pack declarations in `harness/profiles.json` to those standard profile paths.
Defaults are applied only to `~/.omp/agent`, even when setup runs from a named session; named and pack-owned profiles keep their own settings.
Isolated probes use a temporary `HOME` with the same directory layout.

## Terminals

iTerm2 is the default Mac terminal; setup, the Python runtime click and drift checks are in `BOM.md#iterm2`, footguns in `iterm2/README.md`.
Rerun `iterm2/install.sh` after editing anything in `iterm2/`; it swaps the running daemon snapshot itself.
Profile values, dimming amounts and the RPC-backed keys are rows in `PARITY.md`.

WezTerm config is linked even when WezTerm is not installed (`BOM.md#links`), so editing a repo file edits the live config.
`wezterm/wezterm.lua` is a thin entry point; the config lives in `wezterm/lib/`, one module per concern, and `PARITY.md` names the module behind each behavior.
WezTerm watches the module files, so editing one reloads the config.
Read `wezterm/docs/api-gotchas.md` before changing `lib/`.

This experimental branch defaults to Herdr on Mac and Windows; the Windows server runs in WSL.
Closing a window detaches its client without stopping the Herdr server.
Explicit tmux/native backups, backend selection and accepted gaps are in `PARITY.md` and `BOM.md#wezterm`.
Herdr config reloads refresh the generated palette without starting an absent server.
Do not run a separate Herdr agent-hook installer; the existing managed notification hooks yield to Herdr.
The native fallback uses `session.lua` and, on Mac, a WezTerm mux server.
Its pane and server constraints are in `wezterm/docs/api-gotchas.md`; do not restart a server while it holds work.

Warp is opt-in; what the installer owns and when changes apply is in `BOM.md#warp`, footguns and workflow limits in `warp/README.md`, and every missing behavior in `PARITY.md#gaps`.

## Shortcuts

The generated `docs/terminal-bindings.md` covers iTerm2, WezTerm and Warp; its Windows Terminal column shows upstream defaults, not this repo's configured bindings.
For Windows Terminal's managed bindings, see `windows/terminal.json` and `docs/windows.md#terminal-and-development-workflow`.
`Cmd+/` (`Alt+/` on Windows) opens each terminal's shortcut helper.
Change a shortcut through `PARITY.md` and the native definitions it names, never here.

## Agent notifications

`wezterm-notify waiting|error|done` flags the calling pane; colors and wiring are in `BOM.md#agent-status-and-hooks`, and which agent raises which flag is in `PARITY.md#which-agents-flag`.
The hook keys bootstrap writes are entries in `harness/managed.json`; `python3 harness/apply.py --check claude.notify` shows whether the Claude hooks are in place.
`harness/apply.py` saves a file it changes as `<file>.pre-bootstrap.<timestamp>` first.
Other agents can call `wezterm-notify waiting`, `error` and `done` from their own hooks the same way.

WezTerm's tmux backend routes status through `wsl/notify.sh` and uses OSC 777 for banners.
`PARITY.md` owns status priority, focus clearing and backend differences.
Only the native fallback uses `wezterm/lib/agent_status.lua`: it sends each macOS notification once, while the window is unfocused and the status is under 30 seconds old.
Removing a kind from its `NOTIFY` table mutes that kind in the native fallback, not tmux.

macOS notification permission cannot be scripted, so do it once by hand: allow notifications for WezTerm (System Settings, Notifications), add WezTerm to any active Focus's allowed apps, and promote the provisional grant in Notification Center to get banners.
Why each step is needed: `wezterm/docs/api-gotchas.md#notifications-on-macos`.

### opencode service mode

The plugin `wezterm/opencode/wezterm-notify.js` is linked per `BOM.md#links`; restart the service (`opencode service restart`) after linking or editing it, since the service loads it once.
Sub-agent sessions never flag done, and their prompts flag the pane of the session that started them.
The background service (`opencode serve --service`) is shared by every pane, so its own `WEZTERM_PANE` is stale.
Each TUI sends the service its env when a session starts, so the plugin runs `echo $WEZTERM_PANE` as a shell owned by that session through `opencode api` and flags the pane that comes back.
The lookup happens on every event, so a session resumed in another pane flags the new one.
The plugin also drops the service's stale `WEZTERM_PANE`, so a session that has no env of its own flags nothing instead of the wrong pane.
With `opencode --standalone` the server runs inside the pane, so the plugin uses that pane's `WEZTERM_PANE` directly.
Known limits in service mode:
- Only the opencode TUI sends its env. Sessions from `opencode run`, an IDE or another API client flag nothing.
- The service keeps the env in memory, so after a service restart a pane flags again only once its TUI has reconnected.
- A session that keeps running after its TUI exits flags the pane it had, which may be gone.
- A question or permission prompt only flags when opencode raises a `form.created` or `permission.asked` event, and an interrupted run flags nothing.
- Run `node wezterm/opencode/test.mjs` (also part of `wezterm/tests/run.sh`) for the unit tests; they use a fake opencode, so the end-to-end path needs a manual check.

## Agents

`BOM.md` lists OMP's missing-only defaults; see [OMP profiles](#omp-profiles) for their scope.
OMP runs with `tui.mouse=false`, so WezTerm handles every click in its pane.
A click on a link, path or folder copies it and shows a "Copied link" toast; Cmd+click opens a URL in the browser and a file or folder in VS Code.
Click and drag is WezTerm's native selection, and a double or triple click copies the word or line with a toast.
In an app that captures the mouse, such as Claude Code fullscreen, the app owns click and drag; Cmd is the bypass key, so Cmd+click still reaches WezTerm, and Shift does not bypass.

The OpenCode CLI install and V2 config shape are in `BOM.md#apps` and `BOM.md#agents-and-skills`; the per-user binary means the CLI does not depend on Homebrew's Xcode or Command Line Tools selection.
After linking, bootstrap checks that `opencode` is installed and reminds you to run `opencode service restart` from a fresh shell.
Skill sync manages the `~/dotfiles/skills/*` permission rules and the secret-store read deny; `harness/opencode.py` owns that rule set.
Run `python3 ~/dotfiles/skills/sync/sync.py --audit` to check permissions and links without writing; run it without `--audit` to repair them.
MCP consumers load credentials per `BOM.md#secrets`.

## Tests

Runners and suite order: the Tests section of `AGENTS.md`.
`tests/skills_shared/example_tool_test.py` copies the canonical `~/dotfiles/skills/shared/credential_exec.py` into a synthetic HOME; set `CREDENTIAL_EXEC_HELPER` to an actual helper path when testing a skills worktree.
A missing helper fails the test rather than skipping it.
`wezterm/tests/mutants.sh` checks that the WezTerm tests can fail by breaking one behavior at a time in a temp copy.
The WezTerm suite drives `notify.sh` against real panes in a throwaway mux server, so your running WezTerm is untouched; run it after changing `wezterm.lua` or `notify.sh`.

## WezTerm on Windows

Windows host setup, WSL and both frontends: `docs/windows.md`; host requirements: `BOM.md#windows` and `BOM.md#wezterm`.
The Windows modifier map lives in `wezterm/lib/platform.lua` and the resulting chords in `docs/terminal-bindings.md`; `wezterm/tests/windows_test.lua` loads the config as Windows on a Mac and fails when a Mac shortcut has no Windows counterpart.

Install the frontend alone: clone this repo, then `pwsh -ExecutionPolicy Bypass -File wezterm\install.ps1` (add `-DryRun` to preview, `-Check` for a health report).
It installs WezTerm nightly and Git through winget, makes `%USERPROFILE%\.config\wezterm` a directory junction to `wezterm/` (no developer mode needed; a real directory there is moved aside), and creates an empty `local.lua`.
`install.ps1 -AgentHooks` writes the Windows Claude Code hooks from `harness/managed.json`, and `-Check` reports whether they are in place.

WezTerm uses the shared tmux frontend on Windows, with the tmux server in WSL.
The native fallback uses `idle_windows.lua` and the native WSL bridge status files.
In fallback mode the 30-minute idle window rule counts PowerShell and cmd panes with no child as idle.
See `PARITY.md` for the behavior of each backend and `docs/windows-verification.md` for the Windows gates.

## What is tracked vs. local

Every tracked file and its destination is in `BOM.md#links`; the local-only files (`~/.gitconfig`, `~/.gitconfig.local`, `~/.zshrc.d/*.zsh`) are under "Not links, on purpose" there.
`~/.config/wezterm/local.lua` is in `BOM.md#wezterm` and the secret stores are in `BOM.md#secrets`.
Warp files are shared: the installer owns only the keys in `warp/lib/warp_config.py`, everything else in them is yours.
Facts about this machine (accounts, hosts) go in `~/.agent-local/memory.md`, never in this repo.

`~/.zshrc` sources `~/.zshrc.d/*.zsh` in name order, before the autosuggestion and syntax-highlighting plugins, because highlighting must load last.

## Line endings

`.gitattributes` keeps text LF in the index and checkout, except `.bat` and `.cmd`, which check out as CRLF.
Binary files are detected automatically and are not converted.
`.editorconfig` declares the same editor policy; bootstrap installs `editorconfig.editorconfig` for VS Code.
It sets no indentation, encoding, whitespace trimming, or final-newline rules.
This policy applies to this repo, not every repo on the machine; do not set a global `files.eol` or change global Git conversion settings.
When patching other repositories or local application config, preserve their existing endings and encoding unless the requested migration explicitly changes them.
Never run a repository-wide renormalization as part of an unrelated setup task.
Verify with `python3 -B -I tests/repo/line_endings_test.py`; it exercises Git with both Windows-style and non-converting `core.autocrlf` settings.

## Agent-assisted settings migration

**Entry point:** ask the agent, “Reconcile bootstrap's editor settings and Node runtime on this machine; show conflicting values before changing them.”
This procedure is opt-in, not another bootstrap flag, and is not run automatically by `bootstrap.sh`.
The shell installer remains macOS-only; the manual editor procedure covers macOS, Windows, Linux, and remote editor profiles.

### Before changing any local file

1. Identify the requested application, OS, active profile, and whether the target is local, WSL, SSH, or a container.
   Resolve symlinks and identify their owner; do not write through a managed link into another repository.
2. Read the current file and the relevant tracked defaults.
   Show a key-level proposed change list, not the whole file, and ask about conflicting user choices.
   Do not expose tokens, account details, or other unrelated values.
3. If there is no approved difference, stop without writing or creating a backup.
   Otherwise, make a timestamped sibling backup preserving permissions, and record the original encoding, BOM, line endings, and final-newline state.
4. Re-read before writing and stop if another process changed the file.
   Apply minimal edits with a parser appropriate to the format, such as JSONC rather than plain JSON for VS Code.
   Preserve comments, unrelated keys, and the recorded byte-format properties; never rewrite the whole file through a generic serializer.
5. Validate syntax, compare unrelated parsed values against the backup, and confirm the diff contains only approved changes.
   Recompute the proposed migration to prove a second run would do nothing.
   Report the backup path and any reload required; do not restart applications or restore over concurrent edits without approval.

### VS Code: patch the selected profile

Use **Preferences: Open User Settings (JSON)** to establish the actual file.
These are default-profile locations, not permission to patch every matching file:

| Host | Default settings file |
|---|---|
| macOS | `~/Library/Application Support/Code/User/settings.json` |
| Windows | `%APPDATA%\Code\User\settings.json` |
| Linux | `$XDG_CONFIG_HOME/Code/User/settings.json`, or `~/.config/Code/User/settings.json` when unset |

Named profiles, portable installations, Insiders, and remote settings can use different locations.
Do not copy the macOS path or `terminal.integrated.defaultProfile.osx` into a Windows profile.

Read desired values from `vscode/settings.json`; do not maintain a second defaults table here.
For the toolchain migration, reconcile only these keys:

- `python.defaultInterpreterPath`, `editor.formatOnSave`, `editor.defaultFormatter`, `prettier.requireConfig`, and `telemetry.telemetryLevel`.
- `editor.codeActionsOnSave`: migrate the legacy `source.formatDocument`/`source.fixAll` setup only when approved, while retaining unrelated actions.
  If converting an array to an object, retain each unrelated action as `"explicit"` rather than dropping it.
- Only the `*.md` entry of `workbench.diffEditorAssociations`, preserving other associations.
- Only the `editor.defaultFormatter` field in `[typescript]` and `[typescriptreact]` when it still equals the old `vscode.typescript-language-features` override.
  Remove that approved override so the shared formatter applies; preserve other language-specific settings and ask before changing a different formatter.

Install missing IDs from `vscode/extensions.txt` using `code --install-extension <id>`, adding `--profile <name>` for a named profile.
Check with `code --list-extensions --profile <name>`; omit the profile argument for the default profile.
Do not uninstall unlisted extensions or alter workspace settings, Settings Sync, themes, keybindings, or credentials.
Verify a Markdown diff opens as source and a configured TS/TSX project uses its intended formatter.
For an existing Python workspace, check **Python: Select Interpreter** separately: changing the default does not replace an already-selected interpreter.

### Node: migrate before retiring the old runtime

Before opening a shell with the new startup config, record `node --version`, `npm --version`, and `npm ls --global --depth=0` from the old environment.
Locate active binaries with `command -v node npm` on POSIX shells or `Get-Command node,npm` in PowerShell.
Inspect project version declarations and existing mise tool selections without printing unrelated environment or registry credentials.
Preserve an existing mise selection; ask if it conflicts with the requested migration.

1. Run `mise --version` to confirm installation.
   With the chosen version approved, run `mise use --global --pin node@<version>`; do not substitute the latest release or copy another machine's default blindly.
2. Reinstall required global CLIs at their recorded versions under the selected runtime, using `mise exec node@<version> -- npm install --global <package>@<version>`.
   Test each CLI before removing its old PATH entry; do not copy `node_modules`, authentication files, or private registry configuration.
3. Use the tracked zsh integration on macOS; for a PowerShell profile, evaluate `mise activate pwsh` with the shell syntax shown by `mise activate --help`.
   Patch the actual `$PROFILE` only after approval, preserving its other contents.
   WSL uses its own Linux runtime and shell configuration, not the Windows Node installation.
4. Verify `node --version` and the CLI versions in a fresh shell, then enter and leave a project with a declared Node version and verify selection changes correctly.
   Install missing declared versions with `mise install`; approve trust only after inspecting the project config.
5. Retire the old activation and PATH entries only after verification, and repeat the checks without them.
   Keep old installations until deletion is explicitly approved; they must not remain an active fallback.

For another application's migration, add a concrete subsection naming its config source, permitted fields, conflict rules, and verification steps before applying it.
Do not treat this procedure as permission to merge arbitrary settings.

### Git guards and harness hooks

Read `BOM.md#git-guards` for the shared runtime files and desired links.
Reconcile only the agent-owned parts listed there (the `gh` guard link, `init.templateDir`, the selected repositories' effective hooks for every stub in `git/template/hooks/`) and registrations of `~/dotfiles/skills/hooks/merge-gate.py`.
The `/sync hooks` procedure in `~/dotfiles/skills/shared/HOOK_PRINCIPLES.md` owns harness discovery, registration formats and coverage reporting.
Do not replace `core.hooksPath`, an existing template, another pre-push hook, or unrelated agent settings.
Show the integration needed and ask before changing an existing conflicting value or hook.
Install from the approved checkout after merge, not the feature worktree.

Use local disposable repositories and a stub GitHub CLI to verify blocking without contacting a real remote.
Then confirm registration and a harmless blocked command in a fresh harness session.
Report configuration presence separately from demonstrated enforcement; when verification is deferred, leave that status explicit.
No GitHub ruleset changes or service restarts are part of this migration.

### Command guard

cc-safety-net blocks `rm -rf` on dangerous targets, `git reset --hard`, force pushes, `curl | bash` and reads of secret files, in every agent (`BOM.md#agent-status-and-hooks`).
Native Windows agents get neither this guard nor the merge gate: `wezterm/install.ps1 -AgentHooks` writes only the notify hooks, so run agents inside WSL.
It is static command analysis, not a sandbox: a shell glob such as `cat ~/.ssh/*`, or a path a script builds at runtime, gets past it.
A blocked command tells the agent why; when one blocks real work, add a rule to `agents/cc-safety-net/policy.json` or report it upstream.
Update it deliberately with `npm update -g --prefix ~/.local cc-safety-net`, then run `dt`.
After a Node or prefix move, `python3 harness/apply.py --check` reports the hooks as DRIFT; rerun bootstrap.
Codex runs the new hook only after you trust it once in `/hooks`.

## Global agent memory

`~/AGENTS.md` is the single global instruction file for every coding agent, so every machine runs the same rules and an edit is a commit.
Its links and the harness files that point at it are in `BOM.md#links`.
Edit `~/AGENTS.md` for global rules and the repo root `AGENTS.md` for repo-specific rules.
Skills come from the versioned `skills/` subtree; `skills/sync/sync.py` reconciles native skill links, and skill updates use the same branch and PR as the rest of the repo.

## Secrets

**Summary:** Reconcile one consumer end to end, then repeat for every installed harness.
Use the existing pack layout, native configuration and the smallest necessary runtime adapter; a universal profile compiler is not required.

The ownership model is prose, not a new configuration schema:
- **Pack:** owns private definitions, account choices and setup instructions; the public base never names or fetches it.
- **Definition:** reusable skill, instruction or tool description, separate from authenticated state.
- **Consumer:** the actual harness or tool process, including its native/gateway variant and explicit personal/work context.
- **Binding:** one consumer's permitted tool, account, secret reference and permissions; never infer account ownership from a directory or harness name.

Desired ownership layout, using the existing pack convention:

```text
~/dotfiles/                generic setup and this procedure
~/dotfiles/skills/                  shared definitions; not a work-content import for personal consumers
~/AGENTS.md                 shared instructions
~/.agent-local/memory.md   shared machine facts, not employer facts
<private-pack>/
  BOM.md                    private accounts, consumer bindings and verification steps
  shell/*.zsh               optional runtime launchers; no secret values
  skills/                   private definitions for permitted consumers
  mcp/                      private tool definitions; secret references only
  <private instruction>     employer memory; work consumers only
~/.zshrc.d/                 existing pack-owned shell links
<native consumer config>    targeted references, preserving local settings and authentication
<approved secret store>     credentials outside repositories and instruction files
```

This is the target state, not a claim that installed links or memory imports already satisfy it.
Pack installation leaves private skill definitions in the pack for native reconciliation.
It refuses existing shared imports into that pack; skill sync also refuses external skill definitions in the shared store before changing consumers.
Verify the approved native skill readers, then obtain approval to retire old shared imports and disallowed consumer links before retrying setup or sync.
Keep employer-specific names, endpoints and instructions in the private pack.
Work may reuse non-secret personal definitions, not personal authenticated state by default; Codex is personal-only.
Inspect transitive skill and memory imports, preserve Codex `.system`, and do not clone native OAuth/browser/model-account stores between contexts.

Credential access must work on macOS and Linux under WSL; do not depend on macOS Keychain.
Prefer an existing cross-platform credential manager or native lookup that satisfies that requirement; verify actual storage and access behavior.
Where unavailable, use an explicitly owned private file as a plaintext fallback, not as encryption.
On WSL, use the Linux-side consumer and credential path; do not assume Windows-mounted files enforce Linux ownership or mode checks.
Never export a store globally, print values, copy them into config, or fall back across accounts or to inherited credentials.
Retrieve only the needed credentials for the consumer; a small shared runtime helper earns its place when native support cannot enforce that boundary.
Same-user shell/file access is not isolated by links, environment filtering or this procedure.

### Reconciliation prompt

> Reconcile one named consumer using this contract, its installed documentation and the private pack's BOM.
> Identify its actual launcher, configuration/import roots, account, credential backend and permitted operation without displaying secret values.
> Use an existing deterministic command for a stable operation; otherwise make a targeted agentic edit using the file's native format.
> Show the exact diff and rollback path first; preserve permissions, authentication, comments and unrelated settings.
> Verify one read-only operation through the real consumer, expected account/tool restrictions, and absence of unrelated credential injection.
> Exercise missing credentials in a separate synthetic candidate: fail closed without launching or falling back; never empty the live store.
> Reconcile again to prove no further edits are needed, and check that the existing installer/import path will not undo the fix.
> Record command, outcome and any unproved boundary in the private BOM or local handoff; stop before the next consumer if the slice fails.
> Obtain explicit approval for live edits, model-backed probes, restarts, credential retirement and deletion; only then repeat for the next installed harness.

Do not add a registry, profile language, probe framework or full harness matrix before a concrete repeated runtime need justifies it.
Keep permanent tests for runtime boundaries and actual regressions, not for one-time setup prose.

### Existing file-backed readers

Until individually migrated, existing consumers use `~/dotfiles/skills/shared/credential_exec.py` and the pack's `shell/example.zsh` pattern.
Their stores are `~/.config/secrets/{personal,work}.env` (files 600, directory 700); `./bootstrap.sh --secrets` maintains names and modes without overwriting values.
Existing MCP definitions use `~/.secrets/mcp.json` plus private `mcp.d` drop-ins; reader details remain in `~/dotfiles/skills/sync/MCP.md`.
CLI login state and an MCP's account are independent; verify the consumer's actual identity.
Keep deployed reader paths intact until their replacements pass; keep full bootstrap, pack setup and live sync paused during that migration.
Rotate at the owning store, relaunch only affected consumers with approval, verify them, then obtain approval to revoke the old credential.

## Layers and packs

One `~/dotfiles` repo holds bootstrap and shared skills; registered private packs plug into its setup.
`./bootstrap.sh` runs four phases in order: base (brew, shell, git, terminal), shared skills (use the checked-out `skills/` tree), packs (every registered pack, in `NN` order), then sync (skill links and a missing local MCP definition file).
Native MCP bindings are agent-reconciled using the credential contract above; bootstrap never invokes the legacy MCP generator.
The pack layout, registration, ordering, secret precedence and `SKIP` rules are the contract in `work_template/README.md`.
`~/.zshrc.d` bands: 00-49 are your own machine files, 50-89 are packs, 90+ load last.
`dt` shows the layers and link health, and `--remove-pack <name>` removes a pack's links.

`./bootstrap.sh --git-hooks` runs the full Mac setup and installs this clone's pre-commit, pre-push, post-merge and post-rewrite hooks.
It is not a hook-only command.
The hook definitions live in `.pre-commit-config.yaml`; Windows/WSL installation rules are in `docs/windows.md#committing-from-windows-and-wsl`.

## Deliberately left out

`BOM.md#deliberately-not-here` lists what this repo will not do.
