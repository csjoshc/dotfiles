# Bill of materials

What a machine needs, as facts.
An agent reads this on a new machine or when asked what drifted, checks each line against the machine, and reconciles.
Mac unless a line says Windows.
"Why" notes are the only prose; everything else is a fact to check.

## Prerequisites

- Homebrew at `/opt/homebrew` (Apple Silicon) or `/usr/local`; install from https://brew.sh if missing.
- Homebrew installs bottles and casks without Xcode or Command Line Tools; a formula built from source needs compatible tools.
  macOS requires admin authorization to install or switch Apple developer tools, so prefer bottles when available.
  The OpenCode CLI uses its upstream per-user installer and does not need Xcode or Homebrew.
- Windows uses WezTerm as its terminal; see [Windows](#windows) for the WSL and native host requirements.

## Tools

- `brew bundle --file=Brewfile`. The Brewfile only adds; a cask for an app that was hand-installed may error, which is fine, skip it.
- `mypy` 2.1.0 via `uv tool install mypy==2.1.0`; `~/.local/bin` must be on PATH before enabling the system-language pre-commit hooks.
- Pins and why:
  - `uv` from Homebrew only. A copy from uv's own installer in `~/.local/bin` shadows it and goes stale.
  - OMP `18.12.2` at `~/.local/bin/omp`, from `https://raw.githubusercontent.com/can1357/oh-my-pi/main/scripts/install.sh --binary --ref v18.12.2`. Newer builds changed the profile format.
  - `fzf` 0.48+ (zshrc uses `fzf --zsh`).
- zsh autosuggestions `0.7.1` and syntax highlighting `0.8.0`, downloaded with SHA-256 verification by `bootstrap.sh` to `~/.local/share/dotfiles/zsh-plugins/`.
- Optional reference-workstation CLI tools, not in the Brewfile: install the Homebrew formulae with `brew install actionlint git-filter-repo semgrep trivy grype syft kubernetes-cli helm kind ollama ffmpeg node@20`.
- Rust is installed separately with rustup from https://rustup.rs; select the toolchain required by the machine.

## Apps

| App | How | Note |
|---|---|---|
| iTerm2 | cask `iterm2` | default terminal on Mac |
| WezTerm | cask `wezterm@nightly` | opt-in on Mac, the terminal on Windows; the stable cask is years old |
| Warp | by hand (`brew install --cask warp` or the download) | opt-in on Mac; `bootstrap.sh` configures it when `/Applications/Warp.app` exists |
| Wave | by hand (`brew install --cask wave`, pinned 0.14.5) | opt-in on Mac and Windows; `bootstrap.sh` runs `wave/install.sh` when `/Applications/Wave.app` exists |
| Obsidian | cask `obsidian` | |
| VS Code | cask `visual-studio-code` | |
| OpenCode desktop | cask `opencode-desktop` | CLI: `curl -fsSL https://opencode.ai/v2/install | bash`; installs a prebuilt binary to `~/.opencode/bin` |
| Fonts | cask `font-jetbrains-mono-nerd-font` | terminals and editors assume `JetBrainsMonoNF`; Windows install details are owned by `windows/lib/fonts.ps1` |

## Windows

- WSL2 with an initialized Ubuntu-24.04 distro; `bootstrap.ps1` configures its Linux environment and native host.
- PowerShell 7.3+.
- WezTerm via `winget install wezterm` or the nightly from https://wezfurlong.org/wezterm/install/windows.html; Windows uses WezTerm as its terminal.
- Native host apps are declared in `windows/packages.json` and installed by `bootstrap.ps1`.
- JetBrainsMono Nerd Font is installed per-user; `windows/lib/fonts.ps1` owns its version, files and registration details.
- Obsidian vault settings are authored in `obsidian/` and shared through `lib/vaults.sh`; first Windows enrollment pauses Git automation before launch.

Optional reference-workstation apps, not in the Brewfile: `brew install --cask docker-desktop cursor postman google-chrome slack figma github claude iina licecap`.
These extras are not installed by `brew bundle`; install only the apps needed on the machine.

Antigravity is retired; do not install it or create its profiles.

## Links

Source in this repo, destination on the machine. A destination that exists and is not this link: ask, then move it aside as `*.pre-bootstrap.<stamp>`.
The links point into the primary checkout: `~/dotfiles` on macOS/Linux, or `%USERPROFILE%\dotfiles` on Windows.
When Windows invokes WSL setup, WSL maintains `~/dotfiles` as a relative alias to that same Windows checkout so shell and skill references resolve through one source.
Keep the primary checkout on the default branch and work on branches in `.worktrees/<slug>/` (gitignored).
Never run `bootstrap.sh` or `bootstrap.ps1` for real from a worktree: they would relink config into the worktree.
Link targets are relative to each destination where the platform supports it.
No old `~/bootstrap` alias is created; `bootstrap.sh --fix-links` migrates existing managed links from `~/bootstrap`.

| Source | Destination | Created by |
|---|---|---|
| `git/guard/protect-branches.sh` | Windows: `%USERPROFILE%\.config\git\protect-branches` | `bootstrap.ps1` |
| `zsh/zshrc` | `~/.zshrc` | `bootstrap.sh` |
| `zsh/starship.toml` | `~/.config/starship.toml` | `bootstrap.sh` |
| `git/ignore` | `~/.config/git/ignore` | `bootstrap.sh` |
| `git/gh-guard.sh` | `~/.local/bin/gh` | agent |
| `git/guard/protect-branches.sh` | `~/.config/git/protect-branches` | `bootstrap.sh` |
| `git/guard/protect-refs.sh` | `~/.config/git/protect-refs` | `bootstrap.sh` |
| `git/guard/warn-leave-main.sh` | `~/.config/git/warn-leave-main` | `bootstrap.sh` |
| `git/template` | `~/.config/git/template` | `bootstrap.sh` |
| `git/tidy.sh` | `~/.local/bin/git-tidy` (run as `git tidy`) | `bootstrap.sh` |
| `nvim` | `~/.config/nvim` | `bootstrap.sh` |
| `wezterm/wezterm.lua` | `~/.config/wezterm/wezterm.lua` | `bootstrap.sh` |
| `wezterm/lib` | `~/.config/wezterm/lib` | `bootstrap.sh` |
| `wezterm/notify.sh` | `~/.local/bin/wezterm-notify` | `bootstrap.sh` |
| `wezterm/codex-notify.sh` | `~/.local/bin/wezterm-notify-codex` | `bootstrap.sh` |
| `wezterm/opencode/wezterm-notify.js` | `~/.config/opencode/plugins/wezterm-notify.js` | `bootstrap.sh` |
| `claude/themes/claude-orange.json` | `~/.claude/themes/claude-orange.json` | `bootstrap.sh` |
| `agents/memory-context.sh` | `~/.local/bin/agent-memory-context` | `bootstrap.sh` |
| `agents/AGENTS.md` | `~/AGENTS.md` (the one global agent memory file; the memory skill edits it through this link) | `bootstrap.sh` |
| `~/AGENTS.md` | `~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md`, `~/.gemini/GEMINI.md` | `bootstrap.sh` |

Not links, on purpose:

- `~/.claude/CLAUDE.md` holds one line, `@~/AGENTS.md`. Never create `CLAUDE.local.md`; it stops Claude Code reading `AGENTS.md`.
- `~/.gitconfig` is a real file. It includes `git/gitconfig` and holds machine parts: the real `gh` binary, not the guard wrapper, as credential helper by absolute path (GUI apps lack Homebrew on PATH), SSH signing only when `~/.ssh/id_ed25519.pub` exists (gpgsign with no key fails every commit).
- Signing defaults precede the `git/gitconfig` include so local per-account settings can disable signing.
- `~/.gitconfig.local` holds name, email and per-account `includeIf`; template in `git/gitconfig.local.example`. Without it commits fail loudly (`useConfigOnly`), which is intended.
- `~/.zshrc.d/*.zsh` is the local overlay: work tools, proxies, accounts. Never in this repo.
- Windows: `wezterm/install.ps1` junctions `wezterm/` to `%USERPROFILE%\.config\wezterm`; it also finds WinGet's App Execution Alias when WindowsApps is absent from `PATH`.
- Native PowerShell: the agent adds `agent-memory-context` to the existing all-hosts profile, invoking `agents/memory-context.sh` from the primary checkout through Git Bash.
  The profile also adds `%USERPROFILE%\.local\bin` to its process PATH when missing, so shells launched by an existing app can find the installed tools.
  Claude and Codex SessionStart callbacks invoke that function; reconcile Codex trust through `/hooks` before claiming it runs.
- WSL (`Ubuntu-24.04`): `~/.zshrc.d/50-wezterm.zsh` -> `<checkout>/wezterm/wsl.zsh` and `~/.local/bin/wezterm-notify` -> `<checkout>/wezterm/notify.sh`, using the `/mnt/<drive>` path of the Windows checkout.
- WSL Linux Git tools: `delta` and `difft` are installed by `bootstrap-wsl.sh` from the release manifest in `wsl/packages.tsv`.

## Git guards

- `bootstrap.sh` creates the four `~/.config/git/` guard links above (no flag needed).
  The agent reconciles the parts that need judgment: the `gh` guard link, `init.templateDir` and each repo's stubs.
- `bootstrap.ps1` links the same branch guard into `%USERPROFILE%\.config\git\protect-branches` so Git for Windows hooks used by Codex resolve the canonical guard; WSL terminals use the `bootstrap.sh` link under Linux `~/.config/git/`.
- Clean install, in order: run `bootstrap.sh` for the links, set `init.templateDir`, then add the per-repo stubs through `/onboard` step 0g.
- `~/.local/bin/gh` resolves before the real `gh` in each harness's shell environment.
  Recognized merge, auto-merge and approval commands require terminal input and output plus typed confirmation.
- `init.templateDir` points at `~/.config/git/template`; preserve a different existing template and integrate the guard only after approval.
- New repositories inherit every executable stub in `git/template/hooks/` from the template.
  Existing repositories need them in their effective hooks directory, resolving `core.hooksPath` and worktrees first; `/onboard` step 0g installs them per repo, and `/sync hooks` covers the single `~/dotfiles` repository.
  Preserve existing hooks, including pre-commit; integrate the guard before any existing terminal `exec` or `exit`, with approval.
  Missing shared guard code blocks pushes rather than silently allowing them.
- The pre-push guard blocks updates and deletions of `main`, `master` and `dev`.
- The `reference-transaction` stub (same install rules as `pre-push`) runs `protect-refs` on every local ref update.
  A local `main`, `master` or `dev` may only move to a commit its remote-tracking ref already has, or delete nothing.
  Local merges, commits, `update-ref` and `branch -f` onto it fail; a pull after a reviewed merge passes.
  A repo with no remote-tracking ref for the branch passes.
  There are no exceptions: `~/dotfiles` is guarded like any other repository.
  A missing guard blocks only protected-branch updates, not every ref update.
  Setting `core.hooksPath` skips it; `merge-gate` blocks that in agent tool calls, but your own terminal or deleting the hook still bypasses it.
- The `post-checkout` stub (same install rules as `pre-push`) runs `warn-leave-main` after each branch checkout.
  It warns on stderr when a repo's primary checkout ends up off `main` (or `master`), since every session there shares it.
  It cannot block, and it is silent in linked worktrees, during a rebase or bisect, and when its guard is missing.
- Native agent registration is reconciled through `/sync hooks` in `~/dotfiles`; hook implementations live under `skills/hooks/`.
  Terminal prompts and local hooks prevent accidents; they do not authenticate a human or replace server-side protections.
- Reconcile with the settings-migration procedure before changing local files.
  Do not install from an unmerged worktree or change GitHub rulesets as part of setup.

## macOS defaults

Global domain, all `-bool false`: `ApplePressAndHoldEnabled`, `NSAutomaticQuoteSubstitutionEnabled`, `NSAutomaticDashSubstitutionEnabled`, `NSAutomaticPeriodSubstitutionEnabled`, `NSAutomaticCapitalizationEnabled`, `NSAutomaticSpellingCorrectionEnabled`.
Why: smart substitutions mangle pasted code; press-and-hold swallows held j/k in vim and TUIs.
Apps read these at launch; press-and-hold needs a logout.

## iTerm2

- Run `iterm2/install.sh` once, and again after editing anything in `iterm2/`. It writes the Dynamic Profile, the app prefs in `PREFERENCES`, and the AutoLaunch daemon snapshot. `--check` reports drift.
- The Python runtime is a one-time click: Scripts > Manage > Install Python Runtime. The daemon (agent status, clone, fan-out, jump, help) does nothing until then.
- Footguns: `iterm2/README.md`.

## WezTerm

- Config is linked, so edits are live; WezTerm reloads on save.
- `~/.config/wezterm/local.lua` is the per-machine override and must `return function(config) ... end`.
- The tab bar layout was checked on nightly `20261010-083911-e2a98e1b`; after an upgrade look at the tab bar once.
- `~/.wezterm.lua` or `WEZTERM_CONFIG_FILE` shadows the linked config; neither should exist.
- Windows opens `Ubuntu-24.04` WSL login zsh (`WEZTERM_WSL_DISTRO` overrides); PowerShell stays in the launch menu.
  WSL needs zsh, Python 3 and a `~/.zshrc` that sources `~/.zshrc.d/*.zsh`.
- Windows uses Alt where the Mac uses Cmd, leaving Ctrl to the shell; `Alt+/` lists the map.
- Agent CLIs (Claude via `https://claude.ai/install.sh`, OMP, OpenCode, Codex, gh) install inside WSL; a Windows install does not put them on the Linux PATH.
- Footguns: `wezterm/docs/api-gotchas.md`.

## Wave on Mac (opt-in)

- Official cask `wave` 0.14.5; `wave/install.sh` refuses any other version and never launches Wave or changes the default terminal.
- It owns keys in `~/.config/waveterm/settings.json` and `termthemes.json` (Catppuccin Mocha, JetBrainsMono Nerd Font 14, 20,000 lines, Option as Meta) and links `~/.local/bin/wave-launch`, which sets `WAVETERM_NOPING=1` for the Wave process.
- Local shells ignore connection init scripts, so `zsh/zshrc` sources `wave/local.zsh` inside a Wave block; the shared `wezterm-notify` routes registered Wave shells to a block badge.
- `wave shell`, `wave status`, `wave export` and the clone/fan-out refusal behave as on Windows; `wave/README.md` owns commands and acceptance steps.

## Wave (opt-in Windows trial)

- Official `CommandLine.Wave` 0.14.5, installed only by `wave/install.ps1`; never a mandatory Windows package.
- Native `wsl://Ubuntu-24.04` connection with shared Linux zsh startup, Catppuccin Mocha, JetBrainsMono Nerd Font 14, and 20,000 retained lines.
- The installer deploys committed runtime snapshots under `%USERPROFILE%/.local/share/dotfiles/wave/<commit>/`, preserving unrelated configuration keys and checking WSL access.
- Launch through `%LOCALAPPDATA%/dotfiles/wave/launch.ps1` to set `WAVETERM_NOPING=1`; `telemetry:enabled=false` also disables usage telemetry.
- Select the Dotfiles WSL widget manually on first launch; no default terminal change or account requirement.
- Native clone/fan-out are refused because upstream `wsh run` inherits source identity/authentication variables; supported shell, status, export commands and acceptance steps are in `wave/README.md`.

## Warp

- `warp/install.sh` writes `~/.warp/themes/bootstrap.yaml` and sets only the keys in `warp/lib/warp_config.py`: `SETTINGS` in `~/.warp/settings.toml`, `BINDINGS` and `UNBIND` in `~/.warp/keybindings.yaml`. Everything else in those files is yours. `--check` reports drift; a managed key changed in Warp's Settings is drift.
- Settings and the theme apply live; quit and reopen Warp after an install that changes the key bindings.
- Python 3.11+ (`tomllib`) as `python3`; Homebrew's comes with the Brewfile.
- Footguns: `warp/README.md`.

## Agent status and hooks

- `wezterm-notify waiting|error|done` flags the calling pane in either terminal (tint, tab color, badge, notification): orange needs input, red failed, green finished.
- Claude Code needs three hooks in `~/.claude/settings.json`: `Notification` runs `wezterm-notify waiting`, `StopFailure` runs `wezterm-notify error`, `Stop` runs `wezterm-notify done`. `wezterm/agent-hooks.sh` adds them without touching anything else.
- Codex: `notify` in `~/.codex/config.toml` runs `~/.local/bin/wezterm-notify-codex` (done only; Codex has no approval or failure event). An existing `notify` command keeps working chained after `--then`; the header of `wezterm/codex-notify.sh` shows both forms. Ask before replacing a `notify` that is already set.
- opencode loads the plugin from the link above once at service start: `opencode service restart` after linking.
- Which agent raises which flag, per terminal: the matrix in `PARITY.md`.
- OMP `~/.omp/agent/config.yml`, set only when missing, existing values win: `modelRoles.default` `anthropic/claude-sonnet-5-5` (needs the Anthropic `/login`), `defaultThinkingLevel` `high`, `tools.approvalMode` `yolo`, `startup.quiet` `true`.
  - Lean tool set, same rule, via `omp config set <key> false`: `todo.enabled`, `plan.enabled`, `goal.enabled`, `astEdit.enabled`, `debug.enabled`, `launch.enabled`, `archive.enabled`, `lsp.enabled`, `browser.enabled` (OMP's Puppeteer tool; `agent-browser` replaces it), and `task.maxRecursionDepth` `0` (no subagents).
    Measured on the gateway profile with `tools/harness_probe.py`: about 15% fewer first-turn tokens (1.6k, excluding `~/AGENTS.md`), and the three-task eval still passed.
    `grep`, `glob`, `fetch`, `web_search`, `ask` and skills stay on; `--no-skills --tools read,bash,edit,write` is the per-session leaner variant (about 27% fewer).
  - Wrapper profiles are separate rows: `~/.gateway-omp` carries the same keys (about 15% fewer first-turn tokens, three-task eval 3/3), set with `PI_CODING_AGENT_DIR=~/.gateway-omp omp config set`.
    Dropping the `chrome-devtools` MCP entry and `browser.enabled` cut its first turn from 10.7k to 9.4k tokens (about 12%).
  - `wsl/omp/omp-defaults.sh` does not apply them; reconcile the Ubuntu side by hand.

## VS Code

- Install every id in `vscode/extensions.txt`; never remove one.
- `c3ai.c3-ai-dx-v8` is not on the Marketplace; manual install.
- `vscode/settings.json` and `keybindings.json` are copied into `~/Library/Application Support/Code/User/` only when missing; an existing file is the user's.

## Obsidian

`obsidian/` holds only authored config; plugin code and the theme are installed by Obsidian itself.

Seeding a vault:

1. Copy into `<vault>/.obsidian/`, filling only what is missing: `appearance.json`, `core-plugins.json`, `community-plugins.json`, `snippets/*.css`, `plugins/<id>/data.json`. A private repo's `obsidian/` overlays the same paths.
2. Copy `obsidian/vault.gitignore` to `<vault>/.gitignore` (append missing lines if one exists) and `git init` if the vault is not a repo.
3. Open the vault once. Settings > Appearance: install theme `AnuPpuccin` and pick it. Settings > Community plugins: Obsidian installs every id in `community-plugins.json` when asked; `obsidian-excalidraw-plugin` is per vault and not listed.
4. In `plugins/obsidian-git/data.json`, leave auto-sync off in a vault that already has files, and `disablePush: true` until the vault has a remote.

Register and seed a Mac vault with `./bootstrap.sh --add-vault <vault-path>`.
It fills missing settings and preserves differing files; `--update` explicitly refreshes shared settings.
Use `--capture-vault <vault-path>` to copy reviewed vault changes back into `obsidian/`, and `--remove-vault <vault-path>` to unregister without deleting the vault.
`./bootstrap.sh --status` reports registered vault drift and missing shared settings.

Rules:

- Files are copied, not linked: a vault must hold real files to work on mobile.
- Vault-local, never seeded or copied back: `app.json`, `workspace*`, `bookmarks`, and the obsidian-git sync keys listed by `GIT_SYNC_KEYS` in `lib/vaults.sh`.
- Pulling a change back from a vault means copying the edited `data.json` or snippet into `obsidian/` and reviewing the diff.
- `snippets/AnuPpuccin-extended-colorschemes.css` is from the AnuPpuccin repo; snippets have no in-app install, so it stays tracked.

## Agents and skills

- `~/dotfiles/skills` is the shared skills tree tracked in this repo.
  Native consumers use per-skill links; private definitions stay in their owning packs and approved native roots.
  Skills and terminal config use the same branch and PR workflow; there is no separate skills checkout to update.
- After skills and private config are in place, reconcile skill links and native MCP bindings using `docs/operations.md#secrets`.
  Bootstrap does not run the legacy MCP generator; do not overwrite scoped native entries with a bulk sync.
- opencode `2.2.3` or newer (`brew upgrade opencode-v2`); `~/.config/opencode/opencode.json` uses native V2 shapes, and a V1 `provider`/`agent`/`tools` entry is converted only when it has a V2 equivalent:
  - `mcp.servers.<name>` with `disabled`, never `mcp.<name>` with `enabled`. `opencode mcp list --print-logs` must show the servers and no warnings.
  - Top-level `permissions` rules, in this order, existing rules kept: `external_directory * ask` (V2 allows it by default), the `~/dotfiles/skills/*` `external_directory` and `read` allows, `shell git push * deny` (a deny that saved approvals cannot override), then one `deny` per MCP tool glob that is off by default.
  - No `agent.build` block restating V2's allow-all base policy, and no `tool_output` or `compaction` overrides: no eval backs them (arXiv 2602.11988: extra context files raised cost over 20% without raising success).
  - Tool-managed `provider.ollama` stays in V1 shape; V2 does not accept mixed shapes inside one provider entry.
  - Windows: the same file on the Ubuntu side, or a named gap in `PARITY.md`.
- Ask the agent to run `/sync hooks` to reconcile Git guards and native hooks for installed harnesses; the Python sync commands do not install hooks.
- Browser automation is the `agent-browser` CLI (Brewfile; `wsl/packages.tsv` on Linux), driven through the `browser` skill; no browser MCP server in any coding harness.
  It uses the installed Chrome; run `agent-browser install` only where Chrome is absent. `agent-browser doctor --offline --quick` checks the install.
  opencode gained nothing measurable (`tools/harness_probe.py`: 16.3k to 16.2k first-turn tokens) because its MCP tools were already denied and routed through Code Mode; the win there is no Node MCP process or spare Chrome per session. Harnesses that load MCP schemas directly drop ~17k tokens per turn.
  Claude Desktop has no shell, so it alone binds `agent-browser mcp --tools core`.
  Windows native shells: install the official `agent-browser-win32-x64.exe` release asset as `%USERPROFILE%\.local\bin\agent-browser.exe`, verify its GitHub release SHA-256, and add that directory to user PATH.
  WSL: run `agent-browser install` for Chrome for Testing; its NSS and audio dependencies are in `wsl/packages.apt`. Verify an actual `open` and `snapshot -i`; the quick doctor can miss missing shared libraries.
  WSLg supports `--headed`. The SSO path is a separate Linux profile, `--headed --profile <private-linux-directory>`, signed in by the owner when needed; it does not inherit Windows Chrome authentication.
  Native Windows public-page automation is verified. Named Windows profile copying timed out on 0.41.0, so Windows SSO reuse remains unverified (see `PARITY.md`); do not export cookies or open a remote-debugging port as an automatic fallback.
- `gh` has two accounts on the reference machine; details in `~/.agent-local/memory.md`, never here.

## Secrets

- Secret names live in templates: the tracked base declares none. A registered pack declares its work or personal names through a `~/.config/secrets/templates.d/NN-<pack>-<file>.example` overlay; without one, `--secrets` prints `skip` for that store and stays silent.
  Values in the corresponding `~/.config/secrets/{work,personal}.env` files (dir 700, files 600).
  Never print a value.
- MCP server list in `~/.secrets/mcp.json`, private drop-ins in `~/.secrets/mcp.d/*.json`; template at `~/dotfiles/skills/sync/references/mcp.example.json`.
  Servers using `${VAR}` references must declare `credentialSource: "work"` or `"personal"`.
- Consumers, including existing GUI MCP bridges, load only named variables via `~/dotfiles/skills/shared/credential_exec.py`; do not source either file into the global shell.
  There is no personal-to-work fallback, and existing Codex policy is unchanged.

## Private config

Employer or personal setup lives in a separate private repo with its own `BOM.md`.
Read it after this one; it may add Brewfile lines, links, Obsidian overlays and secret names.
Today that is the "pack" registered in `~/.config/bootstrap/packs.d/`.

## Deliberately not here

- No `cc`/`co` aliases that skip permission prompts.
- No Homebrew cleanup or zap: this repo only adds.
- No tracking of iTerm2's plist, OMP sessions or window state.
