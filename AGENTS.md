# dotfiles

Mac terminal configuration and a native WezTerm frontend over WSL on Windows.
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
Run the `controls` skill before the first edit and before a PR (`skills/controls/SKILL.md`), except small scoped or documentation-only changes; it cites the home rule and the measured reader set.
Touch only what the task needs; match existing style.
If requirements are ambiguous or conflict, state your assumption and ask before choosing.

## STANDARDS.md

- Global standards: `~/dotfiles/skills/STANDARDS.md` (index; topic files in `~/dotfiles/skills/standards/`)
- Project-specific: `./STANDARDS.md` (local, authoritative for this repo)
- Agents: read the matching topic file before blocking on architectural questions; use `standards/PRE_FLIGHT.md` for blocker detection
- Workflow gates: read `~/dotfiles/skills/onboard/WORKFLOW_GATES.md` at session start and phase transitions.
- Planning-system IDs (ticket, gate, ADR and AP ids) are local bookkeeping: never in committed prose or code, commit messages or PR text; on GitHub refer to PR numbers only (see `STANDARDS.md`).

## Parallel work (git worktrees)

- **Do not** run two write agents in the same working tree. `git checkout` / `git switch` in one session moves `HEAD` for every session sharing that directory.
- Prefer one linked worktree per concurrent branch under `.worktrees/<slug>/` (must be gitignored), or a `treehouse get` lease.
- The primary checkout stays on `main`: never switch, checkout or `gh pr checkout` it off `main` without the user's approval.
- Bind each write session's cwd / workspace root to its worktree path - not the primary checkout.
- Write subagents must receive an absolute worktree path and must not `checkout` / `switch` in the parent tree. Read-only explore/review may share the parent tree.
- **No exception for quick, one-off, or corrective tasks.** A single `git checkout`/`git switch`/`git reset --hard` in the shared primary checkout is exactly as disruptive whether the task is large or small. If a task needs a different branch checked out, even briefly, cut a worktree for it.
- Prefer harness-native isolation when already present; otherwise `git worktree add`. Full playbook: skill companion `onboard/WORKTREES.md` (or repo docs that mirror it).
- `.agent-local/` is per checkout: handoffs, tickets, plans and `memory.md` belong in the primary checkout, and a worktree's copy dies with it (`git tidy` keeps such a worktree and names the files). The notes vault resolves through the primary's link (`notes-store-check`). Details: `onboard/WORKTREES.md`, "Local state and build output".
- `/todo` waves give each ticket its own worktree, cut by the orchestrator from the feature branch tip; once spec has written them, only the orchestrator writes the plan and tickets in `.agent-local/`, and builders commit on their own branch and report back. Harness subagent isolation is not relied on (`onboard/WORKTREES.md`, Subagent rules).

## What lives here

- Authored config, edit these: `wezterm/`, `iterm2/`, `obsidian/`, `zsh/`, `git/`, `fresh/`, `vscode/`; the Claude theme is `theme/claude-orange.json`.
- Runtime code, tested: `av/` (agent view: markdown/HTML pages that talk back to agent sessions), `wezterm/lib/*.lua`, `wezterm/tmux/` (the WezTerm tmux backend, Mac and Windows), `iterm2/agent.py` and `iterm2/lib/`, `lib/notify-wezterm.sh`, `wezterm/opencode/`,
  `rex/` (the opt-in Rex frontend, set up by `dt setup --rex`; its helper is `rex/rex_commands.py`),
  `herdr/` (the Herdr shared core: backend client, broadcast, worktree labels, launch, bindings; the adapters stay in `wezterm/herdr/` and `herdr/herdr_commands.py`),
  `wsl/` (the Ubuntu side every Windows frontend attaches to; `bootstrap-wsl.sh` sets it up from the layers in `lib/platform` and `linux/wsl`), `windows/lib/`,
  `harness/` (the one writer of the keys this repo owns in agent configs) and `utils/lib/packs.sh` (macOS and WSL).
- Facts, read on setup or when asked what drifted: `BOM.md`, `packages/Brewfile`, `vscode/extensions.txt`.
- Terminal behavior map and known gaps: `PARITY.md`.

## Rules

- iTerm2 and WezTerm are interchangeable: iTerm2 for maturity, WezTerm because it is native on Windows.
  A shortcut or behavior change lands in `iterm2/lib/iterm_profile.py` and `wezterm/lib/` in the same change, or it is not done.
  A gap one terminal cannot close is named in `PARITY.md`, never left implicit.
