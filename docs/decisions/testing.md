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
`--budgets` is the separate serialized run for test changes or slow suites.

Rejected: budgets on CPU time / per-suite (less certain payoff than removing from push path); concurrent pre-commit hooks (6 s → 3 s at best, not worth complexity).


*See also: [decisions index](../decisions.md)*
