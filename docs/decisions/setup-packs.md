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
