---
tags: [decisions, tests, ci]
---
# Decisions: tests and CI

## DRY-003 - No hosted CI (2026-11-02 / 2026-11-07)

GitHub Actions stopped on 2026-11-04 (billing account not renewed); earlier Mac runners sat queued 15 min and were cancelled twice.

**Decision:** `tests/run.sh --strict` is the gate, run locally.
Off Linux, WSL and Windows suites run in a throwaway Ubuntu container replacing hosted jobs.
Push gate refuses non-main branch pushes until `.agent-local/logs` holds a finished `--strict` log.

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
A missing, wrong-tree, running or failing log is refused with the exact command to run, and main-branch rules are unchanged.
Known limits: the gate reads `tests/suites.toml` from the working tree, not the pushed sha, and a selected suite that skipped for a missing prerequisite passes under `--changed`.
The suites map is the folder seam today (deep modules, simple interfaces, mocks at the folder interface); enforcing it is a follow-up.

Rejected: trusting `--changed` for every push (an unmapped path would ship untested).