- Opt-in frontends carry a keep-or-remove date in `PARITY.md`; a new frontend starts there.
  `utils/tools/terminal_bindings.py` rejects a shortcut behavior with neither a record nor a gap in every target.
- Windows supports native WezTerm with WSL (Herdr default, tmux and native backups). Frontend adapters own UI behavior; shared Linux process, lease and agent policies live in `wsl/`. Mac-only behavior is marked in `BOM.md`.
- `bin/` and `config/` hold what this repo installs for the user (scripts, git guards, rule files); `utils/` is for internal helpers that are never copied out. A new installed file goes in the first two (see `docs/decisions/setup-packs.md`).
- `lib/` holds what several folders load, and reads no other folder: a module there may not name a path outside `lib/` (`lib/python_runtime.py`, the interpreter rendered commands name).
- Never commit third-party plugin code, themes, plists, sessions, secrets or planning dirs.
  One exception: `obsidian/snippets/AnuPpuccin-extended-colorschemes.css` (upstream copy, see `BOM.md`).
- Each tool keeps its own theme on purpose (Catppuccin terminals, Tokyo Night av pages, AnuPpuccin Obsidian, Monokai Dimmed VS Code, Claude orange): the color says which tool is in front.
  Terminal, tmux, prompt and av page colours come from `theme/palette.json`; `tests/repo/palette_test.py` rejects any other.
- An agent config key this repo sets (hook, gate, permission) is a `harness/managed.json` entry applied by `harness/apply.py`; no second writer.
- Footguns live next to the code they protect; read the doc for an area (table at the end) before editing it.
- Line endings: `.gitattributes` and `.editorconfig` require LF, except CRLF for `.bat`/`.cmd`.

## New machine

Read `BOM.md` top to bottom and reconcile each section.
Ask before replacing a file that exists and differs; link or install what is missing without asking.
Say when an edit is already live on this machine through a link.
When reconciling an existing machine, follow `docs/dt.md#settings-migration` before editing VS Code settings; for general toolchain migration use `mise` commands directly (see `docs/setup.md`).

## Tests

