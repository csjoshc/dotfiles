# PRD: pullcheck

Status: DRAFT

## Problem Statement

After `git pull` in their config repo, the operator cannot tell which parts changed.
They re-run every setup script, or forget the one that mattered.

## Solution

`pullcheck <old> <new>` prints each component whose files changed between two commits.
The operator pipes it into `xargs -n1 ./run-setup`, so only those components' setup scripts re-run.

## User Stories

1. As the operator, I want pullcheck to print every component whose files changed in a pull, so that exactly those setup scripts re-run.
2. As the operator, I want empty output when the pull needs no re-run, so that `xargs` runs nothing.

## Implementation Decisions

- One Python module, `pullcheck.py`, standard library only.
- `components.toml` maps each component to the path prefixes it owns.
- Changed paths come from `git diff --name-only <old> <new>`.

## Testing Decisions

- Seam: stdout and exit code of `pullcheck <old> <new>`, run against a temporary git repo.

## Out of Scope

- Running setup scripts; pullcheck only reports.
- Watching for pulls; the operator runs it by hand.
