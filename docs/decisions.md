# Architecture Decisions

Why the standing rules in `AGENTS.md` exist. These are reasons, not totems —
a decision earned its spot through repeated mistakes when it wasn't there.
Reopening an item needs failure evidence or a changed precondition.

## DRY-001 — One feature branch, one PR per /todo plan (2026-11-08)

Per-ticket PRs and cherry-picks were the default beside big mode; every plan chose
big mode, so the other path had no caller.

**Decision:** retire per-ticket PR routing. The `Lands:` field leaves the ticket
contract; a ticket needing to ship before its plan is its own plan.

Rejected: keeping it as dead opt-in; stacked per-ticket PRs (correct upgrade when CI exists).

## DRY-002 — Work MCP servers repo-scoped, rendered by one writer (2026-11-08)

Work MCP servers lived in every user-scope config, so a personal repo paid ~2.5k
tokens of MCP route index on each turn.

**Decision:** packs mark `"scope": "repo"`; `harness/repo_mcp.py` renders it into
project-local MCP files for repos registered with `bootstrap.sh --add-repo`.
A `~/.config/bootstrap/repos.d/` registry drives re-render when paths change.

Rejected: per-harness launcher (Devin has no config-dir override), committed project
MCP files (team repos, machine paths), per-repo hand edits (stale after first path change).

## DRY-003 — No hosted CI (2026-11-07)

GitHub Actions stopped on 2026-11-04 (billing account not renewed); earlier Mac
runners sat queued 15 min and were cancelled twice.

**Decision:** `tests/run.sh --strict` is the gate, run locally. Off Linux, WSL and
Windows suites run in a throwaway Ubuntu container replacing hosted jobs. Push gate
refuses non-main branch pushes until `.agent-local/logs` holds a finished `--strict` log.

Rejected: `act` (incomplete), Canonical WSL rootfs (plain `ubuntu:24.04` ran everything).

## DRY-004 — Test suite budgeted in process starts, with `--fast` gate (2026-11-04)

A full run hit ~1,370 process starts (~7 ms each). A pytest fast tier went from
~45 s to 15 s; total gate settled at ~26 s. Spawn throughput stops scaling past
8 workers.

**Decision:** `--fast` skips slow/e2e tiers under 30 s for the edit loop.
`@pytest.mark.slow` marks tests needing real git hooks, tmux/mux servers, or
wall-clock timeouts (>1 s). Each worker beyond 8 only slowed every test.

Rejected: deleting tests (cost was process starts); more workers (no gain past 8);
mocking scripts away (the scripts are what these tests run).

## DRY-005 — Push gate budgets separate from strict (2026-11-08)

Over 10 runs: 8 of 10 ended `(over budget only)` at a cost of 4 min per push.
3 flaked on Herdr/tmux anyway from Chrome + Docker VM load. Ignoring the gate's
budget checks paid no ROI.

**Decision:** `--strict` runs suites concurrently (like every other mode).
`--budgets` is the separate serialized run for test changes or slow suites.

Rejected: budgets on CPU time / per-suite (less certain payoff than removing from push path); concurrent pre-commit hooks (6 s → 3 s at best, not worth complexity).

## DRY-006 — `dispatch` runs the covering-test selector (2026-11-08)

Eight of nine halts were builders stopping on a `Files:` list that missed the tests
covering its paths; prose telling authors to run `tests/scope.py --paths` did not
prevent it.

**Decision:** `dispatch` runs `python3 -B <Feature-Worktree>/tests/scope.py
--paths <Files:` and refuses a ticket whose `Files` omits test coverage. This is
bookkeeping (reads a path-to-test map, starts no test), so it bends "the helper never
runs suites" without breaking the boundary.

Rejected: a `Covering-Tests: <command>` DAG header (arbitrary command in a plan file).

## DRY-007 — Builders get own worktrees; orchestrator owns ticket state (2026-11-05)

A four-ticket dry run on 2026-11-04 reproduced two collisions: one builder's
`pre-commit -a` reverted a sibling's edit, and a red test in one tree failed another's
`--changed` selection. The old flow also had builders write `Stage:` into tickets in the
primary checkout — a write Claude Code's worktree isolation refuses.

**Decision:** orchestrator cuts one worktree per ticket from the feature branch tip;
builders commit on their own branch and report back. Landing works like a merge queue:
each ticket tested on top of landed ones; failed ticket ejected, rebuilt on new tip.

