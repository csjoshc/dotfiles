# Bill of materials

What a machine needs, as facts.
An agent reads this on a new machine or when asked what drifted, checks each line against the machine, and reconciles.
Mac unless a line names another platform.
"Why" notes are the only prose; everything else is a fact to check.

## Drift

`dt` is the read-only report for this machine (native Windows: `python -B utils/tools/dt.py`).
Use `dt up` to apply changes and record them in the machine's ledger.
The bootstrap script runs once, on a new machine; after that `dt setup` reruns the full setup, and `dt guard update`, `dt pack`, `dt repo`, `dt vault` and `dt hooks` are the admin actions.
A full bootstrap run ends with `dt up --record`, which stamps each component whose check passes, so `dt` after setup shows only what still needs work.
States, activation and platform limits: [drift detection](docs/dt.md).

## Prerequisites

- Homebrew at `/opt/homebrew` (Apple Silicon) or `/usr/local`; `bootstrap.sh` runs the installer from https://brew.sh when it is missing (from a terminal; it asks for the admin password).
- `~/.ssh/id_ed25519` signs commits; `bootstrap.sh` creates it on a new Mac (with a passphrase prompt), adds it to the keychain agent and `~/.ssh/allowed_signers`, and prints the `gh ssh-key add` commands to run per account.
- `zsh/zshrc` sets a one-week supply-chain cooldown for new installs: `UV_EXCLUDE_NEWER` and `NPM_CONFIG_MIN_RELEASE_AGE`.
- Homebrew installs bottles and casks without Xcode or Command Line Tools; a formula built from source needs compatible tools.
  macOS requires admin authorization to install or switch Apple developer tools, so prefer bottles when available.
  The OpenCode CLI uses its upstream per-user installer and does not need Xcode or Homebrew.
