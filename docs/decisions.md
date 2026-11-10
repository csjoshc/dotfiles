# Decisions

Why the standing rules in `AGENTS.md` exist.
Each entry is a rule an agent should not re-propose changing, with the history that earned it.

## `qwen-38` is llama.cpp behind opencode, not Ollama or Docker Model Runner (2026-11-09)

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

## `dispatch` runs the repo's covering-test selector (2026-11-08)

Eight of nine halts across helper-era plans were a builder stopping on a `Files` list that missed the tests covering its paths; the spec and review prose telling authors to run `tests/scope.py --paths` did not prevent it.
`dispatch` now runs `python3 -B <Feature-Worktree>/tests/scope.py --paths <Files paths>` and refuses a ticket whose `Files` omits a test file or test directory it names.
This bends "the helper never runs suites": the selector reads a path-to-test map and starts no test, so it is bookkeeping like `longrun.sh state`.
The boundary stays closed: `process_run` allows only that one script path in the feature worktree, with `--paths`.
No `scope.py` in the worktree means no check, so other repos are unaffected, and a `no group covers it; running everything` answer is skipped because every group is not something `Files` can list.
Rejected: a `Covering-Tests: <command>` DAG header, which lets a plan file choose an arbitrary command for the helper to run.

## A /todo plan lands as one branch and one PR (2026-11-08)

Big mode (every ticket a commit on one feature branch, one PR, one merge) was an opt-in beside a default that cherry-picked `Lands: alone` tickets onto their own branches off the default branch and opened a PR each.
Every plan since the helper landed was run in big mode, so the per-ticket PR path had no caller, and it is retired rather than kept as a `split` mode: `Lands` leaves the ticket contract, and a ticket that must ship before its plan is its own plan.
The reasons, by lens: the gate is a local `tests/run.sh --strict`, so each extra PR costs a multi-minute run; defects are caught at `land` and the integration gate, so merging per ticket moves no detection earlier; the human left-shift per-ticket PRs would buy is what `ask` mode does at wave boundaries for free; and `Depends-On` chains across PRs off main need stacked-PR tooling the helper does not have.
The aggregate review budget stays advisory: step 7 and `pr-create` report the PR's size and recommend coherent splits, and the plan still lands as one PR unless the user splits it.
Known cost: the human sees code only at the end, so a plan heading in the wrong direction burns tickets before anyone notices; `challenge`, `ask` and an integration gate after the first wave are the mitigations.
Rejected: keeping the per-ticket path as an opt-in mode (a permanent fallback with no user), and stacked per-ticket PRs (the right upgrade once a team or hosted CI exists, not before).

## Work MCP servers are repo-scoped, rendered by one writer (2026-11-08)

Work MCP servers sat in every user-scope config (OMP default profile, Claude user scope, Devin, OpenCode), so a personal repo loaded work tools and paid their schema on each turn (about 2.5k tokens of MCP route index in OMP).
The condition that matters is "is this a work repo", not "which launcher started the agent", so a pack marks a definition `"scope": "repo"` and `harness/repo_mcp.py` renders it into the project MCP files of repos registered with `bootstrap.sh --add-repo`.
This is the one automated MCP writer: it writes repo-local, git-excluded files from one definition, never a native consumer config, so the "no bulk MCP writer" rule for native bindings stands.
A registry of repos (`~/.config/bootstrap/repos.d/`, the `packs.d` idiom) exists because the need recurs: every registered repo re-renders when a helper path, bridge or definition changes.
Rejected: a launcher per harness (Devin has no config-dir override, and a launcher cannot tell a work repo from a personal one), committed project MCP files (team repos, machine paths), and per-repo hand edits (stale on the first path change).

## No hosted CI (2026-11-07)

GitHub Actions stopped running on 2026-11-04 over account billing and will not be paid for, so the workflow is deleted.
The gate is `tests/run.sh --strict` run locally.
Off Linux, its `wsl` and `windows` suites run in a throwaway Ubuntu container (`tests/container/run.sh`, image `tests/container/Dockerfile`), which replaces the hosted `linux`, `windows` and `skills` jobs.
`--strict` requires a running Docker engine; a missing one is a `missing: docker` skip, which `--strict` fails.
Linux pwsh does not verify Windows behavior: native-only tests, `windows/tests/wsl_bridge.py`, `wezterm/tests/run.ps1` and desktop acceptance run by hand on Windows.
Rejected: `act`, and a Canonical WSL rootfs (plain `ubuntu:24.04` ran everything the spike tried).
Earlier (2026-10-28), hosted macOS runners sat queued 15 minutes and were cancelled twice, so the Mac gate was already local.