Static analysis: `pre-commit run -a` (gitleaks, ruff, mypy, the `edit-check` ratchet, the `coupling` check, shellcheck, selene); hooks block commits once `pre-commit install` has run.
Edit loop: the post-edit hook reports lint and type findings on the lines you just changed; fix them from that output instead of rerunning the linters.
It also reports an edit that adds a link between top-level folders: a new loop, a link inside a loop that exists, a fourth folder read, or a first read of a file from outside its folder. A new loop fails the commit, and so does a new loop between two files inside one folder (`coupling <folder>` prints that graph); move what both need below them, or give the reason on that line as `link-ok: <reason>`.
Edit loop: run the test file you changed, `uv run pytest -q -p no:xdist <file>`; `-m pure` narrows it to in-process tests where the file has them; the root `conftest.py` fails a `pure` test that starts a process.
Fast gate: `tests/run.sh --fast` runs the test-impact units this checkout's change reaches, and nothing else; that is the same evidence a push needs, so the scoped run and the push gate read one set of records and cannot disagree. It is scoped by content, so an untouched suite costs nothing and a change to a path a unit read runs that unit, slow tests included.
`--fast --all` runs every suite's fast tier instead, without the `slow` and `e2e` tiers and without the wsl, windows and adapters suites: the worst case an edit can wait on, which is what `tdd --budget suite-budget.toml --runner tests/run.sh fast` times.
Suite budget: `suite-budget.toml` holds the `--fast --all` time ceilings and the commented-out test count, the anti-cheat that may only fall.
`tdd --budget suite-budget.toml --runner tests/run.sh fast` checks the count and then runs `--fast --all` under the time ceiling (60 s here, 300 s on the Pi 400); the `suite-budget` pre-push hook runs the count check, so a test cannot be hidden to fit.
The budget and runner paths are passed in, never spelled by the tool in `skills/`: there is no default, so a bare `tdd fast` fails naming `--budget` (and fast/strict name `--runner`) instead of the tool reading test files itself.
At a ceiling, add inputs to one table-driven test, remove a case another test already covers, or raise the ceiling in the change that says why; never comment a test out to make room (the disabled count fails on growth).
A folder PR adds at most 2 s to its slowest suite, and restorations stop at the 40 s working target so the next change tiers before it adds more cases.
`slow` marks a test that needs real git hooks, a tmux or mux server, a wall-clock timeout or an installer run; mark one that takes over 1 s that way.
A test-impact unit keeps the slow tests of its file, so a change to a path they read runs them too: `--fast` is the scope of the change, not a tier.
Process starts are the cost here (about 7 ms each, and spawn throughput stops scaling at 4 workers), so drive logic in-process (`DtCase.dt` does) and build fixtures once.
Ticket loop: `test-impact run` reruns the units whose inputs the change touched and leaves out the `e2e` tier (a `bootstrap.sh` run or a real external tool) and `timing` tests; this is what "the suites covering your files" means here.
`test-impact stale` prints what would run and why, grouped by input with counts (`--full` names each unit), in under a second, and `python3 -B tests/scope.py --paths <paths>` the test files that read those paths, which a ticket's `Files` must name.
A new pytest file under `tests/`, `harness/tests/`, `lib/tests/`, `llm/tests/`, `git/tests/`, `bin/tests/`, `skills/tests/`, `zsh/tests/`, `work_template/tests/` or `skills/` is a unit at once; there is no map to add it to.
`tests/run.sh --strict` is the full run: at most once per PR, before the merge, and only when the user asks for it (2026-11-15), as `DT_FULL_SUITE_OK=1 longrun.sh start strict --serial strict:2 -- tests/run.sh --strict`: the `strict` queue runs two such jobs per host at a time (three or more full suites overlapping is what makes the tmux and lease tests flake; drop to `strict:1` if they start failing in queued runs); never run `tests/run.sh` or `--skills` inside a ticket. Its ceiling is `max_strict_seconds` (300 s here, 1200 s on the Pi 400), and `DT_FULL_SUITE_OK=1 tdd --budget suite-budget.toml --runner tests/run.sh strict` runs it under that ceiling and prints the number a folder PR carries before and after.
Its suites overlap, so it takes as long as the slowest (237 s here on 2026-12-04, about 4 min).
A test that depends on wall-clock load carries `@pytest.mark.timing` and a reason in `tests/timing-tests.toml`; a test-impact unit leaves it out and `tests/run.sh` keeps it (2026-11-09).
Narrow runs: `test-impact run` (`lib/tools/impact.py`, units in `tests/test-impact.toml`) reruns only the units whose inputs changed: each pytest file, each test file of the iterm2 and wezterm suites (`iterm2/tests/run.sh <file>`, `wezterm/tests/run.sh <file>`; a new one needs a section there), `dt lint`, and the wsl and windows suites; each container suite's checks are units inside its unit (`inside = "wsl"`, `inside = "windows"`), so one container run reruns only the checks whose inputs changed (`test-impact stale --inside wsl --full` lists them; grouped by input by default). A unit's inputs are the files its last passing run read, taken from access times, so there is no map to keep; `test-impact stale` lists what would run and why, and `test-impact radius` the files that rerun most.
A removed or renamed file reruns the units that read it or a directory whose list of names it was in (on macOS that includes a directory holding a script a unit ran: execve moves its access time); a change to wsl/, windows/, skills/ or the shared libraries still starts the container, since the remaining wsl checks read them, but only for the checks that read the change.
A check that only stats a repo path declares it in `tests/test-impact.toml` under `[inputs]` or writes it to `TEST_IMPACT_READS`, even when the path is absent.
A pytest unit marked `batch = true` runs one directory's stale files in one process (at most `most`, at least `least`), and records each file with its siblings' own files left out of its reads.
Use `test-impact radius --base origin/main --tree HEAD` to report a branch's affected units and missing baseline records by suite.
A test that works in a copy of the checkout takes it with `impact.copy_checkout()` and tells what it read there (`tests/bootstrap/conftest.py`); one that runs in the container goes through `tests/container/run.sh`, which tells what was read there.
`test-impact prove` runs each unit with every file it is not recorded to read scrambled and fails one that notices; run it after changing how a test reaches its files.
The push gate (`lib/tools/push_gate.py`) fetches `origin/main` or warns and uses the local ref offline.
It checks evidence against the pushed content. Advancing main alone does not invalidate a passing record.
When units are stale and the checkout matches the pushed tree, the gate starts or joins the queued `impact run` and waits up to 300 s.
It checks again when the run finishes. On timeout it names the running log. A different checkout state requires an explicit run on the pushed content.
The post-merge hook starts the same preparation in the primary checkout when units are stale.
Neither a fast nor a strict log substitutes for a unit.
A `wip/<slug>` ref is exempt from the push checks (the coupling and suite-budget hooks are wrapped by `lib/tools/wip_guard.py` to match): publish work there with `git push origin HEAD:refs/heads/wip/<slug>` whenever a session or machine stops, so the next one resumes from the remote instead of a local worktree.
The exemption is push-only and prints a warning per skipped hook: `check()` is unchanged, so the managed merge still requires the full evidence for the content whatever the branch is called.
A second pre-push hook enforces the package graph (`coupling --packages --budget suite-budget.toml`, wrapped by `wip_guard.py` like the suite-budget hook): it fails a prod, dev or shipped-internal cycle, prod or shipped-internal NCCD over its `[nccd_packages]` ceiling, and an undeclared or stale prod declaration.
The folder-mode `--against` report remains a manual measure; its ceilings are retired.
A pushed commit that changes the extra gate's `source` prefix since the unique merge base with `origin/main` also needs, whatever the units say, such a log of the extra gate's `smoke` command for its tree (`longrun.sh start board-ui -- uv run pytest -q -n 4 tests/av/board_ui -m board_smoke` in this repo); a log in which no test passed does not count.
The gate's keys are read from the origin/main tree's selected config (`[extra_gates]` in `tests/test-impact.toml`), never the pushed commit's own, so a candidate cannot weaken its own evidence rule.
For these commits the affected Vitest units are impact units too, so the scoped run and the push gate cover them.
A failing log counts only when every test failure is listed, with a reason, follow-up and a `review_by` date at most 30 days ahead, in `lib/tools/known-failures.toml`; past its date an entry excuses nothing (unused, it only warns), so renew it after a re-check or remove it.
A staged `gh pr merge` becomes the shared managed merge (`lib/tools/managed_merge.py`), which rechecks the candidate's evidence and submits the head it checked, under one lock per repository and base on this machine; merges clicked in the GitHub web UI or started on another machine are not checked.
Run by pre-commit, the hook is handed only the first ref of a push, so `git push origin a b` checks `a` alone; push one branch at a time.
`dt hooks` installs the pre-push hooks on macOS and on native Linux (there it needs `pre-commit` and a working `gitleaks`).
Its first install keeps a `pre-push` hook already in place as `pre-push.legacy` and runs it first; a hand-written `pre-push` put over pre-commit's later replaces that copy on the next install.
In WSL it installs none, so a WSL push is not gated: Git for Windows can share the hooks directory, and the hook records its installer's Python (`docs/windows/commits.md`).
`tests/run.sh` runs everything (bootstrap, iTerm2, WezTerm, WSL, Windows, skills and adapters suites), all tiers; the adapters suite runs the OMP and OpenCode adapter `.test.ts` files on `omp` and `opencode`.
Every suite ends `pass`, `fail` or `skip <suite>: <reason>`; `--strict` turns a missing-prerequisite skip (`missing: ...`) into a failure.
`tests/live.sh` runs the installed-agent tests (`wsl/tests/*_live.py`) one module at a time, skipping a module when a tool it names is not on PATH; it is the only runner that executes them.
The `wsl` (`wsl/tests/run.sh`) and `windows` (`windows/tests/run.ps1`) suites run natively on Linux; elsewhere they run in a throwaway Ubuntu container (`tests/container/run.sh`), one at a time across agents through a host-wide lock.
The container needs a running Docker engine, which `--strict` requires; the scoped `--fast` starts it only when the change reaches a wsl or windows unit.
Native-only Windows tests and the `wsl.exe` boundary still run by hand on Windows.
Pytest and xdist come from the `dev` group in `pyproject.toml` and run on the system `python3`: `uv run pytest` runs the testpaths there (`tests/`, `harness/tests/`, `lib/tests/`, `llm/tests/`, `git/tests/`, `bin/tests/`, `skills/tests/`, `zsh/tests/`; `wezterm/tests/` runs by its own `run.sh`), `-n auto` for parallel, `--lf` to rerun failures.
New bootstrap tests are `tests/bootstrap/*_test.py` files on the `sandbox` fixture in `tests/bootstrap/conftest.py`, not new `*_test.sh`; `run_bootstrap` collects them with no edit.
Terminal-agnostic tests go in `tests/`, never under a terminal's folder.
Runtime integration tests need mise and zsh; they use local synthetic Node installs, not downloads.
Tests never inherit the caller's pane variables or locations that win over HOME (`CLAUDE_CONFIG_DIR`, `XDG_*`): `lib/caller_env.txt` lists them, every runner drops them through `lib/host_env.sh` and a bare pytest through the root `conftest.py`; a new runner sources it too (2026-11-12).
The notify suites read the appearance file; the iterm2 and wezterm runners point `XDG_STATE_HOME` at an empty directory, so they see dark mode whatever the terminal shows (2026-11-16).
Tests cover runtime code; do not add tests for one-time setup steps.
Set `WEZTERM_TEST_PWSH` to a PowerShell executable to run the Windows argument and directory integration checks.
Without it, the Lua parity suite reports that PowerShell execution was skipped.
A change to Windows or WSL code is not done until `pwsh -File wezterm/tests/run.ps1` passes on Windows; nothing on the Mac can test the `wsl.exe` boundary.

