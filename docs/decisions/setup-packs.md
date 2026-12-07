---
tags: [decisions, setup, packs]
---
# Decisions: setup and packs

## DRY-009 - No version pins or download scripts for Homebrew tools (2026-11-01)

A pin needing a PR per bump is the wrong tool.
OMP not pinned either - 18.15.0 ran gateway profile, model routing and merge gate unchanged after claiming newer changed the profile format.
`bootstrap.sh` installs latest when missing; `omp update` moves it.

## DRY-010 - One-time setup gets no wrapper CLI (2026-10-27)

Once reconciling after a pull recurs (`dt` owns it), the "one-time" premise died.
Facts go in `BOM.md`; the agent handles stale state.
A platform adapter may mirror bootstrap's flags to bridge OS boundaries; `dt` is now the entrance.
[DRY-024](#dry-024---dt-owns-every-command-after-first-install-2026-11-12) moves the setup rerun and the admin actions into `dt`.

## DRY-015 - Packs stay permanent (2026-10-22)

`utils/lib/packs.sh` and `work_template/` are Helm-chart-style integration for work-specific layering.
Base is generic, packs graft on.

## DRY-017 - secret-name templates retired (2026-11-12)

The base `secrets/*.env.example`, the pack `secrets/*.example` overlays, `utils/lib/secrets.sh` and `bootstrap.sh --secrets` declared names a second time next to the store, which already holds them.
A store's names now come from the store, and a tool's needs from a binding in `bindings.toml`; `secrets edit` creates a missing store.
Pack overlay links an earlier run made are pruned, and a pack's own `secrets/*.example` files are no longer read.


*See also: [decisions index](../decisions.md)*

## DRY-018 - Installed files live in bin/ and config/, not utils/ (2026-11-09)

The `agents/` and `git/guard/` folders mixed internal helpers with files linked into the user's home.
`bin/` holds scripts linked into `~/.local/bin` or used as git hooks, `config/` holds linked rule and policy files.
`utils/` holds the internal helpers that are never copied out: `utils/tools/` (Python tools such as `dt`) and `utils/lib/` (the shell libraries `bootstrap.sh` sources).
A root `config/` shadows `wezterm/herdr/config.py` for mypy, so `pyproject.toml` sets `mypy_path`.
Link names under `$HOME` do not change.
Rejected: keeping everything under `utils/` (it mixes shipped and internal files).

## DRY-020 - Root bootstrap scripts stay at the root (2026-11-09)

`bootstrap.sh`, `bootstrap-wsl.sh` and `bootstrap.ps1` are the commands typed on a fresh machine, and over 80 files name them.
Moving them has a wide rename cost and a worse first-run line.
Rejected: moving them under `bin/` or `scripts/` (the rename touches every doc, test and hook that names them, and the first command gets longer).

## DRY-021 - Shell scripts stay shell, not Go or Rust binaries (2026-11-10)

Not now: the command interface stays a shell script, and logic that outgrows shell moves to Python in `utils/tools/`.
Evidence, all counted at base 521c7182:
- The repo ships 52 shell scripts outside `skills/` and `tests/`; the largest is `bootstrap.sh` at 321 lines, and none is past 330.
- 25 of the 108 commits that touched a `*.sh` file have a subject starting with `fix`; `bootstrap.sh` has 3 such fixes in 32 commits.
- Python has 47 `fix` subjects in 203 commits, so the bug rate per commit is about the same in both languages (23% and 23%).
- The `fix` counts match commit subjects starting with `fix` only, so they are a rough measure.
- The shell and Python rates come from code bases of different size and kind (4849 vs 44644 lines), so the comparison is indicative only.
- 51 of 52 scripts have their file name without `.sh` in a test file under `tests/`, `harness/tests`, `wsl/tests`, `windows/tests`, `wezterm/tests` or `iterm2/tests`; 41 of 52 by full file name under `tests/` only.
- Shellcheck runs in pre-commit.
- The repo has no `go.mod`, no `Cargo.toml`, no git tag and no release, so a compiled binary adds a release pipeline, per-target artifacts (Mac arm64, Linux x64 and arm64 for WSL, Windows), signing and a download step in bootstrap that [DRY-009](#dry-009---no-version-pins-or-download-scripts-for-homebrew-tools-2026-11-01) rules out for tools Homebrew ships.

Strongest case for binaries: a typed language removes quoting, unset-variable and word-splitting bugs by construction, and one static binary per target would remove the dependence on the shell and coreutils versions on each OS.
That case is real for a script with branching logic, but no script here has the fix history to pay for a release model, and an agent edit would need a rebuild before every test.
Reopen when one shell script passes 400 lines with 5 or more `fix` commits in a year, or when the repo starts cutting releases for another reason; port that script to Python first, then to a binary only if Python startup or distribution is the problem.
Rejected: a Go or Rust rewrite of the shell scripts (the evidence shows no script that justifies a build, signing and download path).

## DRY-024 - dt owns every command after first install (2026-11-12)

Extends [DRY-010](#dry-010---one-time-setup-gets-no-wrapper-cli-2026-10-27): `dt` was the entrance, but a setup rerun was the bootstrap script and the pack, repo, vault and hook actions were its flags, so there were two CLIs to learn.
A new machine runs one root script once (`./bootstrap.sh`, `bootstrap-wsl.sh` or `bootstrap.ps1`; [DRY-020](#dry-020---root-bootstrap-scripts-stay-at-the-root-2026-11-09) keeps them at the root), and every command after that is `dt`.
`dt setup` reruns the platform's script with its full-run options, and `dt pack`, `dt repo`, `dt vault` and `dt hooks` are the admin actions.
The bootstrap flags for those actions are removed, not kept as aliases, and `tests/dt/manifest_test.py` fails a component hint or title that names a bash bootstrap script.
A bootstrap run ends with `dt up --record`, which stamps each component whose check passes.
Before that, a new machine showed every owning component as never applied, and the first `dt up` reran most of the setup.
`dt` stays the only writer of the ledger; bootstrap reaches it by calling `dt`.
`dt` only routes: the logic stays in the shell libraries ([DRY-021](#dry-021---shell-scripts-stay-shell-not-go-or-rust-binaries-2026-11-10)), with the admin actions in `utils/lib/admin.sh`.
A new setup or admin action is a `dt` subcommand over a library function, never a bootstrap flag; the scripts keep only options for the full run.
Two things stay outside `dt`: `secrets` is its own CLI ([DRY-017](#dry-017---secret-name-templates-retired-2026-11-12)), and native Windows has no `dt setup`, so `bootstrap.ps1` keeps its switches as the platform adapter DRY-010 allows and runs the `dt` verbs in WSL.
Rejected:
- `dt` does the first install: it needs `python3` and is not on PATH until bootstrap links `~/.local/bin/dt`, so it would need a bash shim that installs Python first, which is bootstrap under another name.
- `dt` subcommands that forward to bootstrap flags, with both kept: two names for one action.
- Bootstrap stamps every component when it exits 0: the ledger would claim what no check verified.

## qwen-38 is an inference endpoint, not a remote development host (2026-11-16)

`qwen-38` runs llama.cpp as an OpenAI-compatible model endpoint. Coding clients connect to that API; the server does not launch OpenCode or host remote development sessions.

## Windows defaults to native PolyStrata (2026-11-17)

On an RTX 4070 Ti SUPER, native PolyStrata measured 118 tok/s for short output, 3518 tok/s reading the long prompt and 8.4 s TTFT.
PolyStrata in WSL measured 96 tok/s, 2894 tok/s and 10.2 s; WSL llama.cpp measured 71 tok/s, 2149 tok/s and 15.3 s.
Windows uses native PolyStrata for `qwen-38` and retains WSL llama.cpp as `qwen-38-llama`; Mac and non-WSL Linux remain on llama.cpp.
WSL mirrored networking keeps the server on loopback while allowing WSL clients to use the shared endpoint.
Tailscale Serve publishes the loopback-bound API to the tailnet over HTTPS, and the client bootstrap stores a per-user HTTPS Tailscale hostname as the endpoint.
The inference host's tailnet policy must grant only intended clients access to TCP 8443 (or the selected port); a broad allow-all grant must be removed or replaced because grants are additive.
Model installation remains opt-in; all normal bootstraps reconcile the small client profile without downloading model weights.

## qwen-38 uses llama.cpp, not Ollama or Docker Model Runner (2026-11-09)

The model is a Qwen3.8-35B-A3B MoE: 14.7 GB of weights but 3B active parameters, so a 64 GB Mac generates at interactive speed and the dense 27B alternative would not.
llama.cpp is used directly because it takes the MTP draft head as a speculative-decoding model, the repo's own chat template, q8_0 KV cache and `--sleep-idle-seconds`; Ollama's Modelfile exposes none of those for this GGUF.
Docker Model Runner is rejected: it wraps llama.cpp but adds a Docker Desktop dependency that `BOM.md` keeps off machines by license, for no extra control.
The download is a pinned, sha256-checked `curl` of three files, not `hf download`: stdlib and curl only, resumable, and a re-uploaded repo cannot change what runs.
The port, model id and context live once, in `llm/provider.json` (merged by `harnesslib.py` as `opencode.provider` through a `{"@file": ...}` leaf in `harness/managed.json`), which `harness/apply.py` writes and `llm/local_llm.py` reads; `codex.provider` and `omp.provider` derive their entries from that same spec.
Windows runs the same model in WSL2, next to opencode, not as a native Windows server: the repo keeps agents and dev tools in Linux, localhost needs no firewall rule or mirrored networking, and one Python launcher serves both hosts.
The 128k context is kept on every host because the q8_0 KV cache is only about 1.6 GiB there; the weights and compute buffers are what overflow a 16 GB card, so `--fit` spills expert layers to RAM (the model has 3B active parameters) instead of shrinking the context or moving the KV cache off the GPU.
The MTP head (speculative decoding, 1.5-2 GiB) is only on hosts with room: on a Mac emulating a 24 GB machine's Metal budget, the memory it added pushed 4 expert layers to the CPU and decode fell from 54 to 13-20 tok/s, while dropping it kept everything on the GPU at 40+ tok/s.
So the 24 GB Mac and the CUDA tiers run without it, and only the 32 GB-and-up Mac tier uses it.
Rejected: a smaller 27B dense quant for the 16 GB card before the spill is measured; a per-host context limit; a Q4_0 MTP head for tight tiers (its 1.1 GiB still forces a spill).

## Gitleaks is built from source on arm64 CPUs without LSE atomics (2026-11-20)

Gitleaks 8.30.1 took 45.5 s to scan an empty staged diff on the Pi 400, so every commit there waited on the secret scan.
Release binaries from 8.22.0 on are built with the `gore2regex` tag and run RE2 as WebAssembly through go-re2 and wazero.
go-re2 1.9.0 turns on the wasm threads feature, and wazero 1.9.0 compiles a module with threads on arm64 only when the CPU has LSE atomics; without them it interprets the module.
The Pi 400's Cortex-A72 is ARMv8.0 and has none (`atomics` is absent from `Features` in `/proc/cpuinfo`), so each start interprets RE2 while it compiles the 222 default rules.
A build without the tag uses Go's `regexp`, starts in under a second on an emulated Cortex-A72, and holds no `wasilibs/go-re2` string, which is how `linux_probe` tells the two builds apart.

`linux_install_packages` therefore builds the newest release from source on such a CPU (`linux_gitleaks_source_install` in `linux/lib/packages.sh`) and refuses a WebAssembly build it finds there.
The Go toolchain comes from https://go.dev/dl/ and is checked against the SHA256 that list publishes.
It and its caches live in a directory under `~/.cache` that is removed when the build ends.
Every other host keeps the release binary.

The table holds median seconds for the hook's call (`gitleaks git --pre-commit --staged --redact --no-banner`), three runs each, in an arm64 Ubuntu 24.04 container on an M4 Max.
The two Cortex rows are QEMU user-mode CPUs, which run slower than the hardware: the emulated A72 took 80 s where the Pi took 45.5 s.
Compare builds within a row group, not one CPU with another.
The Pi was not reachable while this was measured, so timings on the board are still to be taken.

| CPU | Build | Empty | Typical, 72 lines | Large, 1,902 lines | Bulk, 30,086 lines |
|---|---|---|---|---|---|
| Cortex-A72, no LSE (emulated) | release 8.30.1 | 79.7 | 94.5 | 72.2 | 131.0 (one run) |
| | source 8.30.1 | 0.45 | 0.41 | 0.56 | 2.32 |
| | release 8.21.4 | 0.52 | 0.57 | 0.61 | 2.04 |
| Cortex-A76, LSE (emulated) | release 8.30.1 | 4.52 | 4.25 | 4.29 | 3.92 |
| | source 8.30.1 | 0.38 | 0.41 | 0.83 | 1.88 |
| | release 8.21.4 | 0.54 | 0.39 | 0.46 | 1.05 |
| M4 Max (native) | release 8.30.1 | 0.51 | 0.76 | 0.76 | 1.48 |
| | source 8.30.1 | 0.08 | 0.08 | 0.15 | 0.56 |
| | release 8.21.4 | 0.09 | 0.06 | 0.10 | 0.81 |

Typical and large are sized after this repo's median and 99th-percentile commit by added lines over the last 400 commits on `main`.
Peak memory on the emulated A72 was 116 to 150 MiB for the release build and 63 to 88 MiB for the source build.

The same nine fixture checks pass on all three builds, and on the source build under the emulated A72.
Nothing staged passes with a finding in history, and a clean staged file passes beside unstaged and untracked findings.
A staged finding exits 1 and the output holds no token; with `-v` the secret prints as `REDACTED` and only the staged file is reported.
The hook entry passes no `-v`, so a blocked commit prints `leaks found: 1` with no file or rule.

In a 4-CPU, 4 GiB arm64 container reporting a Pi 400's `cpuinfo`, the installer built 8.30.1 with Go 1.27.4 in 108 s, 73 s of it in `go install`.
The build peaked at 374 MiB of anonymous memory and 1.1 GiB of disk under `~/.cache`, and left nothing behind.
A Pi 400 has four slower cores, so expect several minutes there.

Rejected:

- Release 8.21.4, the last on Go's `regexp`: its assets carry no digest in GitHub's API, which the installer requires, and it lacks 20 of the 222 default rules, among them `anthropic-api-key`, `anthropic-admin-api-key`, `perplexity-api-key`, `notion-api-token`, `1password-secret-key` and both `aws-amazon-bedrock-api-key` rules.
  No rule was removed in between.
- Ubuntu's package: 8.16.0 on 24.04 and 26.04, below the 8.20.0 floor and without the `gitleaks git` command the hook calls.
- Kingfisher: a second scanner and rule set on one host, for a cost that rebuilding the same version removes.

Upstream, https://github.com/gitleaks/gitleaks/issues/2017 asks for release builds on Go's `regexp`, and wazero's `main` branch still requires LSE atomics for threads.
Drop the source build once a Gitleaks release starts quickly on such a CPU.

### qwen-40 serves Qwen4 on Windows while qwen-38 stays on Qwen3.8 - 2026-12-06

Windows serves the OS-Software Heretic-v2 abliterated Qwen4-35B-A3B UD-Q2_K_XL two-shard quant through pinned PolyStrata v0.2.20-poly.11 on port 8090.
Mac and non-WSL Linux keep Qwen3.8.
The two-shard layout keeps a 16.16 GB trunk on the 4070 Ti SUPER and an 11.52 GB n-gram shard in the 63.1 GB host RAM, which is why a Qwen4 quant larger than the old 14.7 GB file still fits.
Measured on this host: 124.8 tok/s decode on a 222-token edit turn, 3,886 tok/s prefill and 6.9 s TTFT on a 26,920-token prompt, 1,876 tok/s prefill on a fresh 128,336-token prompt with no OOM, 15,209 MiB peak VRAM and 44.8 GB host RAM in use.
Full-context TTFT was 68 s, above the 15 s target for shorter prompts; this is recorded as a miss, not corrected by an estimate.
The 2-bit-style tier was chosen over a 4-bit tier because the 4-bit trunk needs about 20 GB of VRAM and a 24 GB RAM floor.
The shards are downloaded into Windows local storage so the native engine never hashes or streams 27 GB through the WSL mount.
Rollback is `qwen-40 stop`, remove the link and pin file, then `qwen-38 up`.