## No version pins or download scripts for Homebrew tools (2026-11-01)

Declare them in the Brewfile and let `brew upgrade` move them.
A pin that needs a PR per bump is the wrong tool.
OMP is not pinned either (2026-11-02): the pin claimed newer builds changed the profile format, but 18.15.0 ran the gateway profile, model routing and merge gate unchanged. `bootstrap.sh` installs the latest when it is missing; `omp update` moves it.

## One-time setup gets no wrapper CLI or one-off knobs (2026-10-27)

A platform adapter may mirror bootstrap's dry-run and action flags to bridge the OS boundary; `dt` now owns status.
Facts go in `BOM.md`; the agent handles stale state.
Amended 2026-11-03: reconciling after a pull recurs, so it is not one-time setup; `dt` owns it (next entry).

## `dt` is the one entrance for reconciling after a pull (2026-11-03)

After `git pull` an agent had to scan the commit history to learn what needed turning on.
`dt` compares a content hash of each component's files with a machine-local ledger, runs the component's own check and prints one plan.
`bootstrap.sh` keeps first install and the one-off actions (packs, vaults, secrets); `dt` never writes vault or editor settings.
Rejected: extending `bootstrap.sh` with plan flags (a 400-line bash script is the wrong place for hashing and JSON), a catch-all "other files changed" component (noise), and applying vault or VS Code settings from `dt` (it would become a second writer of data the user owns).
Amended 2026-11-06: `dt` now covers Mac, WSL and native Windows.
Native Windows checks host setup and can apply WezTerm configuration; host provisioning still requires `bootstrap.ps1`.
Current procedures: `docs/operations.md#after-a-pull-dt`.

## The suite is budgeted in process starts, with one fast gate (2026-11-04)

A run of `tests/run.sh` took minutes on an M4 Max for about 1,200 pytest tests of shell and Python scripts.
Measured, not guessed: a process start costs about 7 ms here, spawn throughput stops scaling past 4 to 8 workers, and the suite made about 1,370 starts, from a fresh Python per `dt` call to six `git` calls per fixture.
The fixes, and the rules they leave:

- `tests/run.sh --fast` is the edit-loop gate: every suite without the `slow` and `e2e` tiers, under 30 s (about 26 s).
  A test that needs real git hooks, a tmux or mux server, a wall-clock timeout or an installer, and takes over 1 s, gets `@pytest.mark.slow`.
  It is never deleted to buy speed.
  `--changed` keeps the slow tests of every group it selects; a plain run and `--strict` run all tiers.
- A new test is in-process or shares a fixture built once per worker and copied.
  A CLI's `main()` runs in process with a patched env and cwd (`DtCase.dt`, the merge-gate `run()`); one or two real-process tests prove the entry point.