- Windows prerequisites and frontend: [Windows](#windows).
- Native Ubuntu Server prerequisites and remote sessions: [Pi 400 host](#pi-400-host).

## Tools

- Bootstrap runs `brew bundle --no-upgrade --file=packages/Brewfile`.
  Resolve bundle failures, including conflicts with hand-installed apps; they leave setup incomplete.
  See [bootstrap setup](docs/setup.md) for upgrade behavior.
- `mypy` 2.1.0 via `uv tool install mypy==2.1.0`; `~/.local/bin` must be on PATH before enabling the system-language pre-commit hooks.
- `selene` (Brewfile) supplies post-edit Lua linting on Mac; the pre-commit hook builds its own copy in a managed Rust environment on every platform.
  `lua` (Brewfile) is optional: the post-edit hook and the pre-push syntax check use its `luac` when present and skip it otherwise.
- Tests need a `docker` CLI with a running engine: off Linux, the `wsl` and `windows` suites run in an Ubuntu container (`tests/container/run.sh`), and `tests/run.sh --strict` fails without one.
  On a Mac with no engine, `brew install colima docker` and `colima start`; use Docker Desktop instead where the employer licenses it, never both.
  Neither is in the Brewfile: which engine a machine may run depends on its license.
  In WSL the engine is Docker Desktop's, so the CLI is Desktop's too: PATH holds its shim until Desktop starts, and starting it (WSL integration on for the distro, Desktop's default) writes `/usr/bin/docker` and the socket `/var/run/docker.sock`.
  The shim exits 1 with "could not be found in this WSL 2 distro" while Desktop is off, which is what makes a container suite report `missing: docker` on a machine that has it installed.
- On a Linux host the `windows` suite runs natively, so it needs PowerShell 7 (`pwsh`) on PATH; without it `tests/run.sh --strict` fails with `missing: pwsh`.
- gh-dash (`gh dash`, alias `ghd`) is a gh extension: `bootstrap.sh` runs `gh extension install dlvhdr/gh-dash` once gh is logged in (Homebrew has no formula).
  Check with `gh extension list`; upgrade with `gh extension upgrade dash`.
  `c` on a PR checks it out into `.worktrees/pr-N` of the repo in `repoPaths` (add repos there), because the built-in checkout moves the primary clone off main.
  gh-dash runs `gh pr merge` and `gh pr review --approve` as child processes, which `git/gh-guard.sh` refuses without a terminal, so `m` and `v` are rebound to call the real gh ahead of it on PATH.
  Your keypress is the only approval: `m` always makes a merge commit and keeps the branch, with no prompts, and pauses for Enter only when the merge fails.
  Agents never drive the TUI, and the guard and the gh-gate rulebook still cover their shells.
- Pins and why:
  - `uv` from Homebrew only. A copy from uv's own installer in `~/.local/bin` shadows it and goes stale.
  - `fzf` 0.48+ (zshrc uses `fzf --zsh`).
  - Python 3.11+ (`tomllib`) as `python3` in your shell; Homebrew's comes with the Brewfile.
  - Python 3.12 for tooling that starts outside your shell: `uv python install 3.12` puts `~/.local/bin/python3.12` there (`dt up python-tooling`; `lib/python_runtime.py` is the one place that names it).
    Herdr runs its macros through a login shell, the WezTerm GUI starts with `/usr/bin:/bin`, and agent apps launched from Finder do too, where `python3` is Apple's 3.9; rendered commands name the uv interpreter instead.
    Versioned name only: `python3` stays Homebrew's. In WSL the distro's `/usr/bin/python3` (3.12, `wsl/packages.apt`) plays this role; `dt` checks it the same way and downloads nothing there.
    Left on `python3` on purpose: the tmux configs, since every server that loads them starts from a configured shell (`attach.sh` on Mac and Windows, your login zsh in WSL) and the Mac overlay sources `lib/tmux/base.conf`; and the iTerm2 daemon, which runs on iTerm2's own runtime (a uv venv, 3.12 on 2026-11-08) and spawns its helpers with `sys.executable`.
- Optional reference-workstation CLI tools, not in the Brewfile: install the Homebrew formulae with `brew install actionlint git-filter-repo semgrep trivy grype syft kubernetes-cli helm kind ollama ffmpeg`.
- Node comes from mise, never Homebrew: `mise use -g node@24` sets the global default in `~/.config/mise/config.toml`.
  Projects pin their own with `.nvmrc` or `mise.toml`; npm globals live per Node version, so reinstall them after an upgrade.
- Rust is installed separately with rustup from https://rustup.rs; select the toolchain required by the machine.

## Apps

| App | How | Note |
|---|---|---|
| iTerm2 | cask `iterm2` | default terminal on Mac |
| WezTerm | cask `wezterm@nightly` | opt-in on Mac; see [Windows](#windows) for Windows setup; the stable cask is years old |
| Obsidian | cask `obsidian` | |
| VS Code | cask `visual-studio-code` | |
| Codex CLI | cask `codex` | not `npm i -g @openai/codex`: an npm global lives under one mise Node version |
| OpenCode desktop | cask `opencode-desktop` | CLI: formula `anomalyco/tap/opencode-v2` (binary `opencode`), in the Brewfile. The tap is third-party, and Homebrew refuses to load a formula from a tap it does not trust, so run `brew trust anomalyco/tap` once on a new Mac. A leftover `~/.opencode/bin` from the upstream installer is no longer on PATH and can be deleted |
| Fonts | cask `font-jetbrains-mono-nerd-font` | terminal font names vary by frontend (`PARITY.md`); `windows/lib/fonts.ps1` owns Windows installation |
| Tailscale | cask `tailscale-app` | the tailnet a `qwen-38 connect` endpoint is reached over, and where `tailscale serve` publishes one ([Qwen inference endpoint](#qwen-inference-endpoint)). The pkg asks for an admin password and a System Extension approval, and Homebrew does not put the CLI on `PATH` |

## Qwen inference endpoint

Normal bootstrap installs the small client profile and CLI, but not the model weights.
The Mac and WSL bootstraps link the `qwen-38` inference CLI and reconcile its OpenCode, Codex and OMP profiles.
They also link the opt-in `qwen-40` CLI; it is not configured into any agent client.
`dt setup --local-llm` is the model-host opt-in; on a fresh Mac pass `--local-llm` to the bootstrap script, or use `bootstrap.ps1 -LocalLlm` on Windows.
Mac and non-WSL Linux use llama.cpp; Windows uses pinned native PolyStrata as `qwen-38` and keeps the WSL llama.cpp runtime as `qwen-38-llama`.
Windows setup uses WSL mirrored networking so WSL clients can reach the native loopback server; when `.wslconfig` is absent, setup adds that setting and reports that WSL must restart before it takes effect.
The native runtime lives under `%LOCALAPPDATA%\local-llm\`; it hard-links a verified model when possible and otherwise copies it to Windows storage.
For the Windows procedure, see [PolyStrata setup](docs/windows/polystrata.md).
The WSL fallback installs the pinned llama.cpp CUDA 12.8 release under `~/.local/share/local-llm/llama.cpp/`; its model remains available there for fallback use.
Normal bootstrap starts local inference when the host already has the model files, including when a remote provider is configured.
An explicit `qwen-38 up` starts the local server even if clients are configured for a remote endpoint.
On an inference host, check `tailscale serve status`, then run `qwen-38 up` and `tailscale serve --bg --https=8443 8089` to publish the loopback-only API over private HTTPS to tailnet devices.
Do not replace an existing 8443 Serve mapping; choose a free HTTPS port and configure that same port in the client endpoint.
Before serving, verify the tailnet policy permits only intended clients to reach the inference host on TCP 8443 (or the selected port); a broad allow-all grant also permits access, and an additional narrow grant does not override it.
On each client, run `qwen-38 connect https://<inference-host>.<tailnet>.ts.net:8443`; it saves the endpoint under `~/.config/local-llm/endpoint` and adds remote providers to installed clients.
Run `qwen-38 status` to check the remote endpoint, and `qwen-38 disconnect` to remove the remote providers.
The existing local providers remain available alongside `llamacpp-remote` in OpenCode, `remote-qwen` in Codex, and `llama.cpp-remote` in OMP.
If the remote endpoint is unavailable, clients report an error and do not fall back to the local model.
The selected endpoint is restricted to HTTPS Tailscale hostnames, and the providers send no API key because Tailscale access policy is the network authorization boundary.
Serve runs independently of `qwen-38 stop`; to remove the Qwen mapping, substitute the same port in `tailscale serve --bg --https=<port> 8089 off` after confirming it still points at Qwen.
`qwen-38` only starts and manages the inference server; it never launches an agent or opens a remote development session.
To stop serving the model locally, run `qwen-38 stop` and remove its weights under `~/.local/share/local-llm/`; the client profile remains available for a configured remote endpoint.
`llm/models.json` holds the tiers and pins each file by revision, size and sha256.
`llm/qwen40.json` holds the separate `qwen-40` pins: the OS-Software Heretic-v2 abliterated Qwen4-35B-A3B UD-Q2_K_XL two-shard quant (16.16 GB trunk plus 11.52 GB n-gram shard) and PolyStrata v0.2.20-poly.11.
`qwen-40` serves it on `http://127.0.0.1:8090/v1` with model id `qwen-40` and 131072 context; the trunk experts stay in VRAM and the n-gram shard stays in host RAM.
`qwen-38` keeps port 8089, its model id and its client wiring; only one of the two servers should be up during a benchmark.
A tier names a host kind, the least memory it needs and the `llama-server` flags that place the model; the largest tier the host fits wins, and `qwen-38 plan` says when none does.
- `mac`, 32 GB or more: `-ngl 99` with the Q8_0 MTP head; about 17.8 GB resident, 54-57 tok/s short and about 33 tok/s at 40k tokens of context on an M4 Max.
- `mac`, 24 GB: no MTP head, `--fit on --fit-target 256`.
  Model, 128k q8_0 KV cache and compute buffers come to 15.4 GiB on Metal, inside the roughly 16 GiB working set macOS gives a 24 GB Mac (two thirds of RAM).
  The head would add 1.5-2 GiB, so `--fit` would push expert layers to the CPU, and that measured 3x slower (54 to 13-20 tok/s), so the head is left out; without it everything stays on the GPU at 40-42 tok/s short and 31 tok/s at 30k tokens, 16.6 GB resident.
  Measured on a 64 GB M4 Max with `llama-fit-params` and `--fit-target` set to leave a 16 GiB budget, not on a 24 GB machine: that leaves the real RAM pressure (macOS plus apps in the other 7 GB) untested.
  Raising the limit (`sudo sysctl iogpu.wired_limit_mb=...`) is not needed and not set here.
- `cuda` (Linux or WSL2): an NVIDIA GPU with 12 GB VRAM or more and 24 GB RAM visible to Linux (WSL2 defaults to half the host's RAM, so 64 GB hosts clear it); no `-ngl`, `--fit on --fit-target 512` and no MTP head, for the 24 GB Mac's reason: spilled experts cost more than the head gains.
  On an RTX 4070 Ti SUPER, a short-turn smoke test measured 107.3 tok/s and 15,504 MiB of VRAM after load (https://github.com/csjoshc/dotfiles/pull/294).
Both run the same 128k context, so the opencode context limit stays one value.
Windows uses native PolyStrata as the default because the RTX 4070 Ti SUPER measured 118 tok/s short output, 3518 tok/s long-prompt read and 8.4 s TTFT; the WSL PolyStrata run measured 96 tok/s, 2894 tok/s and 10.2 s, and WSL llama.cpp measured 71 tok/s, 2149 tok/s and 15.3 s.
Mirrored networking lets WSL clients reach the native loopback listener without exposing a wildcard address.
Windows keeps llama.cpp available as `qwen-38-llama`; Mac and non-WSL Linux keep llama.cpp as `qwen-38`.
The native install pins PolyStrata v0.1.45-poly.8 and reuses the verified model through a hard link when it is on the same volume.
Today's model is the IsValorum abliterated APEX-I MiniPlus V2.1 quant of the Qwen3.8-35B-A3B distill (14.7 GB, 3B active parameters) with its MTP draft head and chat template, under `~/.local/share/local-llm/`.
On the Windows host, `qwen-40` measured 124.8 tok/s decode on a 222-token multi-file edit turn, 3,886 tok/s prefill and 6.9 s TTFT on a 26,920-token prompt, and 1,876 tok/s prefill on a fresh 128,336-token prompt with no OOM; full-context TTFT was 68 s, which is above the 15 s short-prompt target.
Peak GPU memory was 15,209 MiB of 16,376 MiB and the Windows host used 44.8 GB of 63.1 GB RAM after the run.
`llm/provider.json` is the one place for the port (8089), model id (`qwen-38`) and context (131072); `harness/apply.py` merges it as `opencode.provider` (a `{"@file": ...}` leaf in `managed.json`) and writes it as `providers.llamacpp`.
`codex.provider` derives from that same spec: `harness/apply.py` writes `model_providers.llamacpp` into `~/.codex/config.toml` (`wire_api = "responses"`: current Codex rejects `chat`, and llama-server serves `/v1/responses`) and `model`/`model_provider` into `~/.codex/local-qwen.config.toml`, the file `codex --profile local-qwen` layers over the base config.
`omp.provider` derives from it too: omp's implicit llama.cpp discovery probes port 8080, so `harness/apply.py` writes a `providers."llama.cpp"` discovery entry in `~/.omp/agent/models.yml` pointed at 8089, and omp lists whatever the server aliases as `llama.cpp/qwen-38`.
On Windows, `qwen-38` starts native PolyStrata in the background; `qwen-38-llama` starts the WSL llama.cpp server.
On Mac and non-WSL Linux, `qwen-38` starts `llama-server` in the background.
Each runtime waits for `/health`; OpenCode, Codex CLI and OMP call the same OpenAI-compatible API as clients.
The llama.cpp runtime uses one slot and a q8_0 KV cache; `--sleep-idle-seconds 900` unloads its weights after idle time.
Docker Model Runner is not used: on a Mac it wraps the same llama.cpp but needs Docker Desktop, which the Tools section keeps off machines by license.
Ollama stays for its own models; it has no MTP or per-flag control over this model.
Loading the model and a chat turn are not exercised by bootstrap or automated tests.
Bumping the model means a new revision and hashes in `llm/models.json`.

## Windows

- WSL2 with an initialized Ubuntu-24.04 distro; `bootstrap.ps1` configures its Linux environment and native host.
- PowerShell 7.3+.
- WezTerm runs login zsh in WSL; setup and differences are in `docs/windows.md`.
- Fresh is installed **inside WSL**, not as a native Windows editor: `wsl/packages.tsv` declares the SHA256-checked Linux musl archive (`fresh` >= 0.5.8). `bootstrap-wsl.sh` installs it into `~/.local/bin` when missing; `fresh --version` reports the installed version.
- WezTerm via `winget install wezterm` or the nightly from https://wezfurlong.org/wezterm/install/windows.html.
- Native host apps are declared in `windows/packages.json` and installed by `bootstrap.ps1`.
- JetBrainsMono Nerd Font is installed per-user; `windows/lib/fonts.ps1` owns its version, files and registration details.
- Obsidian vault settings are authored in `obsidian/` and shared through `lib/shell/vaults.sh`; first Windows enrollment pauses Git automation before launch.

Optional reference-workstation apps, not in the Brewfile: `brew install --cask docker-desktop cursor postman google-chrome slack figma github claude iina licecap`.
These extras are not installed by `brew bundle`; install only the apps needed on the machine.

Antigravity is retired; do not install it or create its profiles.

## Pi 400 host

- Ubuntu Server 24.04 or newer, arm64, booting from a USB SSD; check `uname -m` and `findmnt /`.
  Follow the [headless Ubuntu setup](docs/linux-native.md) and run `bootstrap-linux.sh` on the new host.
  Check the installed components with `dt`.
- Tailscale SSH for approved Macs and Android; keep OpenSSH for recovery and verify that an off-tailnet LAN device and an unapproved tailnet device cannot reach port 22.
  The Pi's grant to the Windows inference host is limited to its Serve port.
  Disable expiry for the [Pi node key](docs/linux-native.md#3-tailscale-node-key) to keep unattended access working.
- Install the Rex personal server as the SSH user with `rex server install`; verify `rex server status` and user lingering.
  Configure the [Paseo service](docs/linux-native.md#paseo-over-tailscale) on the Pi's Tailscale address, port 6767, with a password.
- Apply the [memory and recovery settings](docs/linux-native.md#2-memory-guard), including zram, the user-slice limit, panic reboot, unattended-update policy and tailnet watchdog.
  Enable the hardware watchdog at the board during the [recovery drill](docs/linux-native.md#7-the-drill).
  Recheck the `linux-host`, `linux-watchdog` and `linux-deadman` rows in `dt`.
- Use Pi-specific agent credentials and sign in to Codex, OpenCode and Freebuff.
  Connect the inference endpoint with `qwen-38 connect <Windows Serve URL>` and verify with `qwen-38 status`.
  Follow the [disk failure recovery steps](docs/linux-native.md#rebuild-after-a-disk-failure) if the Pi is lost.
- On the Mac, configure the Pi with `dt remote`, run `dt remote --check '<board-url>'` for both AV ports and open the Rex **Pi 400** profile.
  Record the [Pi acceptance checks](docs/linux-pi-host.md#acceptance-on-the-pi), including tool calls, reconnect, power recovery and memory with two agents.
- Optional: a 2.1 GHz CPU overclock, verified on this board ([procedure](docs/linux-native.md#overclock-optional)).
  `arm_freq=2100` and `over_voltage_delta=25000` at the end of `/boot/firmware/config.txt`, with `over_voltage=0` and `force_turbo=0` so automatic voltage scaling stays on and the warranty bit stays clear.
  Back the file up first; the firmware reads it at boot, and a host with no `arm_freq` there is stock, which is also valid.

## Links

Source in this repo, destination on the machine. A destination that exists and is not this link: ask, then move it aside as `*.pre-bootstrap.<stamp>`.
The links point into the primary checkout at `~/dotfiles` on macOS and Linux, including native WSL checkouts.
For a Windows-drive checkout, WSL maintains `~/dotfiles` as a relative alias to the Windows source.
With a WSL checkout, Windows reads the installer through the distro share and deploys the Windows terminal assets locally.
Keep the primary checkout on the default branch and work on branches in `.worktrees/<slug>/` (gitignored).
Never run `bootstrap.sh` or `bootstrap.ps1` for real from a worktree: they would relink config into the worktree.
`dt up` relinks a destination that is a link into this checkout or one of its worktrees (a moved source, or a run from a worktree) and names its old target; a real file, or a link anywhere else (another clone included), it reports and leaves to reconcile here.
Link targets are relative to each destination where the platform supports it.

| Source | Destination | Created by |
|---|---|---|
| `bin/guard/protect-branches.sh` | Windows: `%USERPROFILE%\.config\git\protect-branches` | `bootstrap.ps1` |
| `bin/guard/protect-refs.sh` | Windows: `%USERPROFILE%\.config\git\protect-refs` | `bootstrap.ps1` |
| `bin/guard/reject-agent-trailer.sh` | Windows: `%USERPROFILE%\.config\git\reject-agent-trailer` | `bootstrap.ps1` |
| `zsh/zshrc` | `~/.zshrc` | `bootstrap.sh` |
| `zsh/zprofile` | `~/.zprofile` | `bootstrap.sh` (login shells get Homebrew and `~/.local/bin` on PATH; see Python above) |
| `zsh/starship.toml` | `~/.config/starship.toml` | `bootstrap.sh` |
| `git/ignore` | `~/.config/git/ignore` | `bootstrap.sh` |
| `git/gh-guard.sh` | `~/.local/bin/gh` | agent |
| `bin/guard/protect-branches.sh` | `~/.config/git/protect-branches` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `bin/guard/protect-refs.sh` | `~/.config/git/protect-refs` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `bin/guard/warn-leave-main.sh` | `~/.config/git/warn-leave-main` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `bin/guard/reject-agent-trailer.sh` | `~/.config/git/reject-agent-trailer` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `git/template` | `~/.config/git/template` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `git/tidy.sh` | `~/.local/bin/git-tidy` (run as `git tidy`) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `utils/tools/dt.py` | `~/.local/bin/dt` | `bootstrap.sh` / `bootstrap-wsl.sh` / `bootstrap-linux.sh`; deleted or moved, `dt up` / `dt setup` recreates it (it ensures its own link, so the `utils/lib/links_tables.sh` tables do not name it) |
| `harness/apply.py` | `~/.local/bin/harness-apply` (llm connect/disconnect re-render the provider parts through this name) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `config/skillshare.yaml` | `~/.config/skillshare/config.yaml` (hand-written; never `skillshare init`) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `config/gh-dash/config.yml` | `~/.config/gh-dash/config.yml` | `bootstrap.sh` |
| `fresh/config.json` | `~/.config/fresh/config.json` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `fresh/init.ts` | `~/.config/fresh/init.ts` (follows the shared light/dark state with the Catppuccin themes) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `fresh/themes` | `~/.config/fresh/themes` | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `wezterm/wezterm.lua` | `~/.config/wezterm/wezterm.lua` | `bootstrap.sh` |
| `wezterm/lib` | `~/.config/wezterm/lib` | `bootstrap.sh` |
| `wezterm/herdr` | `~/.config/wezterm/herdr` | `bootstrap.sh` |
| `herdr/herdr_worktree.py` | `~/.local/bin/herdr-worktree` (shows an agent's claimed worktree in Herdr's sidebar) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `wezterm/tmux` | `~/.config/wezterm/tmux` | `bootstrap.sh` |
| `rex/init.lua` | `~/.config/rex/init.lua` (Mac; Rex key bindings, opt-in frontend in `PARITY.md`) | `dt setup --rex` |
| `rex/client-keys.lua` | `%APPDATA%\rex\init.lua` (the Windows client's own keymap, opt-in frontend in `PARITY.md`) | `bootstrap.ps1` |
| `bin/agent-notify.sh` | `~/.local/bin/wezterm-notify` (WSL: `~/.local/bin/bootstrap-notify`; picks the tmux, iTerm2, WezTerm or WSL bridge backend per call) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `wezterm/codex-notify.sh` | `~/.local/bin/wezterm-notify-codex` | `bootstrap.sh` |
| `wezterm/opencode/wezterm-notify.js` | `~/.config/opencode/plugins/wezterm-notify.js` | `bootstrap.sh` |
| `wezterm/omp/wezterm-notify.js` | `~/.omp/agent/extensions/wezterm-notify.js` | `harness/apply.py omp.notify` (Mac) |
| `wezterm/omp/herdr-state.js` | `extensions/herdr-state.js` in `~/.omp/agent` and each pack OMP profile | `harness/apply.py omp.herdr` (Mac and WSL) |
| `theme/claude-orange.json` | `~/.claude/themes/claude-orange.json` | `bootstrap.sh` |
| `freebuff/agents/buffy-subagents.ts` | `~/.agents/buffy-subagents.ts` (overrides the bundled root template, adding `spawn_agents` and the `av` check) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `freebuff/agents/explorer.ts` | `~/.agents/explorer.ts` (read-only search subagent) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `freebuff/agents/verifier.ts` | `~/.agents/verifier.ts` (runs checks and reports) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `freebuff/launch.py` | `~/.local/bin/freebuff-worktree` (claims a worktree, then opens Freebuff with `--cwd`) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `bin/memory-context.sh` | `~/.local/bin/agent-memory-context` | `bootstrap.sh` |
| `av/av.py` | `~/.local/bin/av` (markdown/HTML pages that talk back to a running agent) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `av/av_attach.py` | `~/.local/bin/av-attach` (runs what an `av-attach://` link of the board stands for, in this machine's terminal) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `bin/notes-store-check.sh` | `~/.local/bin/notes-store-check` | `bootstrap.sh` |
| `bin/secrets.py` | `~/.local/bin/secrets` (describe, lint, encrypt, edit and run with the credential stores) | `bootstrap.sh` |
| `lib/tools/coupling.py` | `~/.local/bin/coupling` (folder coupling of any checkout: CCD, NCCD, cycles, and what a change adds) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `lib/tools/impact.py` | `~/.local/bin/test-impact` (reruns only the test units whose inputs changed; needs a `test-impact.toml` in the repo) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `skills/tdd/scripts/tdd.py` | `~/.local/bin/tdd` (suite budget and fast gate: commented-out tests, and the `--fast` wall time for this machine) | `bootstrap.sh` / `bootstrap-wsl.sh` |
| `config/global-agent-rules.md` | `~/AGENTS.md` (the one global agent memory file; the memory skill edits it through this link) | `bootstrap.sh` |
| `~/AGENTS.md` | `~/.codex/AGENTS.md`, `~/.config/opencode/AGENTS.md`, `~/.AGENTS.md` | `bootstrap.sh` |

Not links, on purpose:

- `~/.claude/CLAUDE.md` holds one line, `@~/AGENTS.md`. Never create `CLAUDE.local.md`; it stops Claude Code reading `AGENTS.md`.
- `bootstrap.sh` wires Claude Code, Codex and opencode to `~/AGENTS.md`, and Freebuff to the same file through `~/.AGENTS.md`.
  Devin loads `~/AGENTS.md` through its import of `~/.claude/CLAUDE.md`, so it has no link of its own; Cursor has no global file.
- `~/.gitconfig` is a real file. It includes `git/gitconfig` and holds machine parts: the real `gh` binary, not the guard wrapper, as credential helper by absolute path (GUI apps lack Homebrew on PATH), SSH signing only when `~/.ssh/id_ed25519.pub` exists (gpgsign with no key fails every commit).
- Signing defaults precede the `git/gitconfig` include so local per-account settings can disable signing.
- `~/.gitconfig.local` holds name, email and per-account `includeIf`; template in `git/gitconfig.local.example`. Without it commits fail loudly (`useConfigOnly`), which is intended.
- `~/.zshrc.d/*.zsh` is the local overlay: work tools, proxies, accounts. Never in this repo.
- `zsh/zshrc` caches `brew shellenv`, starship, fzf and zoxide init in `${XDG_CACHE_HOME:-~/.cache}/zsh-init/`, rebuilt when a binary moves or changes; delete the folder to force a rebuild.
  `mise activate` stays uncached because its output embeds the current `PATH`.
- Windows: `windows/install-wezterm.ps1` junctions `wezterm/` and `herdr/` to `%USERPROFILE%\.config\wezterm` and `\herdr`; it also finds WinGet's App Execution Alias when WindowsApps is absent from `PATH`.
  A junction's `..` is lexical on Windows, so the config reaches `herdr/bindings.json` and `herdr/program_clone_lease.py` only through its junction.
- Native PowerShell: the agent adds `agent-memory-context` to the existing all-hosts profile, invoking `bin/memory-context.sh` from the primary checkout through Git Bash.
  The profile also adds `%USERPROFILE%\.local\bin` to its process PATH when missing, so shells launched by an existing app can find the installed tools.
  Claude and Codex SessionStart callbacks invoke that function; reconcile Codex trust through `/hooks` before claiming it runs.
- WSL (`Ubuntu-24.04`): `~/.zshrc.d/50-wezterm.zsh` -> `<checkout>/wezterm/wsl.zsh` and `~/.local/bin/wezterm-notify` -> `<checkout>/bin/agent-notify.sh`.
- WSL Linux Git diffs use `delta`, installed by `bootstrap-wsl.sh` from the release manifest in `wsl/packages.tsv`.

## Git guards

- `bootstrap.sh` creates the five `~/.config/git/` guard links above (no flag needed).
  The agent reconciles the parts that need judgment: the `gh` guard link, `init.templateDir` and each repo's stubs.
- `bootstrap.ps1` links the branch, ref and agent-trailer guards into `%USERPROFILE%\.config\git\` so the Git for Windows hooks Codex pushes through, and the commit-msg stub, resolve the canonical guards.
  A link to the right guard with an absolute target reports as `absolute` and is relinked relative without a backup, matching the Mac conversion; a checkout on another drive has no relative path, so its absolute link counts as ready.
  Any other existing destination is preserved and reported.
- `bootstrap-wsl.sh` creates the same five links under Linux `~/.config/git/`.
  WSL template selection and per-repository hook integration remain manual; see `docs/windows.md#packs-secrets-and-git`.
- Clean install, in order: run `bootstrap.sh` for the links, set `init.templateDir`, then add the per-repo stubs through `/onboard` step 0g.
- `~/.local/bin/gh` must resolve before the real `gh` in a harness's shell environment; `dt` reports a shell where it does not (the `gh-guard` component, judged for the shell `dt` runs in).
  Devin's command shells are one: Devin CLI 3000.12.57 puts `/opt/homebrew/bin` ahead of the PATH a login shell gives it, so `gh` there is the real binary and `merge-gate.py` and cc-safety-net are the only `gh` guards (checked 2026-11-14).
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
  A merge or pull of unreviewed work is refused before git writes the working tree, so there is nothing to clean up.
  A refused cherry-pick, revert, rebase or `am` has changed the tree by then, and the message names its `--abort`.
  A repo with no remote-tracking ref for the branch passes.
  There are no exceptions: `~/dotfiles` is guarded like any other repository.
  A missing guard blocks only protected-branch updates, not every ref update.
  A branch another worktree has checked out, or is rebasing, moves only from that worktree, so one lease cannot move or delete another's branch.
  A branch update in a linked worktree warns, without blocking, when the primary checkout has uncommitted changes or is off `main`.
  Setting `core.hooksPath` skips it; `merge-gate` blocks that in agent tool calls, but your own terminal or deleting the hook still bypasses it.
- The `post-checkout` stub (same install rules as `pre-push`) runs `warn-leave-main` after each branch checkout.
  It warns on stderr when a repo's primary checkout ends up off `main` (or `master`), since every session there shares it.
  It cannot block, and it is silent in linked worktrees, during a rebase or bisect, and when its guard is missing.
- The `commit-msg` stub (same install rules as `pre-push`) runs `reject-agent-trailer` on every message.
  It blocks a co-author line naming a known agent (`Co-Authored-By: Claude <...>`, `Co-authored with Claude`) and a signature line ("Generated with", "Written by", `Assisted-by:` an agent); a human co-author passes.
  `gh-guard.sh` runs the same script on the text of `gh pr create|edit|comment|review|merge|close`, `gh issue create|edit|comment|close` and `gh release create|edit` (`--body`, `--notes`, `--comment`, `--subject`, `-F` files, `-F -`), and on every field (`-f`, `-F`, `-F key=@file`) and `--input` of a `gh api` call that is not a GET, so a squash body, a commit `message=` or a GraphQL mutation is read too.
  The pattern lives in one place.
  A body file the wrapper cannot read blocks, because the text cannot be checked.
  Text that is not in the arguments is not read: base64 `content=`, `\u` escapes, a script that calls the API itself.
  The wrapper only runs where `gh` resolves to `~/.local/bin/gh` first on PATH.
  The real gh by absolute path (`/opt/homebrew/bin/gh`), or from a harness whose PATH lacks `~/.local/bin`, skips the signature check and the non-interactive merge block.
  A merge is still stopped by `merge-gate.py` and the cc-safety-net `gh-gate` rulebook; the signature check has no second layer, and its real fix is server-side.
  The rule against agent attribution is in `~/AGENTS.md`, so the guard makes it hold without that context.
  It fails open with a warning when its guard is missing (the commit-msg stub and `gh-guard.sh` alike), because a style rule must not block every commit on a machine that has not run `bootstrap.sh`.
  `git commit --no-verify` bypasses it like any other hook; `merge-gate` blocks that, `commit -n` and pre-commit's `SKIP=` in agent tool calls.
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
- WezTerm defaults to Herdr on Mac and Windows; Windows runs Herdr inside WSL.
  Homebrew supplies `herdr` on Mac (`Brewfile`), without a version pin or a second installer.
  Homebrew `chafa` supplies the Mac media adapter; WSL already declares it in its package inventory.
  Install the Linux binary inside WSL using the upstream instructions: https://herdr.dev/docs/install/
  WSL bootstrap does not download Herdr; `dt` checks the Linux `herdr --version` prerequisite.
  The Windows executable is not a substitute for the Linux runtime.
  `WEZTERM_FRONTEND=herdr|tmux|native` takes precedence over the `frontend` file in the WezTerm config directory.
  The file contains one of those words; without it, the old empty `native` marker still selects the native backup.
  Restart WezTerm after changing selection; existing servers and panes are never migrated or terminated.
  Missing Herdr fails visibly instead of silently starting tmux.
  Keep Homebrew `tmux` on Mac and Ubuntu `tmux` in WSL (`wsl/packages.apt`) for the explicit backup.
  Mac setup links the entire `wezterm/herdr/` directory; Windows setup junctions the entire `wezterm/` directory, and `herdr/` and `wsl/` beside it.
  Python entry points resolve those links back to the checkout to load `wsl/` helpers and `theme/palette.json`; do not copy just the launch script.
  The iTerm2 daemon snapshot includes `herdr_backend.py` because its shared lease helper imports it, even in native mode.
  Herdr config is generated privately under `~/.local/state/dotfiles/herdr` (`XDG_STATE_HOME`) and shares the manual appearance state.
  Herdr owns detection, attention and notifications; existing managed hooks no-op there and remain available for backups.
  No Herdr hook installer competes with `harness/managed.json`.
  Herdr identifies `omp` but ships no screen manifest for it and loads no local one, so `harness/apply.py omp.herdr` links `wezterm/omp/herdr-state.js`, which reports OMP's state to its Herdr pane; do not also run `herdr integration install omp`.
- Freebuff reports its own pane state to Herdr (idle, working, blocked, released on exit) and, in a Rex pane (`REX_BLOCK` or `TERM_PROGRAM=rex`), as OSC 7501 records written to `/dev/tty` (idle, working, blocked with kind question, done when a turn settles, cleared on exit); the `~/.agents` files only add agents, so no link carries this.
  The published binary has no reporter, so `freebuff/build-herdr.sh` builds one: it clones the public mirror, checks out the snapshot of a release, applies `freebuff/patches/herdr-agent-state.patch`, inlines the public client env, and installs the build next to the launcher's metadata, so plain `freebuff` reports with no wrapper or alias. `bootstrap.sh`, `bootstrap-wsl.sh` and `bootstrap-linux.sh` run it; bun comes from the Brewfile on Mac, and on WSL and native Linux the script installs bun 1.3.14 if missing. On native Linux the launcher installs under `~/.local` like the other npm tools, because npm's own prefix there is the Node tree, whose `bin` is not on `PATH`.
  It builds the newest npm release that has been out a week, and its mirror snapshot is the commit that declares that version, so a release that is pulled or fixed within the week is skipped and nothing is bumped by hand.
  A release whose snapshot breaks a patch fails the build with the patch named; rebase it and run again. `FREEBUFF_RELEASE` builds one release by hand instead.
  A second patch, `freebuff/patches/token-in-file.patch`, keeps the sign-in token in `~/.config/manicode/credentials.json`, readable only by its owner, and out of the OS credential store.
  A third, `freebuff/patches/no-progress-stop.patch`, is for av's root template (av, below).
  The local build is ad-hoc signed, so to the macOS Keychain each rebuild is a new program: the item the build before it made prompted at every start, and a prompt left unanswered for 2 seconds read as signed out.
  Sign in once per machine.
  `fbs` runs `freebuff-worktree`, which claims a treehouse lease (or a `.worktrees/` fallback) from the primary on main and opens Freebuff with `--cwd`; plain `freebuff` stays on the primary.
  The lease comes back through the clone-lease sweep once nothing runs in it; `fbs --continue` on the primary on main is refused, since it would go on there.
  Freebuff has no tool-call hook, so this launcher is its only worktree guard.
  It labels the claim with `herdr-worktree`, which shows in a Herdr pane and does nothing in a Rex pane: Rex gets no worktree label, and the OSC 7501 state above still reaches it.
  Move-to-window (Cmd+Shift+N) moves the pane into a new Herdr space in the same window; every window attaches to the same server, so no GUI is launched.
  Headless config inspection starts nothing.
  Accepted gaps and outstanding Windows/visual acceptance are recorded in `PARITY.md`.
- The tab bar layout was checked on nightly `20261010-083911-e2a98e1b`; after an upgrade look at the tab bar once.
- `~/.wezterm.lua` or `WEZTERM_CONFIG_FILE` shadows the linked config; neither should exist.
- Windows opens `Ubuntu-24.04` WSL login zsh (`WEZTERM_WSL_DISTRO` overrides); PowerShell stays in the launch menu.
  WSL needs zsh, Python 3 and a `~/.zshrc` that sources `~/.zshrc.d/*.zsh`.
- Windows uses Alt where the Mac uses Cmd, leaving Ctrl to the shell; `Alt+/` lists the map.
- Agent CLIs (Claude via `https://claude.ai/install.sh`, OMP, OpenCode, Codex, gh) install inside WSL; a Windows install does not put them on the Linux PATH.
- Footguns: `wezterm/docs/api-gotchas.md`.

## Rex (opt-in, Mac)

Rex is a beta app with its own multiplexer; `PARITY.md` ("Rex (opt-in)") maps every behavior and gap, and what was tried and dropped.
Do the steps in order. Steps 2 and 6 are the only ones a script does.

1. Base first: a plain `./bootstrap.sh` run. The Rex actions need what it installs: the tooling interpreter (Python above), `treehouse`, `fzf`, `zoxide`, fresh, the JetBrains Mono Nerd Font cask and the `wezterm-notify` link the agent hooks call.
2. `dt setup --rex` (`utils/lib/rex.sh`). It is safe before the app exists and safe to rerun:
   - links `rex/init.lua` to `~/.config/rex/init.lua`. The link must point into a dotfiles checkout: `init.lua` resolves it to find `rex/rex_commands.py`. It is also the opt-in `dt` looks for.
   - writes the app settings (`REX_SETTINGS` in `utils/lib/status.sh`): Copy on selection, font JetBrainsMono Nerd Font at 14, the tabs in a column beside the panes, Remote Control. The app reads them when it starts, Remote Control at once. The font name must be an installed family: plain "JetBrains Mono" exists only inside WezTerm, and Rex falls back to its own font without a word.
   - with the app's server present: `rex config check`, `rex config reload`, and the theme import when the app has no Catppuccin themes (Rex files Latte as the light theme and Mocha as the dark one; the import step has run only from the palette, not from this script).
3. Install the app by hand (it is not a Brewfile entry; https://www.superlogical.com/rex/docs) and open it once. It installs its server and CLI under `~/Library/Application Support/com.superlogical.rex/`.
   The `rex` CLI is on `PATH` only inside a Rex pane; everywhere else use `rex/cli.sh`, which runs the same binary.
4. Rerun `dt setup --rex` when step 2 ran before the app existed: it reloads the config and imports the themes. If it says the themes were not imported, run Import Catppuccin Themes from the palette (Cmd+Shift+P).
5. By hand, once:
   - System Settings > Notifications > Script Editor: allow. While Rex is in front the watcher posts a waiting agent through `osascript`; behind another app Rex posts its own (Settings > Notifications > Program Activity > Show system notifications, on by default).
   - Optional: `rex skill setup` (Install Rex for Agents in the palette) adds Rex's own skill and session-start hook to each agent; those keys are Rex's, not `harness/managed.json` entries.
   - Nothing to set for pane fading or the Option key: the key test saw Option reach programs as Meta.
6. Verify:
   - `rex/cli.sh config check` exits 0, and `dt` shows `rex` as `ok` (the link, the settings and that check).
   - `python3 tests/terminal/rex_uat.py` presses every chord (about two minutes; it takes the keyboard), `... mouse` takes the pointer, `... leases` and `... agents devin` use neither. Last runs: 12 of 12, 6 of 6, 9 of 9; the keyboard run's reviewr step was removed with that feature, so rerun it to recount.
     The terminal that runs them needs Accessibility (System Settings > Privacy & Security), Screen Recording for the failure screenshots, and `swiftc` (Xcode command line tools) for `mouse`, which finds the pane on screen from a screenshot. `... agents codex` needs Codex to trust the primary checkout already.

Facts that do not fit a step:

- Rex does not watch its config. After an edit run `rex/cli.sh config reload`; after a pull, `dt up rex` does.
- `rex/init.lua` starts `rex/watch.lua` (notifications for a waiting agent, the shared light/dark state) each time the server loads the config: one per user, nothing to link. `pkill -f ' do /.*/rex/watch\.lua --all'` stops it until the next reload.
- Remote Control is what lets the watcher follow a light/dark toggle made in another terminal and lets Switch Project Workspace show the chosen session.
- Open a Path (Cmd+Shift+O) and Switch Project Workspace run in a pane, so they find fresh, fzf and zoxide through the login shell's PATH.
- Agent status needs no setup: the hooks below already call `wezterm-notify`, which hands a Rex pane to `bin/notify-rex.sh`.

## Rex (opt-in, Windows client with a WSL server)

The Windows Rex client (alpha) renders the sessions of a Linux Rex server running in WSL.
It also runs its own Windows server for local sessions, whose panes are `wsl.exe`; that server reads `%APPDATA%\rex\init.lua`, which `bootstrap.ps1` writes from `rex/client-keys.lua`.
The WSL server runs the same POSIX code as the Mac (`rex/init.lua`, `rex/rex_commands.py`, `bin/notify-rex.sh`), and the client reaches it over SSH.
Use the remote host instead of a local session: clone, fan-out and the agent jumps read Linux PIDs and working directories, which a Windows process cannot see, so they have no Windows chord (`PARITY.md`, "Rex keys").
A plain `./bootstrap.sh` in WSL does none of it; `dt setup --rex` does the config link (step 5) and `bootstrap.ps1` the client keymap.

1. In WSL, install the preview as the login account. The release JSON is `https://blob.superlogical.com/api/releases/rex/preview`: download the linux amd64 tarball, check its sha256 and `install -m 0755 rex ~/.local/bin/rex`.
   `rex config check` names `~/.config/rex/init.lua` as the config it reads, and `rex server status` prints the server revision.
2. `rex server install` writes `rex.socket` and `rex.service` under `~/.config/systemd/user`, enables the socket and enables linger for the account.
   Expect `rex.socket` enabled and active, `systemctl --user status rex.service` clean, and `rex --timeout 30s server status` to answer.
   `dt` reports the unit, the restart policy and linger as `linux-rex`.
3. Authorize the Windows key for WSL's sshd. On Windows, if `%USERPROFILE%\.ssh` has no key, `ssh-keygen -t ed25519 -f "$env:USERPROFILE\.ssh\id_ed25519" -N '""'` makes one, then `ssh-add` loads it into the Windows ssh-agent (Settings > Remote Hosts uses the System agent, so a key that is only on disk is not offered).
   Append the public key to `~/.ssh/authorized_keys` in WSL, with the directory at 700 and the file at 600.
   Add the WSL host key to the Windows `known_hosts`; the client does not ask to accept one.
4. WSL must use mirrored networking, or Windows cannot reach its sshd on `127.0.0.1:22`: `.wslconfig` holds `networkingMode=mirrored`, then `wsl --shutdown` and start it again.
   From Windows, `ssh -o BatchMode=yes me@127.0.0.1 true` exits 0 once the key and host key are in place.
5. In WSL, `dt setup --rex` links `rex/init.lua` to `~/.config/rex/init.lua`, the file the Linux server reads, and checks and reloads it (`rex/cli.sh` finds `rex` on `PATH` there).
   The app settings are the Mac app's and are skipped on Linux: in the Windows client, set the font (JetBrainsMono Nerd Font at 14), the tabs in a column beside the panes and copy-on-select by hand (Settings), and import `rex/themes/catppuccin-latte` and `-mocha` with the palette's Import Theme File, then pick one per mode in Settings > Themes.
6. In the client, Settings > Remote Hosts > Add Remote Host `ssh://me@127.0.0.1`, open a session and check that it types, splits and reloads the config.
   The Windows client has no Cmd: its own keymap file binds the Mac chords on Alt and Ctrl stays with the shell (`PARITY.md`, "Rex keys"). `bootstrap.ps1` writes that file once the client is installed; rerun it after a pull that changes `rex/client-keys.lua`.
   The shared light/dark state and its chord stay on the Mac; the client's palette switches its own appearance (Switch Appearance Mode takes a mode).

## Orca (opt-in, Mac)

Orca is a window around the Herdr client: one terminal runs Herdr and a browser tab beside it shows `av` pages (`PARITY.md`, "Orca (opt-in host)").
A plain bootstrap run touches none of it.

`dt setup --orca` (`utils/lib/orca.sh`) does what a script can, and is safe to rerun:

- installs the app with Homebrew when it is missing. It has to be Orca 1.4.254 or later: before that a plugin's chord does not reach a focused terminal.
- merges `orca/keybindings.json` into `~/.orca/keybindings.json`. Orca's own defaults, and any override of yours, come off the forwarded chords; your other shortcuts stay, Cmd+N still makes a workspace, and the file it replaced is kept beside it as `keybindings.json.pre-bootstrap.<time>`.
- turns Orca's agent status hooks off with `orca agent hooks off`, which also removes the entries Orca wrote into agent configs: `harness/` is the one writer of agent hooks.
- loads `orca/plugin` with `orca plugin dev load`, and prints the access Orca asks for and the command that approves it.

The last two talk to the running app: with Orca closed the run ends incomplete, so open Orca and run it again.

By hand, in order:

1. Approve the plugin with the command the run printed.
   It runs its own code with your account's access, reads workspaces and terminals, and types into terminals.
   Once approved, a later edit to the code in `orca/plugin` runs without asking again, a pulled one included; a change to its commands or shortcuts asks again.
2. Settings, from `orca/settings.json`: Background Opacity 0.95 with the window material Blur (WezTerm's dark look), terminal shortcuts Orca-first and plugins on.
   Orca keeps them in a profile database, so no script sets them.
3. In one workspace, open one terminal that runs the Herdr client:

   ```sh
   bash ~/dotfiles/wezterm/herdr/attach.sh
   ```

   WezTerm can stay attached to the same session.
4. An `av` page opens beside it with `orca tab create --url <url> --split right`; `av` itself still opens the default browser.

After a change to WezTerm's chords or `herdr/bindings.json`, run `python3 utils/tools/orca_plugin.py`; `tests/terminal/orca_plugin_test.py` fails until its output is committed.
`orca/defaults.json` is Orca's Mac shortcuts at the release it names; take it again from upstream's `src/shared/keybindings/definitions-core-*.ts` when Orca changes them.

Agents can also run straight in Orca's own terminals, with no Herdr client; the shortcut preset and the plugin do not go with that.
With the plugin on, a forwarded chord pressed in a workspace that has no Herdr terminal fails, and the preset has taken Orca's own shortcut off that chord.
For plain terminals skip `dt setup --orca`.
After a run, undo those two parts: `orca plugin disable local.dotfiles-herdr`, then put back the shortcut file the merge kept as `keybindings.json.pre-bootstrap.<time>`, or move the merged one aside when there was none before.
Then set two lines by hand, under `platforms.darwin` in `~/.orca/keybindings.json`:

```json
"worktree.navigateUp": ["Mod+ArrowUp", "Mod+Shift+ArrowUp"],
"worktree.navigateDown": ["Mod+ArrowDown", "Mod+Shift+ArrowDown"]
```

They put Orca's previous and next worktree on Cmd+Up and Cmd+Down, the chords that walk the agent list under Herdr, and keep Orca's own Cmd+Shift+Up and Cmd+Shift+Down (`PARITY.md`, "Orca (opt-in host)", the plain terminals row).
Orca reads the file when it starts; Reload from disk, in the file menu of Settings > Shortcuts, takes an edit without a restart.

## av (agent view)

`av` serves rendered markdown (`av doc`), agent-written HTML (`av page <file>`) and a running web app
(`av page http://localhost:<port>`) on a local server, with comments on selected text and on clicked
elements, and chat, that post back to the bound agent session.
Inspired by github.com/david-crespo/ah's doc/page slice, reimplemented in stdlib Python
(av/); the differences and what was deliberately dropped are in `.agent-local/plan/av.md`.

- Markdown rendering needs `cmark-gfm`: Brewfile on Mac, apt package lists on native Ubuntu and WSL.
- For the av browser tests on Mac, run `uv run playwright install --only-shell chromium` from the checkout.
  The tests need Playwright's matching Chromium headless shell, not the Chrome that `agent-browser` uses.
- `av doc` and `av page` open the browser page and print its URL (`--in tab`, the default). `--in split`, `--in float` and `--in here` open nothing and fail with a one-line hint.
  - On the browser page, comments are drafted and sent together; the agent gets them as one message. "Send now" sends a single comment at once.
- `av diff [<git diff args>]` renders `git diff` as a page under the repo's `.agent-local/av/` (`av diff main...`, `av diff -- --staged`); the same arguments rewrite the file, so an open page re-renders. Untracked files need `git add -N` first.
- The link above puts `av` on PATH. State lives in `~/.local/state/av/` (token, the link key that signs page ids, registry, thread journals) and is swept hourly: sessions dead 30 days, pages of removed files, threads quiet 30 days and orphan journals are reaped. The API takes a bearer token on 127.0.0.1:7530, pages run on :7531 under HMAC-signed ids, and :7532 is the content port. Ids are signed with the link key, not the token: a page tab opened before an upgrade to that answers 403 and is reopened from the command that opened it (`av doc`, `av page`, `av board`). A markdown doc's address is 127.0.0.1.
  `av threads` lists every thread — its subject, bound agent, request counts and when it last spoke.
  An HTML page and an app each get a hostname of their own, `<page id>.localhost`: av's own page, with the panel, is there on :7531, and the HTML page or the app runs inside it in a frame on :7532.
  The frame is on another origin, so a script in it cannot file a request: only av's own page does.
  For an HTML page the content port serves the page's directory; for an app it is a loopback proxy to the app's port, WebSockets included.
- The app view (`av page <url>` and the proxy behind it) has a review date: 2026-12-15, 30 days counted from its merge.
  It counts as used when at least one request was filed on an app thread in those 30 days; with none, the proxy is removed.
  Look in the thread journals, `~/.local/state/av/threads/`: a comment made on an app is a `request` line whose `args` hold a `route`.
- Each harness is wired by a `harness/managed.json` part, applied by `harness/apply.py` like every other owned key; how a request reaches a session is in `av/avlib/harness.py`.
  - Claude Code: `claude.av` runs `av hook agent` on SessionStart, UserPromptSubmit and SessionEnd, and requests go to the session's inbox socket. `claude.inbound` sets `crossSessionInbound: "accept"`, without which a bypass-permissions session holds each post for review; with it, any process of this user can start a turn in a Claude session. A session a launcher starts with its own `CLAUDE_CONFIG_DIR` (a pack's gateway profile) names that directory through the hook and `av doc`: the server reads inbox records from `<config dir>/sessions/` and does not inherit the launcher's environment.
  - Codex: no setup. `av` files each request with `codex queue --thread <id> --message <text>`, in the `CODEX_HOME` the session runs in.
    A TUI that has the thread open runs it as a turn, after the current one when it is busy; a thread no TUI has open keeps it until it is resumed.
    Codex's sandbox blocks the loopback port `av` talks to, so the agent asks to run `av` outside it; approving the prefix `av` once covers every later `av` command (`~/.codex/rules/default.rules`).
    Checked against codex-cli 0.169.0 on a Mac, with and without its shared server.
  - Devin: `devin.av` runs `av hook agent --harness devin` on SessionStart, UserPromptSubmit, Stop and SessionEnd. Devin has no inbox, so the hook hands over the held requests: with the next prompt, or by blocking a Stop when one was filed mid-turn. An idle Devin session gets nothing until the user sends it a message.
  - Freebuff: it has no hooks, so the step handler of its root template (`freebuff/agents/buffy-subagents.ts`) runs `av hook agent --harness freebuff` before the first step of a turn and again each time the agent would stop.
    What that prints enters the turn as a user message, so like Devin an idle session gets nothing until the user sends it a message.
    One Freebuff process is one session, named by its pid; `freebuff --agent` skips the template and with it the check.
    A root template with a step handler loses the runtime's stop for a turn that makes no progress (40 steps); `freebuff/patches/no-progress-stop.patch` lets it keep that stop with `stopsOnNoProgress: true`, which a stock build ignores.
    Checked against Freebuff's agent runtime at the pinned snapshot `5d8bd24`, not in a signed-in session.
  - omp: `omp.av` links `av/adapters/omp/av-inbox.js` into every profile's `extensions/`; it binds an inbox socket under `~/.local/state/av/inbox/` and reports the session through the same hook.
  - opencode: no setup. `av` posts to the background service named in `~/.local/state/opencode/service.json`. With no hooks, a request held while the service was down goes out with the next request or `av doc`.
- The av runtime, outside the repo (`dt up av-runtime`, `av/runtime.py`; Mac, native Ubuntu and WSL): the two ACP adapters the board runs, `@agentclientprotocol/codex-acp` and `@agentclientprotocol/claude-agent-acp`, installed under `~/.local/share/av/acp` with `npm ci --ignore-scripts` from `av/acp/package-lock.json`, on node 22 or later; the av server's venv, `~/.local/share/av/venv`, holding the repo's `av` dependency group (`cryptography`, which checks the passkey) at `uv.lock`'s pins on the tooling Python; and the board client, `av/web` (React, Base UI and Virtuoso, built with Vite; Vitest runs its pure units), installed and built under `~/.local/share/av/web`.
  To move an adapter pin, set its exact version in `av/acp/package.json` to a release at least 7 days old, regenerate `av/acp/package-lock.json` in that folder, commit both, and run `dt up av-runtime`; `dt` shows the adapter as DRIFT until then.
  The board client is built on the machine, so no package and no build output is committed: `dt up av-runtime` installs the versions `av/web/package.json` pins with `npm ci --ignore-scripts` from `av/web/package-lock.json`, then builds `av/web` and `av/client` with `vite build` into `~/.local/share/av/web/dist`, with the hash of the source it built in `dist/stamp`; use node 24 for both Vite 8 and Vitest 5.
  `dt` shows it as MISSING with no packages or no build, and as DRIFT when the checkout's `av/web` or `av/client` is no longer what was built or a package is off its pin; `dt up av-runtime` rebuilds.
  Roll back the same way: check the older commit out here and run `dt up av-runtime`, which reinstalls and rebuilds the runtime from that checkout.
  What a newer av wrote stays readable: a bead's metadata and a task's kept file only gain keys, so the older readers see today's defaults.
  The one thing a rollback does not carry is revocation: an older av has no reader for the revoked-pages file, so a page revoked by the newer code opens again there.
  To move one of its pins, set the exact version in `av/web/package.json`, regenerate the lock in that folder with `npm install --package-lock-only --ignore-scripts --before=<the date 7 days ago>`, which resolves every package to a release at least 7 days old, commit both, and run `dt up av-runtime`.
  `av/web/test.sh <file>...` runs the pure units on that Vitest, with no `node_modules` in the checkout.
  `av/web/test-components.sh [file]...` runs the riddle page's component tests (`av/web/src/riddle/*.test.jsx`) on it in happy-dom, from the `devDependencies` the same `npm ci` installs.
  A missing adapter leaves its harness unavailable on the board, with the command to run; without the venv's `cryptography`, Merge is disabled and says to run `dt up av-runtime`.
  Devin runs locally on the board (`devin acp --process-model in-process`, never `--cloud`, whose box cannot see the worktree).
  Codex trust for `.worktrees/`: codex-acp trusts each board session's folder in memory. When `~/.codex/config.toml` does not trust the repository, the board asks first with Trust and start, whose press is the consent; that file is never written.
  Copy attach command needs no terminal setup: the panel puts `(cd '<worktree>' && <the harness's resume command>)` on the clipboard, to paste in any terminal. The subshell keeps the shell it is pasted in out of the worktree after the TUI quits, so the clean-up after Merge does not keep the worktree for that shell.
- The av-attach link handler (`dt up av-client`, `av/attach_setup.py`): what makes this machine open an `av-attach://` link with the helper linked as `~/.local/bin/av-attach`.
- `skills/av/SKILL.md` tells an agent in any harness when to open a page and how to answer its requests, and lists the limits of pages and of the app view.
- The av server restarts itself onto changed code: about a second after `av/av.py` or a file of `av/avlib/` changes on disk (a pull, an edit), and once no request is in flight (a step, a merge with its passkey wait and clean-up, any API call, or an agent's turn; an open page's event stream and a request forwarded to an app do not count), it starts a process running the new code on its own three listening sockets and exits when that one says it serves, so no request is refused; open pages reconnect and reload.
  The new process reattaches the board agents the old one ran: it continues each conversation with no new message, so their tasks look as they did.
  A task whose conversation cannot be continued (the harness cannot, the agent refuses, or the worktree is gone) shows Stopped until Resume, and `~/.local/state/av/server.log` names it and why; any other exit of the server ends its agents the same way.
  A start that fails (the new code does not load, cannot listen, or says nothing in 10 seconds) leaves the old process serving its own code, with one `av: restart onto ... failed` line in `~/.local/state/av/server.log`, and that version is not tried again until the code changes once more. `/health` answers the version a process runs; `av server stop` still stops it.
  On Mac, launchd owns starting and restarting the server: `dt up av-runtime` installs the job `local.dotfiles.av-server`, which keeps it running, throttles restarts and writes its output to `~/.local/state/av/server.log`; `av server stop` unloads the job before it stops the process, and `av server status --json` reports the supervisor and serving pids, the owner, the version, the ports, the state directory and the log path as separate fields. A server holds a lock beside `server.pid` for its life, so a second starter waits instead of starting another; without launchd (Linux, WSL, or a Mac before `dt up av-runtime`) `av` starts the server detached itself.
- Finding a shell's agent is Rex-only (`REX_BLOCK`). A page a Claude Code, Codex or opencode agent opens itself binds through the session id they export (`CLAUDE_CODE_SESSION_ID`, `CODEX_THREAD_ID`, `OPENCODE_SESSION_ID`) and works in any terminal; Devin, Freebuff and omp export none, so theirs binds through the harness process above the command, whose pid the hook, template or extension reported.

## Tickets (beads)

`bd` (Brewfile on Mac, native package manifest on Ubuntu) is the ticket store under trial; `.agent-local/tickets/` stays canonical until beads earns the slot.
- Init is `bd init --skip-agents --skip-hooks --setup-exclude`: a plain `bd init` rewrites AGENTS.md and installs agent hooks (the one-writer rule), and `--stealth` writes the *global* gitignore, which would hide `.beads/` in every repo. `.git/info/exclude` carries `.beads` instead.
- `.beads` is a symlink to `.agent-local/beads/`: per-checkout state that dies with the worktree like the rest of `.agent-local/`.
- Board: `av board` opens the one board, a client built from `av/web/` that reads every registered repo's tracker as JSON and updates in place; a watcher writes `.agent-local/av/board/snapshot.txt` on `bd` changes. It shows the tasks as columns, a list or a dependency graph, and shows a bead's `spec_id` ticket file in its drawer.
  Each task shows one state (Ready, Starting, Waiting on X, Claimed outside the board, Working, Needs you, Failed, Stopped, In review, Done, Cancelled) and only the actions that state allows, each with a tooltip saying what it changes; `skills/av/SKILL.md` ("Open the beads board") describes them, the agent each started task runs and the harnesses it can run.
  An agent that works on a bead outside the board keeps using `bd` itself (`skills/av/SKILL.md`: claim, note, close); no hook writes a bead.
  `av tb` lists the repository's live tasks and takes one over for the agent session it runs in (`skills/av/SKILL.md`).
  The step buttons that claimed, closed and unclaimed a bead are gone, and so is the macOS `osascript` merge dialog.
  Start runs the task's agent in the background over ACP, in its own worktree (`.worktrees/<id>`, branch `task/<id>`), with the run recorded in the bead's metadata; while the agent runs, the server touches the bead once an hour so the stale-claim sweep never releases it. Every write the server makes goes through `av/avlib/act/`.
  Merge needs the Merge dialog's Confirm and then the owner's passkey (WebAuthn with user verification, in Chrome), in a small window on `http://localhost:<shell port>`; register it before any agent runs, from the first Confirm, and it serves every board. After a merge the server ends the agent, removes the worktree and both branches, and fast-forwards the primary checkout (the first `git worktree list` names) with one `git pull --ff-only --no-rebase` only when that checkout is on the default branch (`origin/HEAD`, else `main`), the pull request merged into that branch, and no tracked file has a change; the dialog names whatever it left.
  `av board sweep` prints what needs attention (a merged pull request, a pull request closed unmerged or a landed `/todo` ticket on a live bead, a stale claim, a finished parent, a missing ticket file, old closed beads) with the `bd` command that fixes each, and runs none of them; the board lists the same under Attention. The board applies three of those fixes itself on each refresh (every `av board`, each watcher tick, and the av server's round over every board among its pages every 5 minutes, open or not): it closes a live bead whose pull request merged or whose ticket landed, when nothing keeps it open, and releases a claim with no update for 2 days. The close reason names the pull request or what landed, and the released bead gets a note saying the board released it; `bd reopen` or a new claim is the way back.
  `av board` filters the one board to its repo and `av board --all` shows it whole; an older per-repo board address redirects to it. Third-party boards (beadside, Beadazzle, scotty) can sit behind `av page http://localhost:<port>` instead if the thin one ever falls short.
- `llm` and `repomix` (Brewfile): one-shot model calls an agent makes itself — a cross-model review pass, drift classification — and repo packing for such a prompt. `llm` can front the local llama.cpp server (`qwen-38 up`, `~/.config/io.datasette.llm/extra-openai-models.yaml`) or a keyed provider; skill scripts still never call a model themselves.

## Agent status and hooks

- `wezterm-notify waiting|error|done` flags the calling pane in either terminal (tint, tab color, badge, notification): orange needs input, red failed, green finished.
- Claude Code needs three hooks in `~/.claude/settings.json`: `Notification` runs `wezterm-notify waiting`, `StopFailure` runs `wezterm-notify error`, `Stop` runs `wezterm-notify done`. `harness/apply.py claude.notify` (run by `bootstrap.sh`) adds them without touching anything else.
- Codex: `notify` in `~/.codex/config.toml` runs `~/.local/bin/wezterm-notify-codex` (done only; `notify` has no approval or failure event). Approvals come from a `PermissionRequest` hook that `harness/apply.py codex.notify` adds to `~/.codex/hooks.json`; it flags only a foreground `codex --no-daemon` TUI, and Codex skips it until `/hooks` trusts it. An existing `notify` command keeps working chained after `--then`; the header of `wezterm/codex-notify.sh` shows both forms. Ask before replacing a `notify` that is already set.
- opencode loads the plugin from the link above once at service start: `opencode service restart` after linking.
- Which agent raises which flag, per terminal: the matrix in `PARITY.md`.
- `harness/` is the one writer of the keys this repo owns in agent configs, listed as data in `harness/managed.json`: Claude notify hooks, merge gate and `Read(~/.config/secrets/**)` deny; Codex merge gate, WSL lifecycle hooks and the Mac permission hook; the Devin CLI merge gate, attribution setting and `Read` and `Write` denies for the secret stores; OpenCode skill and secret-store rules and the gate plugin; the OMP gate and Herdr state extensions and config defaults; and in every agent, a `safety` part pointing it at cc-safety-net.
  A `lint` part runs `lib/tools/edit_check.py` after file edits: a PostToolUse hook in Claude and Devin, an extension link in every OMP profile, and a plugin link in OpenCode (`opencode service restart` after linking); Codex is not wired yet.
  Extra profiles a pack launches (a gateway `CLAUDE_CONFIG_DIR`, a separate OMP agent directory) are listed in the pack's `harness/profiles.json`, linked into `~/.config/bootstrap/harness.d/`; they get the Claude keys and the OMP gate, safety, lint and Herdr links once their directory exists (created up front when the agent is installed), never the OMP defaults.
  Their `skills` directories get the shared skill links from `utils/lib/skills.sh`, like the roots in `config/skillshare.yaml`.
  Devin's `unattended` part runs `skills/hooks/unattended-prompt.py` when an approval prompt is about to show: a prompt has no timeout, so one nobody is there to answer (the Mac idle, or that session not written to, for ten minutes; `UNATTENDED_PROMPT_SECONDS` sets another span) is refused with what the agent should do instead. Mac only: the WSL part list does not name it.
  Beside every gate runs `skills/hooks/worktree-guard.py` on the file-edit tools: it blocks a write in the primary checkout while it is on main, and exempts `.agent-local/` and `.handoff/` there.
  A hook script this repo deletes has no removal pass to fall back on: the agent config that still names it is one hook that cannot run, and that cleanup went when every machine's apply check came back clean.


- cc-safety-net (https://github.com/kenryu42/cc-safety-net) blocks destructive git and filesystem commands and secret reads in every agent, beside the merge gate.
  It is one npm install under `~/.local` (`guard_install` in `lib/shell/common.sh`, run by `bootstrap.sh` and the WSL setup); it follows npm's `latest` tag, so a release is taken only by `dt guard update`, which re-syncs the rulebooks and proves the guard still blocks.
  The `safety` parts write a hook running `~/.local/bin/cc-safety-net hook --<agent>` for Claude, Codex and Devin, and link its package entry into the OpenCode plugins and OMP extensions folders; its own installer and `doctor` are not used.
  Claude and Devin run a tool call whose guard hook failed to start, so their `safety` part also registers `skills/hooks/safety-check.sh` on SessionStart: it runs the guard once on a command it must block and, when it does not, tells the session to warn you (a warning by choice, not a block).
  Codex has no such check, because it skips a hook it has not been shown in `/hooks`.
  `config/cc-safety-net/policy.json` links to `~/.cc-safety-net/policy.json` and adds `~/.config/secrets`, `~/.config/sops` (the age key that unlocks the stores) and `~/.secrets` to its built-in `.env`, SSH and cloud-credential rules.
  It also denies `~/.config/manicode/credentials.json`, where the local Freebuff build keeps its sign-in token.
  Its `allow_paths` exempts `repo.key`, `event.key` and `lane.key` under `~/dotfiles` so `secret.ext-pattern.key` does not block those `av/` JavaScript property names; real `.key` files and paths outside `~/dotfiles` stay blocked.
  `config/cc-safety-net/rules/` holds two rulebooks.
  `gh-gate` blocks `gh pr merge` and `gh pr review --approve|-a`, a second layer behind `skills/hooks/merge-gate.py`, which stays the policy authority, and `gh gist create` and `gh repo delete`, which nothing else covers.
  Both guard agent tool calls, and both are unchanged by the board's Merge button: agents still cannot merge.
  A merge from the board is the owner merging, by the owner's own confirmation and not by an agent: the av server makes the gh merge call for that one confirmed pull request only (`av/avlib/act/`), and a page script, a forged message or a post from outside av's panel merges nothing.
  A confirmed click in the panel is not enough by itself, since a local process can post what the panel posts: the merge also needs the owner's passkey, an assertion over a challenge the server issued for that pull request, which an agent cannot make.
  `misc` holds the rules for other commands: `security find-generic-password|find-internet-password -w|-g` and `security dump-keychain`, which print keychain secrets into the transcript.
  It uses version 1 rules, which expand joined short options (`-ws`); version 2 rules compare whole tokens and miss them.
  cc-safety-net's shell tokenizer also catches what the gate's regex does not (`gh.exe`, quote-split names); the gate alone covers the REST and GraphQL merge routes and `-R` before `pr`.
  `guard_rules_sync` in `lib/shell/common.sh` copies them to `~/.cc-safety-net/rules/` on each bootstrap run and each `dt up` of the `git` or `agent-links` component; it is a copy, never a link, because cc-safety-net ignores a symlinked rule file without a word.
  It turns a linked rule file back into a real one, and dt reports a rulebook copy that differs from the repo's.
  Each `rulebook.json` is refreshed on every run; an existing `rule.json` keeps the user's own entries and gains the repo's rulebooks it does not list yet, so one added after a pull goes live (the status probe reports a rulebook that is still unlisted).
  Gaps, by design of its exact-token rules: `gh -R o/r pr merge` is missed (an unknown option does not consume its value, so the rule fails open), and REST `gh api .../pulls/N/merge`, GraphQL merge mutations and `git push` to a protected branch cannot be expressed.
  Those stay with the merge gate, and an invalid `rule.json` silently turns the rules off, which only the status probe notices.
  The same `-R o/r` form of `gh gist create` and `gh repo delete` is missed too, and no second layer covers those.
  `dt` checks that it blocks a probe (`git reset --hard`, then one command per rulebook: `gh pr merge 1`, `security dump-keychain`), because a missing guard lets every command through silently.
  `python3 harness/apply.py --check` reports drift, `--dry-run` previews and no argument applies; `bootstrap.sh` applies every part on each run; WSL applies `omp.defaults` on every run and the notify parts with `--agent-hooks`.
  Codex `config.toml` `notify` is checked, never written.
  `windows/install-wezterm.ps1 -AgentHooks` reads the Windows entry of the same file.
- Devin's user config has top-level `attribution: false`, owned by `devin.attribution` in `harness/managed.json`.
  This suppresses generated attribution in commits and PRs, matching the repository's commit-message policy.
  To change only this setting, run `python3 harness/apply.py devin.attribution`; add `--check` to report drift without writing.
  Start a new Devin session after changing it so the session loads the updated setting.
- Devin's user config has `read_config_from.opencode: false`, owned by `devin.imports` (Mac): Devin reads OpenCode's V2 `mcp.servers` map as one server named `servers` that fails on every start.
  Its own servers come from `~/.config/devin/mcp_config.json` and each registered repo's `.devin/mcp_config.local.json`.
- OMP config defaults are the `omp.defaults` part of `harness/managed.json`: set with `omp config set` only when missing, existing values win, in `~/.omp/agent` only; a pack's profiles keep the pack's own config.
  Read-only presence checks require Mike Farah yq >=4.47.1 for spec-correct YAML merge aliases.
  A missing or incompatible parser, or invalid YAML, reports a conflict without config writes.
  `modelRoles.default` needs the Anthropic `/login`; `browser.enabled` is off because `agent-browser` replaces OMP's Puppeteer tool; `task.maxRecursionDepth` `0` means no subagents; `eval.tools.enabled` is off because `bash` and `python3` cover scripted work without OMP's persistent kernel (about 560 tokens of tool schema per turn).
  - Why the lean tool set: measured on the gateway profile with `utils/tools/harness_probe.py`, about 15% fewer first-turn tokens (1.6k, excluding `~/AGENTS.md`), and the three-task eval still passed 3/3.
    `grep`, `glob`, `fetch`, `web_search`, `ask` and skills stay on; `--no-skills --tools read,bash,edit,write` is the per-session leaner variant (about 27% fewer).
  - Dropping the gateway profile's `chrome-devtools` MCP entry and `browser.enabled` cut its first turn from 10.7k to 9.4k tokens (about 12%); the MCP entry is not managed.

## VS Code

- Install every id in `vscode/extensions.txt`; never remove one.
- `vscode/settings.json` and `keybindings.json` are copied into `~/Library/Application Support/Code/User/` only when missing; an existing file is the user's.

## Obsidian

`obsidian/` holds only authored config; plugin code and the theme are installed by Obsidian itself.

Seeding a vault:

1. Copy into `<vault>/.obsidian/`, filling only what is missing: `appearance.json`, `core-plugins.json`, `community-plugins.json`, `snippets/*.css`, `plugins/<id>/data.json`. A private repo's `obsidian/` overlays the same paths.
2. Copy `obsidian/vault.gitignore` to `<vault>/.gitignore` (append missing lines if one exists) and `git init` if the vault is not a repo.
3. Open the vault once. Settings > Appearance: install theme `AnuPpuccin` and pick it. Settings > Community plugins: Obsidian installs every id in `community-plugins.json` when asked; `obsidian-excalidraw-plugin` is per vault and not listed.
4. In `plugins/obsidian-git/data.json`, leave auto-sync off in a vault that already has files, and `disablePush: true` until the vault has a remote.

Register and seed a Mac vault with `dt vault add <vault-path>`.
It fills missing settings and preserves differing files; `--update` explicitly refreshes shared settings.
Use `dt vault capture <vault-path>` to copy reviewed vault changes back into `obsidian/`, and `dt vault remove <vault-path>` to unregister without deleting the vault.
`dt` reports registered vault drift and missing shared settings.

Rules:

- Files are copied, not linked: a vault must hold real files to work on mobile.
- Vault-local, never seeded or copied back: `app.json`, `workspace*`, `bookmarks`, and the obsidian-git sync keys listed by `GIT_SYNC_KEYS` in `lib/shell/vaults.sh`.
- Pulling a change back from a vault means copying the edited `data.json` or snippet into `obsidian/` and reviewing the diff.
- `snippets/AnuPpuccin-extended-colorschemes.css` is from the AnuPpuccin repo; snippets have no in-app install, so it stays tracked.

Per-project notes store (optional):

One vault holds the agent notes for every project, one folder per repo: `~/notes/<repo>`.
Register it once with `dt vault add ~/notes`; a vault per project also registers cleanly, because the project folder names differ.

- The primary checkout reaches its folder through a symlink, never a copy: `mkdir -p .agent-local && ln -s ~/notes/<repo> .agent-local/notes`.
- The link points inward, so Obsidian indexes only real files under `~/notes`; `.agent-local/` is in the global `git/ignore`, so the link is machine-local state that no clone carries.
- Worktrees resolve through the primary: `notes-store-check` checks the link of the first entry in `git worktree list`, so a worktree needs no link of its own; `skills/onboard/SKILL.md` step 0h creates the link and names the target in the repo's `AGENTS.md`.
- Only `notes/` mirrors the vault. `plan/`, `tickets/`, `handoff/` and `memory.md` stay local, and `skills/memory/SKILL.md` reads and writes the store only on request.
- `git clean -xdf` deletes the link and leaves the vault; a real `.agent-local/notes` directory is a second, silent copy, so replace one only after checking where its notes went.

## Agents and skills

- `~/dotfiles/skills` is the shared skills tree tracked in this repo.
  Native consumers use per-skill links; private definitions stay in their owning packs and approved native roots.
  Skills and terminal config use the same branch and PR workflow; there is no separate skills checkout to update.
- skillshare (https://github.com/runkids/skillshare) makes those links: Brewfile on Mac, `wsl/packages.tsv` on WSL (0.28.2 or newer), a GitHub release download on Windows (unverified).
  Its config is `config/skillshare.yaml`, linked to `~/.config/skillshare/config.yaml` by bootstrap ([Links](#links)); it is hand-written, and `skillshare init` must never run here: it syncs into every tool it detects and points `sources.agents` at `~/dotfiles/agents`.
  `skills/.metadata.json` pins the upstream skills; each pinned `skills/<name>/` (none today) is the gitignored install `utils/lib/skills.sh apply` makes from it, and `dt` reports link and pin drift through `utils/lib/skills.sh status`.
  Audit with `skillshare sync --dry-run`, repair with `skillshare sync`; procedures and the forbidden commands are in `skills/sync/SKILLS.md`.
- After skills and private config are in place, reconcile skill links and native MCP bindings using `docs/secrets-summary.md`.
  Bootstrap does not run the legacy MCP generator; do not overwrite scoped native entries with a bulk sync.
  A definition with `"scope": "repo"` is the exception: `harness/repo_mcp.py` renders it into the project MCP files (`.mcp.json` for Claude and OMP, `.devin/mcp_config.local.json`, `opencode.json`) of every repo registered with `dt repo add <dir>` (links in `~/.config/bootstrap/repos.d/`), adds those paths to the repo's git exclude file, and touches only the store's server names; a file the repo tracks is skipped.
  Such a server belongs in no user-scope config, so a personal repo never loads it; `dt repo remove <dir>` takes the files back out.
  `dt` (the `packs` component) reports one that a user-scope config still declares, and a rendered command that is missing or launches through `uvx` or `npx`, which fail offline once their cache is emptied.
- OpenCode CLI `2.2.3` or newer, installed through the upstream per-user installer under [Apps](#apps), not Homebrew.
  `~/.config/opencode/opencode.json` uses native V2 shapes; convert a V1 `provider`/`agent`/`tools` entry only when it has a V2 equivalent:
  - `mcp.servers.<name>` with `disabled`, never `mcp.<name>` with `enabled`. `opencode mcp list --print-logs` must show the servers and no warnings.
  - Top-level `permissions` rules, in this order, existing rules kept: `external_directory * ask` (V2 allows it by default), the `~/dotfiles/skills/*` `external_directory` and `read` allows, `shell git push * deny` (a deny that saved approvals cannot override), then one `deny` per MCP tool glob that is off by default.
  - No `agent.build` block restating V2's allow-all base policy, and no `tool_output` or `compaction` overrides: no eval backs them (arXiv 2602.11988: extra context files raised cost over 20% without raising success).
  - Tool-managed `provider.ollama` stays in V1 shape; V2 does not accept mixed shapes inside one provider entry.
  - Windows: the same file on the Ubuntu side, or a named gap in `PARITY.md`.
- Ask the agent to run `/sync hooks` to reconcile Git guards and native hooks for installed harnesses; skillshare does not install hooks.
- Browser automation is the `agent-browser` CLI (Brewfile; `wsl/packages.tsv` on Linux), driven through the `browser` skill; no browser MCP server in any coding harness.
  It uses the installed Chrome; run `agent-browser install` only where Chrome is absent. `agent-browser doctor --offline --quick` checks the install.
  opencode gained nothing measurable (`utils/tools/harness_probe.py`: 16.3k to 16.2k first-turn tokens) because its MCP tools were already denied and routed through Code Mode; the win there is no Node MCP process or spare Chrome per session. Harnesses that load MCP schemas directly drop ~17k tokens per turn.
  Claude Desktop has no shell, so it alone binds `agent-browser mcp --tools core`.
  Windows native shells: install the official `agent-browser-win32-x64.exe` release asset as `%USERPROFILE%\.local\bin\agent-browser.exe`, verify its GitHub release SHA-256, and add that directory to user PATH.
  WSL: run `agent-browser install` for Chrome for Testing; its NSS and audio dependencies are in `wsl/packages.apt`. Verify an actual `open` and `snapshot -i`; the quick doctor can miss missing shared libraries.
  WSLg supports `--headed`. The SSO path is a separate Linux profile, `--headed --profile <private-linux-directory>`, signed in by the owner when needed; it does not inherit Windows Chrome authentication.
  Native Windows public-page automation is verified. Named Windows profile copying timed out on 0.41.0, so Windows SSO reuse remains unverified (see `PARITY.md`); do not export cookies or open a remote-debugging port as an automatic fallback.
- Web platform guidance for the `ui` skill is the `modern-web-guidance` CLI (https://github.com/GoogleChrome/modern-web-guidance, Apache-2.0): about 200 guides and a local search index, offline once installed.
  It is one npm install under `~/.local`, pinned by `MWG_VERSION` in `lib/shell/common.sh` (`mwg_install`, run by `bootstrap.sh` and the Linux setup); `dt` reports a missing install or another version, and `dt setup` installs the pin.
  A bump is an edit to `MWG_VERSION` in a PR, to a release at least 7 days old.
  Its upstream skill and agent plugins are not installed: they run `npx modern-web-guidance@latest` on every query, so nothing stays pinned, and add a second always-on frontend skill beside `ui`.
  It sends each search query, guide id and the detected agent to Google unless `DISABLE_TELEMETRY=1`, which `zsh/zshrc` and `linux/zshrc` export; a harness started outside those shells does not get it.
- `gh` has two accounts on the reference machine; details in `~/.agent-local/memory.md`, never here.

## Secrets

- Secret names live in the stores themselves; nothing else declares them. Values are in `~/.config/secrets/{work,personal}.env` (dir 700, files 600), and `secrets edit <work|personal>` creates a missing one.
  A tool reaches a credential through a binding in `~/.config/secrets/bindings.toml` (store, env map, allow list); `secrets run <binding> -- <command>` delivers it.
  On Mac each file is encrypted in place with sops (`secrets encrypt <work|personal>`) and unlocked by the age key at `~/.config/sops/age/keys.txt`, which never prompts; the key belongs to this machine, and any copy stays under `~/.config/sops/`, where agents cannot read.
  `secrets lint` checks the setup, `secrets describe` shows how a tool gets a variable, and `secrets edit` changes a value.
  On WSL, `bootstrap-wsl.sh` installs sops and age from `wsl/packages.tsv`, so `secrets encrypt` seals a store there too.
  Never print a value.
- MCP server list in `~/.secrets/mcp.json`, private drop-ins in `~/.secrets/mcp.d/*.json`; template at `~/dotfiles/skills/sync/references/mcp.example.json`.
  Servers using `${VAR}` references must declare `credentialSource: "work"` or `"personal"`.
- Consumers, including existing GUI MCP bridges, load only named variables via `~/dotfiles/lib/credential_exec.py`; do not source either file into the global shell.
  There is no personal-to-work fallback, and existing Codex policy is unchanged.

## Private config

Employer or personal setup lives in a separate private repo with its own `BOM.md`.
Read it after this one; it may add Brewfile lines, links, Obsidian overlays and secret names.
Today that is the "pack" registered in `~/.config/bootstrap/packs.d/`.

## Deliberately not here

- No `cc`/`co` aliases that skip permission prompts.
- No Homebrew cleanup or zap: this repo only adds.
- No tracking of iTerm2's plist, OMP sessions or window state.
- No macOS defaults beyond the six above: key repeat, Finder, Dock and screenshot settings are taste, set by hand.
- No keyboard remapper (Karabiner) or window manager (AeroSpace, Rectangle); macOS tiling covers window snapping.
- No shell extras that overlap what is here: fzf owns history search, mise owns per-directory env; `bat`, `eza` and `lazygit` are taste.