## Notes

Standing rules; the history behind each is in `docs/decisions.md`.

- README: touch it only when an existing line becomes wrong.
- One-time machine setup gets no second wrapper CLI or one-off knobs; facts go in `BOM.md`.
- After the first bootstrap run every command is `dt`: a new setup or admin action is a `dt` subcommand over a `utils/lib/` function, never a bootstrap flag.
- No version pins or download scripts for tools Homebrew ships; declare them in the Brewfile.
- WezTerm is the only terminal on Windows; don't propose retiring it.
- Packs (`utils/lib/packs.sh`, `work_template/`) stay; base is generic and packs graft on.
- No hosted CI; the push gate takes a commit with no stale test-impact unit and nothing else (a commit that changes the extra gate's source also needs a passing log of its smoke command), and the full `tests/run.sh --strict` (Linux and PowerShell parts in the container) runs on request before a merge.
- Test retirement follows [testing strategy](skills/standards/ARCHITECTURE.md#testing-strategy); cost-tiering method is in `skills/tdd/TEST_CRAFT.md#fast-suites`, measured history in `docs/decisions.md`.
- Folder coupling: `python3 -B lib/tools/coupling.py` prints CCD, NCCD and the cheapest way out of each cycle; a PR that moves a dependency between top-level folders states both numbers before and after ([decision](docs/decisions/testing.md#dry-026---folder-coupling-is-measured-as-nccd-with-no-stored-baseline-2026-11-15)).
  The standard is NCCD ≤ 1.0 (a tree); today's package ceilings (prod graph and shipped internal graphs over the standard) are in `suite-budget.toml`, may only fall toward 1.0, and are enforced pre-push by `coupling.py --packages --budget`.
- tmux exit tests wait on the dead-pane observable, not the exit status (tmux 3.4 can leave a dead pane unreaped so no status arrives); a failure there is usually load, so check the tmux version before debugging.
- Notes store: `.agent-local/notes` in the primary checkout links to `~/notes/dotfiles` (WSL: `/mnt/c/Users/<user>/notes/dotfiles`); worktrees reach it through `notes-store-check`; recreate the link, never a second copy (`BOM.md`, "Per-project notes store").

## When to read what

| Task or area | Read first |
|---|---|
| Edit `wezterm/` | `wezterm/docs/api-gotchas.md` |
| Edit `iterm2/` | `iterm2/README.md` |
| Edit `rex/` | `PARITY.md`, "Rex (opt-in)", and the header of `rex/init.lua` |
| Edit `obsidian/` or `zsh/` | the header of the file you edit (`zsh/zshrc`) |
| Change a shortcut | `PARITY.md`, `utils/tools/generated/terminal-bindings/index.md` |
| Native Ubuntu builds, session cleanup, or disk pruning | `UBUNTU.md` |
| Windows or WSL | `WINDOWS_FOOTGUNS.md`, `docs/windows.md` |
| Set up or reconcile a machine | `BOM.md`, then `docs/setup.md` for bootstrap and drift checks |
| After a pull, or find drift | `dt` (`dt --json` for agents); `docs/dt.md` for mode details |
| Run tests | `test-impact run`, then the Tests section |
