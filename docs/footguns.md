---
tags: [footguns, tests]
---
# Footguns

Known traps that cause repeated mistakes.
Not decisions: things to check before acting.

## tmux `test_tmux_exit` flakes ~1 in 5

A dead pane's process is never reaped (tmux 3.4), so no exit status arrives.
Rerun before debugging.

## Process start cost inflates parallel test budgets

A process start costs ~7 ms here; spawn throughput stops scaling past 8 workers.
`tests/run.sh --strict` suites run one-at-a-time to avoid budget false positives from concurrent contention.
If a suite feels slow under `--budgets`, check worker overlap, not the test itself.
(`skills/tdd/TEST_CRAFT.md#fast-suites` has details.)

## `longrun.sh --serial strict:2` lock is process-based

The queue is a file lock, not a daemon.
A dead holder releases it and the suite restarts.
Don't type into the agent's pane to "resume" - that sends input to the agent as user chat text.
([decisions](./decisions/testing.md) has the history.)

## `tests/run.sh --strict` requires Docker

Missing Docker = `missing: docker` skip, which counts as failure under `--strict`.
The container runs the WSL and Windows suites on Mac/Linux hosts.
Don't try to work around it with fake images - plain `ubuntu:24.04` covers everything the spike tried.

## `--strict` excurses `(over budget only)` but still costs 4+ minutes per push

That run enforces test time budgets serially over the overlapping suites.
It's useful when a change touches tests, but it's not part of the push gate anymore (see [push gate decision](./decisions/testing.md#dry-005---push-gate-budgets-separate-from-strict-2026-11-08)).

## Builders collide in shared worktrees without isolation

Two agents writing the same file silently overwrite each other's diffs.
One agent triggering another's test selection failure.
Always give builders their own worktree - the orchestrator cuts these from the feature branch tip.
([builders get own worktrees](./decisions/workflow.md#dry-007---builders-get-own-worktrees-orchestrator-owns-ticket-state-2026-11-05).)
