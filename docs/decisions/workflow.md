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
Superseded in mechanism: `dispatch` now reads the feature's test-impact records through `impact.readers` itself, with the same leave-out and refusal; a feature with no `test-impact.toml` gets no covering check, as one with no selector did (2026-12-05).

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

## DRY-022 - Agents stage merges, not bodies; the guards stay as written (2026-11-10)

No rule changes.
The cleanup question assumed an agent must stage a PR or commit body.
It does not: no block requires staging text, and an inline `gh pr create --body` or `git commit -m` runs.

What each layer blocks, with the rule behind it:
- `skills/hooks/merge-gate.py` `PATTERNS` (`gh pr merge`, `gh pr review --approve`, the REST merge, branch-merge, ref and contents routes) and `MCP_BLOCKED`: the global rule "never merge, approve or enable auto-merge unless the user says merge #N".
- `config/cc-safety-net/rules/gh-gate/rulebook.json` rules `no-pr-merge` and `no-pr-approve`: the same two rules for a plain `gh` call, as a second layer.
- `git/gh-guard.sh` `action` (merge, approve, API and GraphQL variants): the same, with a typed confirmation on a real terminal.
- `merge-gate.py` `PROTECTED` (`main`, `master`, `dev`), the primary-checkout switch block, the `--no-verify` and `SKIP=` blocks, and `bin/guard/protect-branches.sh`: the main-branch rules and "commits blocked by pre-commit hooks".
- `bin/guard/reject-agent-trailer.sh`, called by the commit-msg stub and by `gh-guard.sh` for `--body`, `--body-file`, `--notes`, `--subject`, close comments and non-GET `gh api` fields: "no co-author lines in commits, no signatures in PR bodies or comments".
It reads text only and blocks nothing else in a body.
- `skills/shared/scripts/side-pane.sh stage` (exit 2 on a newline, exit 3 on a `gh pr merge` GitHub does not report MERGEABLE) and the `STAGE_ONLY` pattern in `merge-gate.py`: staging is the allowed route for a command the agent must not run, so it must be one line, single-quoted and unexpanded, or it would run unreviewed.

Where staging is real friction, from the repo history:
- A merge, an approval, sudo and auth: the agent cannot run them, so it types them into a pane (#207, #291).
- A staged command that wrapped in Warp ran as two commands, which set the 80-character and one-action-per-argument limits.
- A squash merge needs `--body-file` with the commit messages minus agent trailers, so staging a merge takes a prepared file; GitHub's default body would carry the trailers and main cannot be force-pushed to fix it.
- `gh-guard.sh` fails closed on an unreadable `--body-file` path, so a body file the agent has not written yet blocks with "pass the text inline".
- A real signature-shaped line (`Written by Codex`) in a quoted example blocks until reworded; human co-authors and prose such as "a compiler" or "decline" pass (`tests/bootstrap/commit_msg_guard_test.py`).

Strongest case for keeping every block: the guards are the only enforcement of rules that are otherwise prose, they fail closed on purpose, and a session that never loads `AGENTS.md` still obeys them.
Every merge, approve and force-push block matches a written rule, and the user's own terminal bypasses all of them.

Strongest case for loosening: the signature scan reads issue and release text and every non-GET `gh api` field, wider than the written "PR bodies or comments", and `dev` is protected in `merge-gate.py` but not named in `AGENTS.md`.
Neither is a stricter block in practice: issue and release text is posted text an agent signs the same way, the scan matches only signature and co-author lines, and `dev` is a default-branch name of the same class as `main`.
Loosening either buys no saved staging, since neither forces a body to be staged, and the `dev` block falls under the main-branch guard that must not weaken.

**Decision:** change no rule.
Staging stays limited to what the agent may not run: merges, approvals, sudo and auth.
A body that needs staging because a signature line tripped the scan is reworded, not bypassed.

Rejected: letting an agent run a `gh pr merge` that `side-pane.sh` already proved mergeable (the global rule reserves the merge for the user); dropping the `dev` block (it is part of the main-branch guard).


*See also: [decisions index](../decisions.md)*