- A test that asserts a decision must not depend on a wall-clock limit; the limit has a test of its own.
- Each worker count past 8 only slowed each test, so `run.sh` caps `-n auto` at 8.
- Suites run at the same time; a local `--strict` runs them one at a time, because overlap would make the per-test budgets measure contention.
- Across agents, `--strict` runs go through `longrun.sh --serial strict:2`, two per host at a time (2026-11-08; one slot until the suites' diet landed, then two, since RAM is not the limit and two at 8 workers fit 16 cores once a run is under 15 CPU-minutes; back to one if the tmux and Herdr timing tests fail in queued runs): with three sessions running full suites the load reached 28 on 16 cores and the real-tmux and Herdr lease tests failed on timing in two runs out of two. The queue is the container gate's lock, not a daemon: a dead holder releases it and there is no process to keep up. Rejected: typing the result into the agent's pane so it could end its turn and resume later; the pane's input box is the only channel into a CLI agent, a line typed there reads as the user's, and the first try sent a half-typed message. Agents wait in the turn; a strict run is minutes since #273.
- A group's `files` table is `tests/suites.d/<group>.toml`, so adding a test file does not conflict with another group's.

Rejected: deleting most of the tests (the cost was process starts; the pytest fast tier went from about 45 s to 15 s and the gate to about 26 s with no test removed), more workers (no gain past 8), and mocking the scripts away (the scripts are what these tests exist to run).
The method and the figures are in `skills/tdd/TEST_CRAFT.md#fast-suites`.

## README stays minimal (2026-10-14)

Touch it only when an existing line becomes wrong.
A new tool is a Brewfile or `BOM.md` entry; README additions were called fluff.

## WezTerm stays as the Windows fallback (2026-10-21)

It is the terminal that is native on Windows (iTerm2 is Mac only).
Do not propose retiring it.

## Packs stay (2026-10-22)

`lib/packs.sh` and `work_template/` are the integration point for work-specific layering, Helm-chart style.
Base stays generic and packs graft on.
Do not propose removing them.

## Wave removed (2026-11-02)

The Mac and Windows Wave trials were two of seven shortcut targets (five remain), about 2,200 lines and their own reference files, with clone and fan-out still refused upstream.
Do not re-add a terminal frontend without a written kill-or-keep date and criteria in `PARITY.md`.

## Warp and Orca removed (2026-11-06)

Both were opt-in with a 2027-02-01 review date; the user retired them early.
Warp was a shortcut target with its own installer, settings merge, notify branch and a long list of parity gaps (no clone, fan-out, tint or scrollback export); Orca was a stock preference preset.
iTerm2 and WezTerm remain the supported Mac pair.

## Windows Terminal retired (2026-11-07)

Native WezTerm over WSL (Herdr default, tmux and native backups) is the only Windows frontend, no longer a fallback.
WezTerm already carried the Mac shortcut parity on Windows.
Windows Terminal needed its own profile, bindings, root Alt tmux macros, WinRT toast stack and notification identity, and still could not take a tab color, pane tint or badge from an escape sequence or show inline images.
Bootstrap neither installs nor configures it; an existing installation, and anything an earlier bootstrap wrote there, is left untouched.
This supersedes the `wsl/tmux.conf` line in "WezTerm on Windows uses the same tmux backend": the root Alt bindings Windows Terminal kept are gone.

## Mac bootstrap applies every agent harness part (2026-11-02)

The Mac `--agent-hooks` flag is gone.
`bootstrap.sh` applies every `harness/apply.py` part on each run (notify hooks, merge gate, secret-store deny) in one read and one write per file.
An existing file is backed up as `*.pre-bootstrap.<stamp>` before it changes.
WSL and native Windows still use the opt-in flag.

## Skill links are per-skill, never a whole-store link (2026-11-02)

A harness skill root is a real directory of per-skill links to `~/dotfiles/skills/<name>`.
A whole-store link hides native entries such as Codex `.system/`, and a foreign whole-store link cannot be preserved or reported as a conflict.
`sync.py` creates, repairs and audits per-skill links and does not create whole-store links.
`shared/` is not a skill, so no skill root exposes `shared/credential_exec.py`.
Consumers load that helper from `~/dotfiles/skills/shared/credential_exec.py`, the path BOM.md names for GUI MCP bridges.
Rejected: a whole-store symlink at `~/.skills`, which would hide the native Codex entries and cannot be checked for conflicts.

## tmux is the Mac WezTerm backend (2026-11-03)

The native setup splits state between the WezTerm GUI and its mux server, and that split kept failing: a GUI panic in `wezterm-client` (`domain.rs:624`) on 2026-11-01 and 2026-11-03, a tab left at half the window width after a resize, and divider drags that snapped back.
None of these can be fixed from config; WezTerm owns that layout logic.
Under tmux one process owns panes, tabs, layout and agent status, and WezTerm draws a single pane per window.
A same-day trial on Mac covered every `PARITY.md` row; the remaining differences are named under Gaps.
The native setup stays as the opt-out (`~/.config/wezterm/native`) and as the Windows fallback; do not delete it.

## WezTerm on Windows uses the same tmux backend (2026-11-03)

Windows WezTerm attaches `wezterm/tmux/attach.sh` in the configured WSL distro by default, so one tmux server owns panes, tabs and agent status on both platforms.
The native WSL bridge stays as the fallback, selected by `~/.config/wezterm/native` or `WEZTERM_FRONTEND=native` at config load and held for the life of the GUI process.
`wsl/tmux.conf` is also Windows Terminal's config, so its root Alt bindings are now behind `BOOTSTRAP_TMUX_FRONTEND`: Windows Terminal keeps them, while the WezTerm tmux route sends its own user keys.
Rejected: keeping the native mux as the Windows default, which keeps the GUI/mux size split and a second set of pane semantics on the same machine.

## /todo builders get their own worktrees; the orchestrator owns ticket state (2026-11-05)

A 2026-11-04 dry run of a four-ticket parallel `/todo` wave (https://github.com/csjoshc/dotfiles/issues/138) reproduced two collisions in one shared working tree on the first try.
One builder's `pre-commit run -a` reverted a sibling's in-progress edit to a tracked file with no message, and a sibling's red test failed another builder's `tests/run.sh --changed`, which selects tests by every changed file in the tree.
The old flow also had builders write `Stage` into tickets in the primary checkout, a write Claude Code's worktree isolation refuses.
So the orchestrator cuts one worktree per ticket from the feature branch tip and is the only writer of the plan and tickets; builders commit on their own branch and report back.
Rejected: harness isolation for builders, because in the same run Cursor's `best-of-n-runner` ran in the primary checkout on main, and Claude Code bases a subagent worktree only on the default branch or the session's HEAD.
Landing works like a merge queue (GitHub's merge queue, GitLab merge trains, Zuul): each ticket's commit is tested in a scratch worktree on top of the ones that landed before it, the feature branch fast-forwards only to a combination that passed, and a ticket that fails is ejected and rebuilt on the new tip with the failing log.
Rejected: picking onto the feature branch and testing afterwards, because a failed run left every ticket stuck with `Landed` and no way out; undoing the picks on failure, the history rewrite merge queues exist to avoid; and testing the whole wave first, splitting it only after a failure, which saves runs on a clean wave but adds a second mode to a step that must resume anywhere.

## /todo bookkeeping uses a deterministic helper (2026-11-05)

The wave protocol still left the orchestrator editing ticket fields, copying reports and filling briefs by hand.
`skills/todo/scripts/todo.py` owns those mechanical operations and checks the recorded worktree, branch, scope and evidence before changing them.
The agent still selects waves, runs builders and suites, judges evidence and decides when to stop.
Tickets and the DAG remain in the primary checkout's `.agent-local/`; a disposable worker never owns the only retained report or landing-failure evidence.
`Landed` records the promoted commit once, rather than being rewritten whenever the feature branch is rebased.
Rejected: a general agent runner, retry loop, worktree pool or second progress store; these would duplicate the harness and `/todo` instead of removing bookkeeping.
The uncommitted build mode is retired rather than covered: it was the pre-2026-11-03 default kept as an opt-out, and it
needed a second protocol (one builder in the feature worktree, before/after snapshots, hand-written fields).
The workflow requires local commits; if the user forbids commits, stop and clarify before proceeding.
Pushing still requires separate authorization.
Rejected: teaching the helper snapshot review, which keeps two landing paths for one request.

## The push gate overlaps its suites; budgets are their own run (2026-11-08)

`tests/run.sh --strict` used to set `TEST_BUDGETS=enforce` and run its six suites one at a time, so per-test time budgets would not measure contention between suites.
Measured over 10 gate runs in one day: 5.5 to 6.7 min each against 1.5 to 2.7 min for the slowest suite, 8 of 10 ended `(over budget only)`, which the push gate excuses by rule, and 3 flaked on Herdr or tmux fixture timeouts anyway because the machine's load came from Chrome and the Docker VM, not from suite overlap.
A check the gate ignores in the common case while costing four minutes per push pays for nothing.
`--strict` now runs the suites at once like every other mode, and `--budgets` is the separate serialized run that enforces budgets, for a change that touches tests or a suite that feels slow.
The push gate still reads a plain `--strict` log and still excuses `(over budget only)`, which a `--strict --budgets` log would show.
Rejected: budgets on CPU time or per suite, so they could run inside an overlapping gate; more work with a less certain payoff than taking them off the push path.
Rejected: running pre-commit hooks concurrently; the pre-push lint pass takes about 6 s and the slowest hook bounds the saving at 3 s.
