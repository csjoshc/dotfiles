# dotfiles

Mac terminal configuration and native Windows Terminal/WezTerm frontends over WSL.
An agent sets up a machine by reading `BOM.md` and reconciling it against what is installed.
There is no installer to run; `bootstrap.sh` is a convenience for the deterministic parts.
This file adds repo rules on top of the inherited global `~/AGENTS.md`.

# Project Context

- **Stack:** Python (iTerm2 daemon and test harnesses; tooling in `pyproject.toml`), plus bash and Lua.
- Prefer package/app source directories.
- Commits must be blocked by pre-commit hooks running static analysis (e.g. `ruff`, `mypy`).
- **Do not read** these paths unless they are the direct subject of the task:
  `.venv/`, `venv/`, `env/`, `__pycache__/`, `*.py[cod]`, `*.so`,
  `.mypy_cache/`, `.pytest_cache/`, `.ruff_cache/`, `.tox/`, `.hypothesis/`,
  `.pytype/`, `.ipynb_checkpoints/`, `*.egg-info/`, `.eggs/`, `.uv/`,
  `htmlcov/`, `conda-meta/`, `dist/`, `build/`, lock files.
- Cursor users: see `.cursorignore` for indexing exclusions (separate from `.gitignore`).

## Git workflow

- Never push directly to a protected/default branch (`main`, `master`, `trunk`), even for trivial or corrective changes, even if the push would technically succeed (branch protection may not be configured to block it). Always create a branch and open a PR.
- This applies to agents and subagents equally - a "quick fix" is not an exception.

## Code comments

Same style as the global rules. History behind odd code earns a comment too, with an issue or file pointer.

# Engineering principles

Before writing code, in order:
1. Reuse: use what the repo, stdlib and platform already provide.
2. YAGNI: build only what was asked. Add an abstraction once it has a second real use.
3. DRY: dedupe repeated *knowledge* at the 2nd-3rd real use, not look-alike code.
4. SOLID: reshape only when a second real consumer or change pressure exists.
YAGNI wins over DRY/SOLID until then.
Prefer the smallest coherent change that is correct, readable, and complete.

Keep validation, error handling and auth checks at trust boundaries, even when they cost lines.
Touch only what the task needs; match existing style.
If requirements are ambiguous or conflict, state your assumption and ask before choosing.

## STANDARDS.md

- Global standards: `~/dotfiles/skills/STANDARDS.md` (index; topic files in `~/dotfiles/skills/standards/`)
- Project-specific: `./STANDARDS.md` (local, authoritative for this repo)
- Agents: read the matching topic file before blocking on architectural questions; use `standards/pre-flight.md` for blocker detection
- Workflow gates: read `~/dotfiles/skills/onboard/WORKFLOW_GATES.md` at session start and phase transitions.
- Planning-system IDs belong in commit messages and PR threads, never committed prose or code (see `STANDARDS.md`).

## Parallel work (git worktrees)

- **Do not** run two write agents in the same working tree. `git checkout` / `git switch` in one session moves `HEAD` for every session sharing that directory.
- Prefer one linked worktree per concurrent branch under `.worktrees/<slug>/` (must be gitignored), or a `treehouse get` lease.
- The primary checkout stays on `main`: never switch, checkout or `gh pr checkout` it off `main` without the user's approval.
- Bind each write session's cwd / workspace root to its worktree path - not the primary checkout.
- Write subagents must receive an absolute worktree path and must not `checkout` / `switch` in the parent tree. Read-only explore/review may share the parent tree.
- **No exception for quick, one-off, or corrective tasks.** A single `git checkout`/`git switch`/`git reset --hard` in the shared primary checkout is exactly as disruptive whether the task is large or small. If a task needs a different branch checked out, even briefly, cut a worktree for it.
- Prefer harness-native isolation when already present; otherwise `git worktree add`. Full playbook: skill companion `onboard/WORKTREES.md` (or repo docs that mirror it).

## What lives here

- Authored config, edit these: `wezterm/`, `iterm2/`, `warp/`, `obsidian/`, `zsh/`, `git/`, `nvim/`, `vscode/`, `claude/`.
- Runtime code, tested: `wezterm/lib/*.lua`, `iterm2/agent.py` and `iterm2/lib/`, `warp/lib/`, `wezterm/notify.sh`, `wezterm/opencode/`,
  `wsl/` (the Ubuntu side every Windows frontend attaches to; `bootstrap-wsl.sh` sets it up) and `windows/lib/`.
- Facts, read on setup or when asked what drifted: `BOM.md`, `Brewfile`, `vscode/extensions.txt`.
- Terminal behavior map and known gaps: `PARITY.md`.

## Rules

- iTerm2 and WezTerm are interchangeable: iTerm2 for maturity, WezTerm because it is native on Windows.
  A shortcut or behavior change lands in `iterm2/lib/iterm_profile.py` and `wezterm/lib/` in the same change, or it is not done.
  A gap one terminal cannot close is named in `PARITY.md`, never left implicit.
- Warp is opt-in on Mac and best effort: a behavior change updates `warp/lib/warp_config.py` or names the Warp gap in `PARITY.md`.
  `tools/terminal_bindings.py` rejects a shortcut behavior with neither a Warp record nor a Warp gap.
