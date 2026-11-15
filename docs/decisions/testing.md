---
tags: [decisions, tests, ci]
---
# Decisions: tests and CI

## DRY-003 - No hosted CI (2026-11-02 / 2026-11-07)

GitHub Actions stopped on 2026-11-04 (billing account not renewed); earlier Mac runners sat queued 15 min and were cancelled twice.

**Decision:** `tests/run.sh --strict` is the gate, run locally.
Off Linux, WSL and Windows suites run in a throwaway Ubuntu container replacing hosted jobs.
Push gate refuses non-main branch pushes until `.agent-local/logs` holds a finished `--strict` log.
Superseded: the push gate takes a `--changed` or `--fast` log and `--strict` runs on request ([DRY-025](#dry-025---the-full-run-is-on-request-pushes-gate-on-the-changed-scope-or-the-fast-tier-2026-11-15)).

Rejected: `act` (incomplete), Canonical WSL rootfs (plain `ubuntu:24.04` ran everything).

Mac bootstrap applies every harness part on each run.
WSL and native Windows still use opt-in flags.

## DRY-004 - Test suite budgeted in process starts, with `--fast` gate (2026-11-04)

A full run hit ~1,370 process starts (~7 ms each).
A pytest fast tier went from ~45 s to 15 s; total gate settled at ~26 s.
Spawn throughput stops scaling past 8 workers.

**Decision:** `--fast` skips slow/e2e tiers under 30 s for the edit loop.
`@pytest.mark.slow` marks tests needing real git hooks, tmux/mux servers, or wall-clock timeouts (>1 s).
Each worker beyond 8 only slowed every test.

Rejected: deleting tests (cost was process starts); more workers (no gain past 8); mocking scripts away (the scripts are what these tests run).

## DRY-005 - Push gate budgets separate from strict (2026-11-08)

Over 10 runs: 8 of 10 ended `(over budget only)` at a cost of 4 min per push.
3 flaked on Herdr/tmux anyway from Chrome + Docker VM load.
Ignoring the gate's budget checks paid no ROI.

**Decision:** `--strict` runs suites concurrently (like every other mode).
`--budgets` was the separate serialized run for test changes or slow suites.
Superseded: wall-clock budgets and `--budgets` were deleted, and load-dependent tests carry the `timing` marker instead (2026-11-09).

Rejected: budgets on CPU time / per-suite (less certain payoff than removing from push path); concurrent pre-commit hooks (6 s → 3 s at best, not worth complexity).

## DRY-019 - No task runner (just, make) beside `tests/run.sh` and `dt` (2026-11-09)

The question was whether `just` or `make` would tidy the test, lint and git-script steps.
The commands in daily use are `tests/run.sh` (its modes), `pre-commit run -a`, `uv run pytest -q -p no:xdist <file>`, `dt`, `git tidy` and `longrun.sh`.
Each already has one owner and one home: the `AGENTS.md` Tests section, `docs/dt.md`, and the `--help` usage of `tests/run.sh`.
Commands such as `tests/run.sh --strict` and `git tidy` are repeated as prose mentions across several docs.
A runner would not remove those mentions, and recipes would only add a second list.

**Decision:** not adopted; no `justfile`.
A recipe is a command string, so every recipe is a second spelling of an entry point that agents and hooks call by path.
Those spellings drift unless a test pins them, and then the test is upkeep for a front door nobody needed.
This repo already refused a wrapper CLI for the same reason (DRY-010).
The unused `brew "just"` line was removed from the Brewfile with this decision.

Strongest case for: a named recipe like `just strict` would replace the `longrun.sh start strict --serial strict:2 -- tests/run.sh --strict` incantation with one word, `just --list` is one discoverable menu, and `just` was already in the Brewfile and unused.
It loses because discovery is served by `tests/run.sh --help` and `dt --help`, and agents read `AGENTS.md` first anyway.
Reopen if a multi-flag command line such as the `longrun.sh start strict --serial strict:2 -- tests/run.sh --strict` incantation is copied verbatim into three docs, or agents repeatedly mistype it.

Rejected: a thin `justfile` of calls to existing scripts (a second front door, a drift test to maintain); `make` (file-target model does not fit, and a `.PHONY` list is the same menu with worse syntax); status quo plus a `just` list in the docs (same duplication).

*See also: [decisions index](../decisions.md)*

## DRY-023 - Pushes gate on the changed scope, not always the full suite (2026-11-09)

The pre-push hook demanded a finished `tests/run.sh --strict` log for every branch push, however small the change.
A push whose changed paths `tests/scope.py` maps to a subset of groups now may show a finished `tests/run.sh --changed=origin/main` log instead.

**Decision:** a path in `everything` or one no group covers still needs `--strict`, which runs once per PR.
Superseded: that fallback is `--fast` ([DRY-025](#dry-025---the-full-run-is-on-request-pushes-gate-on-the-changed-scope-or-the-fast-tier-2026-11-15)).
A missing, wrong-tree, running or failing log is refused with the exact command to run, and main-branch rules are unchanged.
Known limits: the gate reads `tests/suites.toml` from the working tree, not the pushed sha, and a selected suite that skipped for a missing prerequisite passes under `--changed`.
The suites map is the folder seam today (deep modules, simple interfaces, mocks at the folder interface); enforcing it is a follow-up.

Rejected: trusting `--changed` for every push (an unmapped path would ship untested).

## DRY-025 - The full run is on request; pushes gate on the changed scope or the fast tier (2026-11-15)

With today's map applied to the 58 merges since 2026-11-10, 25 touched a path that needed `--strict`.
18 of those only edited the map (`tests/suites.d/*` or `tests/suites.toml`), which adding a test file requires.
A passing `--strict` run took 165 to 172 s and needs Docker; `--fast` took 51 s on the same machine and needs none.
5 of the 7 `--strict` logs still on disk exited non-zero.

**Decision:** a push whose paths map to a subset of groups still needs a `--changed=origin/main` log, which keeps the slow tests of those groups.
A path in `everything`, one no group covers, or a push git cannot scope needs `tests/run.sh --fast`: every group, without the slow and e2e tiers and the container suites.
`tests/suites.d/*` moved from `everything` to the `repo` group: a files table only picks which of its own group's test files a path runs, and `tests/repo/suites_map_test.py` fails a test file that names a path its entry leaves out.
A `--fast` log in which a suite skipped for a missing prerequisite does not count, since `--strict` no longer backs it up on every push.
`tests/run.sh --strict` runs at most once per PR, before the merge, and only when the user asks for it.
Cost accepted: for a change the map sends to every group, the slow and e2e tiers and the wsl and windows suites run only in that requested run.
A files-table edit that drops a read `tests/repo/reads.py` cannot see (a run-time path, Lua, PowerShell) is no longer caught by the push that makes it.

The `windows` group now covers only what its suite reads where `tests/run.sh` can run it (Linux, or the container).
A trace of every file syscall of the container run read `bootstrap.ps1`, `git/gitconfig` and the obsidian and vscode files outside its own folders.
It only checked that 43 sources named by `tests/terminal`'s catalog exist, which the `terminal` group checks natively.
The tests that read `wezterm/`, `wsl/`, `utils/lib` and `harness/managed.json` need native Windows and run by hand there.
`tests/container/windows_reads_test.py` repeats the read trace in the full run and fails a read that does not select the suite.

Replayed over the same 58 merges, by default before and after:

| Per push | Before | After |
|---|---|---|
| Full run, every tier and both containers | 25 | 0 |
| `--fast`, every group without the slow tier | 0 | 13 |
| Needs a Docker engine | 48 | 29 |
| Runs the windows suite | 37 | 3 |
| Runs the whole wezterm suite | 41 | 17 |
| Tracked paths whose change runs the windows suite | 152 | 69 |

Not done: the `wsl` suite still runs whole.
A per-file read trace showed 36 of its 38 test files read a median of 9 tracked files, while `test_layers.py` copies the checkout and `test_config.py` reads 522; the run is 25 to 30 s, so a files table would save little.
The `wezterm` group still covers every `wsl/` path: its Lua builds helper paths at run time and the suite runs natively on macOS, where this trace cannot run.

Rejected:
- pytest-testmon for selection: in a probe it recorded `av/avlib/*.py` for an in-process test and only the test file for `tests/git/ref_hook_test.py`, which runs `bin/guard/protect-refs.sh`. It cannot see shell, Lua, PowerShell or a script run as a subprocess, and the 533 `pure` tests it can see already run in about 8 s.
- A warning when the last full run is old: the user chose on request only.
