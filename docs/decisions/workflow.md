---
tags: [decisions, workflow, todo]
---
# Decisions: planning and worktrees

## DRY-001 - One feature branch, one PR per /todo plan (2026-11-08)

Per-ticket PRs and cherry-picks were the default beside big mode; every plan chose big mode, so the other path had no caller.

**Decision:** retire per-ticket PR routing.
The `Lands:` field leaves the ticket contract; a ticket needing to ship before its plan is its own plan.

Rejected: keeping it as dead opt-in; stacked per-ticket PRs (correct upgrade when CI exists).

## DRY-006 - `dispatch` runs the covering-test selector (2026-11-08)

Eight of nine halts were builders stopping on a `Files:` list that missed the tests covering its paths; prose telling authors to run `tests/scope.py --paths` did not prevent it.

**Decision:** `dispatch` runs `python3 -B <Feature-Worktree>/tests/scope.py --paths <Files:` and refuses a ticket whose `Files` omits test coverage.
This is bookkeeping (reads a path-to-test map, starts no test), so it bends "the helper never runs suites" without breaking the boundary.

Rejected: a `Covering-Tests: <command>` DAG header (arbitrary command in a plan file).

## DRY-007 - Builders get own worktrees; orchestrator owns ticket state (2026-11-05)

A four-ticket dry run on 2026-11-04 reproduced two collisions: one builder's `pre-commit -a` reverted a sibling's edit, and a red test in one tree failed another's `--changed` selection.
The old flow also had builders write `Stage:` into tickets in the primary checkout - a write Claude Code's worktree isolation refuses.

**Decision:** orchestrator cuts one worktree per ticket from the feature branch tip; builders commit on their own branch and report back.
Landing works like a merge queue:
each ticket tested on top of landed ones; failed ticket ejected, rebuilt on new tip.

Rejected: harness-level builder isolation (Cursor's runner still hits primary checkout); picking onto feature branch then testing; full-wave test-first (saves clean runs but adds second mode).

## DRY-008 - Bookkeeping uses deterministic helper (2026-11-05)

The wave protocol left the orchestrator editing tickets, copying reports, filling briefs by hand.
Commit `Landed:` by rewriting each rebase was error-prone.

**Decision:** `skills/todo/scripts/todo.py` owns mechanical operations - verifies worktree, branch, scope, evidence before changes.
Uncommitted build mode retired; workflow requires local commits.
Reject pushing without authorization.


*See also: [decisions index](../decisions.md)*