- Windows supports both Windows Terminal with WSL/tmux and native WezTerm with WSL. Frontend adapters own UI behavior; shared Linux process, lease and agent policies live in `wsl/`. Mac-only behavior is marked in `BOM.md`.
- Never commit third-party plugin code, themes, plists, sessions, secrets or planning dirs.
  One exception: `obsidian/snippets/AnuPpuccin-extended-colorschemes.css` (upstream copy, see `BOM.md`).
- Each tool keeps its own theme on purpose (Catppuccin terminals, AnuPpuccin Obsidian, Monokai Dimmed VS Code, Claude orange): the color says which tool is in front.
- Footguns live next to the code they protect; read the doc for an area (table at the end) before editing it.
- Line endings: `.gitattributes` and `.editorconfig` require LF, except CRLF for `.bat`/`.cmd`.

## New machine

Read `BOM.md` top to bottom and reconcile each section.
Ask before replacing a file that exists and differs; link or install what is missing without asking.
Say when an edit is already live on this machine through a link.
When reconciling an existing machine, follow `docs/operations.md#agent-assisted-settings-migration` before editing local settings or switching runtimes.

## Tests

Static analysis: `pre-commit run -a` (gitleaks, ruff, mypy, shellcheck); hooks block commits once `pre-commit install` has run.
`tests/run.sh` runs everything (bootstrap, iTerm2, Warp, WezTerm, then WSL suites); each `*_test.sh` also runs alone.
Every suite ends `pass`, `fail` or `skip <suite>: <reason>`; `--strict` turns a missing-prerequisite skip into a failure, so CI runs it that way.
`tests/live.sh` runs the installed-agent tests (`wsl/tests/*_live.py`) one module at a time, skipping a module when a tool it names is not on PATH; it is the only runner that executes them.
The WSL suite is Linux only (`wsl/tests/run.sh`, also CI); `windows/tests` needs PowerShell and runs on Windows by hand.
Terminal-agnostic tests go in `tests/`, never under a terminal's folder.
Runtime integration tests need mise and zsh; they use local synthetic Node installs, not downloads.
From WezTerm, use `env -u WEZTERM_PANE tests/run.sh`; the iTerm2 notification tests inherit that variable.
Tests cover runtime code; do not add tests for one-time setup steps.
Set `WEZTERM_TEST_PWSH` to a PowerShell executable to run the Windows argument and directory integration checks.
Without it, the Lua parity suite reports that PowerShell execution was skipped.
A change to Windows or WSL code is not done until `pwsh -File wezterm/tests/run.ps1` passes on Windows; nothing on the Mac can test the `wsl.exe` boundary.

## Notes
<!-- memory:start -->
- README: touch it only when an existing line becomes wrong; a new tool is just a Brewfile or
  BOM.md entry - the user calls README additions fluff (2026-10-14).
- One-time machine setup gets no second wrapper CLI or one-off knobs. A platform adapter may
  mirror the existing bootstrap entry point's standing status, dry-run and action flags to
  bridge the OS boundary; facts go in BOM.md and the agent handles stale state (updated 2026-10-27).
- No version pins or download scripts for tools Homebrew ships: declare them in the Brewfile and let
  `brew upgrade` move them. A pin that needs a PR per bump is the wrong tool (2026-11-01).
- WezTerm stays as the Windows fallback terminal; don't propose retiring it (2026-10-21).
- Packs (lib/packs.sh, work_template/) are the integration point for work-specific layering,
  Helm-chart style; base stays generic and packs graft on. Don't propose removing them (2026-10-22).
- No macOS CI job: hosted macOS runners sat queued 15 min and were cancelled twice; the Mac gate
  is `tests/run.sh --strict` run locally (2026-10-28).
- CI flake: tmux tests (`test_tmux_shortcuts` macro-menu broadcast, `test_tmux_exit` pane-close
  timeouts) flaked once on the Linux runner in PR #84; a rerun passed. Rerun once before debugging.
  Main is green and `tests/layers_test.sh` passes (the old `SECRETS_FILE` failure is gone) (2026-11-02).
- `wezterm/omp/e2e_test.py` and the OMP live fixtures pin `omp/18.12.2`; a newer local OMP fails
  the wezterm suite and `tests/live.sh` omp modules on any machine (2026-10-28).
- Native Mac fan-out acceptance must check each child process's OS cwd, not just split options:
  WezTerm mux splits accepted a leased `cwd` but launched in the source checkout until the
  launch command explicitly changed directories (2026-10-29).
- Run Mac installer checks with iTerm2 open - their isolated HOME and recording AppleScript
  still use real app-process discovery; otherwise three launch/restart assertions fail (2026-10-29).
- Do not call the unified migration load-bearing or show its PR for review until `~/bootstrap`
  and `~/.skills` are deleted, every config/app/shell/Brew/CLI/Obsidian/skills/agent/sync setup
  is reproducible from dotfiles guidance alone, and no stale elements remain (2026-11-01).
<!-- memory:end -->

## When to read what

| Task or area | Read first |
|---|---|
| Edit `wezterm/` | `wezterm/docs/api-gotchas.md` |
| Edit `iterm2/` | `iterm2/README.md` |
| Edit `warp/` | `warp/README.md` |
| Edit `obsidian/` or `zsh/` | the header of the file you edit (`zsh/zshrc`) |
| Change a shortcut | `PARITY.md`, `docs/terminal-bindings.md` |
| Windows or WSL | `WINDOWS_FOOTGUNS.md`, `docs/windows.md` |
| Set up or reconcile a machine | `BOM.md`, then `docs/operations.md` for migration |
| Run tests | `tests/run.sh`, the Tests section |