Rejected: harness-level builder isolation (Cursor's runner still hits primary checkout);
picking onto feature branch then testing; full-wave test-first (saves clean runs but
adds second mode).

## DRY-008 — Bookkeeping uses deterministic helper (2026-11-05)

The wave protocol left the orchestrator editing tickets, copying reports, filling briefs
by hand. Commit `Landed:` by rewriting each rebase was error-prone.

**Decision:** `skills/todo/scripts/todo.py` owns mechanical operations — verifies
worktree, branch, scope, evidence before changes. Uncommitted build mode retired; workflow
requires local commits. Reject pushing without authorization.

## DRY-009 — No version pins or download scripts for Homebrew tools (2026-11-01)

A pin needing a PR per bump is the wrong tool. OMP not pinned either — 18.15.0 ran
gateway profile, model routing and merge gate unchanged after claiming newer changed
the profile format. `bootstrap.sh` installs latest when missing; `omp update` moves it.

## DRY-010 — One-time setup gets no wrapper CLI (2026-10-27)

Once reconciling after a pull recurs (`dt` owns it), the "one-time" premise died.
Facts go in `BOM.md`; the agent handles stale state. A platform adapter may mirror
bootstrap's flags to bridge OS boundaries; `dt` is now the entrance.

## DRY-011 — No hosted CI runners on Mac (2026-11-02 / 2026-11-07)

Mac Bootstrap applies every harness part on each run. WSL and native Windows
still use opt-in flags. WezTerm is the only supported frontend on Windows;
no version pins for Homebrew; packs are permanent integration-point scaffolding.
Wave, Warp, Orca and Windows Terminal have been removed.

## DRY-012 — Skill links are per-skill, not whole-store (2026-11-02)

A harness skill root is real directories of per-skill links to `~/dotfiles/skills/<name>`.
A whole-store link hides native entries (Codex `.system/`) and cannot report conflicts.
`shared/` is not a skill; consumers load helpers directly from `~/dotfiles/skills/shared/`.

## DRY-013 — WezTerm on Windows uses the tmux backend (2026-11-03)

Windows WezTerm attaches `wezterm/tmux/attach.sh` in the WSL distro by default, so one
tmux server owns panes across platforms. The native WSL bridge stays as opt-out
(`~/.config/wezterm/native` or `WEZTERM_FRONTEND=native`). `wsl/tmux.conf` root Alt
bindings controlled by `BOOTSTRAP_TMUX_FRONTEND`.

Rejected: native mux as Windows default (keeps GUI/mux split + second pane semantics).

## DRY-014 — tmux is the Mac WezTerm backend (2026-11-03)

WezTerm's native GUI/mux split kept failing: `wezterm-client` panics on `domain.rs:624`,
half-width tabs, snapping dividers. No fixes available from config. Under tmux one process
owns everything and WezTerm draws a single pane per window. Same-day parity trial covered
all gaps; the native setup stays as opt-out and Windows fallback.

## DRY-015 — Packs stay permanent (2026-10-22)

`lib/packs.sh` and `work_template/` are Helm-chart-style integration for work-specific
layering. Base is generic, packs graft on.

### Appendix: Removed frontends

| Frontend | Date removed | Reason |
|---|---|---|
| Wave (Mac shortcuts) | 2026-11-02 | Two of seven targets; ~2,200 lines; clone/fan-out refused upstream |
| Warp (terminal) | 2026-11-06 | Opt-in with kill date; parity gaps on clone, fan-out, tint, inline images |
| Orca (preference preset) | 2026-11-06 | Opt-in; retired early by user |
| Windows Terminal | 2026-11-07 | Needed own profile, bindings, toast stack; could not take tab color or inline images |

## DRY-016 — skillshare links the skills tree; sync.py is gone (2026-11-08)

`sync.py` and `skill_sources.py` fanned per-skill links into every harness root and kept a
pinned archify clone: about 900 lines of Python plus 800 of tests.
skillshare does the same from `config/skillshare.yaml`: `mode: merge` is one link per skill,
native entries kept (Codex `.system/`, private links).
Pins are real copies recorded in `skills/.metadata.json`; `skillshare install` rehydrates one.
Skillshare's audit does not block bidi or zero-width characters (only CRITICAL tag payloads),
so `lib/skills.sh status` and `apply` refuse a pinned file holding them, before and after the rehydrate.
`lib/skills.sh` is the one caller for bootstrap, `linux/lib/agents.sh` and `dt`.
No `--force` anywhere: a pin bump is `uninstall` then the audited `install`, in a PR.
Not replaced: per-consumer MCP reconciliation, `/sync hooks`, opencode rules (`harness/apply.py`).
Config lives in `config/` (first `agents/`), not `skillshare/`: skillshare reads `<cwd>/skillshare/config.yaml`
as a project config and every call from the repo root failed.
Accepted: a rehydrate rewrites `installed_at` (one-line diff, discarded); `skillshare doctor`
flags every `../shared/` reference, so nothing runs it.
Rejected: `skillshare init` (writes into every detected tool), `follow_source_links` for `.vendor`.
Amends DRY-012: per-skill links still hold; skillshare's merge mode is the same shape.

## DRY-017 — `secrets/` stays beside `work_template/secrets/` (2026-11-09)

`secrets/*.env.example` is the base template that `lib/secrets.sh` reads in place from the repo,
while `work_template/secrets/*.example` is a pack overlay that `lib/packs.sh` links into
`~/.config/secrets/templates.d`; they have different owners and consumers, so merging would make the base name a pack.
