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

## DRY-015 - Packs stay permanent (2026-10-22)

`utils/lib/packs.sh` and `work_template/` are Helm-chart-style integration for work-specific layering.
Base is generic, packs graft on.

## DRY-017 - `secrets/` stays beside `work_template/secrets/` (2026-11-09)

`secrets/*.env.example` is the base template that `utils/lib/secrets.sh` reads in place from the repo, while `work_template/secrets/*.example` is a pack overlay that `utils/lib/packs.sh` links into `~/.config/secrets/templates.d`; they have different owners and consumers, so merging would make the base name a pack.

Rejected: one merged folder; base is generic and packs graft on, so a merged folder would make the base name a pack.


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

## qwen-38 is llama.cpp behind opencode, not Ollama or Docker Model Runner (2026-11-09)

The model is a Qwen3.8-35B-A3B MoE: 14.7 GB of weights but 3B active parameters, so a 64 GB Mac generates at interactive speed and the dense 27B alternative would not.
llama.cpp is used directly because it takes the MTP draft head as a speculative-decoding model, the repo's own chat template, q8_0 KV cache and `--sleep-idle-seconds`; Ollama's Modelfile exposes none of those for this GGUF.
Docker Model Runner is rejected: it wraps llama.cpp but adds a Docker Desktop dependency that `BOM.md` keeps off machines by license, for no extra control.
The download is a pinned, sha256-checked `curl` of three files, not `hf download`: stdlib and curl only, resumable, and a re-uploaded repo cannot change what runs.
The port, model id and context live once, in the `opencode.provider` entry of `harness/managed.json`, which `harness/apply.py` writes and `llm/local_llm.py` reads.
Windows runs the same model in WSL2, next to opencode, not as a native Windows server: the repo keeps agents and dev tools in Linux, localhost needs no firewall rule or mirrored networking, and one Python launcher serves both hosts.
The 128k context is kept on every host because the q8_0 KV cache is only about 1.6 GiB there; the weights and compute buffers are what overflow a 16 GB card, so `--fit` spills expert layers to RAM (the model has 3B active parameters) instead of shrinking the context or moving the KV cache off the GPU.
The MTP head (speculative decoding, 1.5-2 GiB) is only on hosts with room: on a Mac emulating a 24 GB machine's Metal budget, the memory it added pushed 4 expert layers to the CPU and decode fell from 54 to 13-20 tok/s, while dropping it kept everything on the GPU at 40+ tok/s.
So the 24 GB Mac and the CUDA tiers run without it, and only the 32 GB-and-up Mac tier uses it.
Rejected: a smaller 27B dense quant for the 16 GB card before the spill is measured; a per-host context limit; a Q4_0 MTP head for tight tiers (its 1.1 GiB still forces a spill).
