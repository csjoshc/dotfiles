---
name: retro
description: Retrospective on a coding session or the repo's history that proposes fixes to the agent's environment.
disable-model-invocation: true
---

# Retro

Find what in the environment (files, checks, steering, tools) made the session or the repo's history slower or wrong, and propose where each fix lives.
Adapted from Matt Pocock's `retro` skill (MIT).

## Source

Name the source first; it sets what counts as evidence.

- **Session** (default): the session the user names, this one unless they give another, or a log path they hand over.
  Assume no log location for any harness; if the named log can't be read, ask for the path.
- **History**: the repository since a ref the user names, defaulting to the last 90 days on the default branch.
  Reach for it when a mistake recurs across sessions, where no single log holds it.
  Procedure: [HISTORY.md](HISTORY.md).

Before proposing a check, read the repo's own check command (lint, typecheck, test scripts, hook config).

## Categories

- **Navigation:** the agent took long to find a file or fact, or tripped on a hidden dependency. Fix: a pointer in AGENTS.md or a doc.
- **Automated checks:** a mistake a lint rule, type check, test or hook could have caught. An existing check that is unwired or broken is the finding. A repo with no hook and no CI running its checks is a finding too.
- **Coding standards:** review missed a mistake, or a rule is unclear or stale.
- **AGENTS.md bloat:** steering in the repo or global AGENTS.md that belongs in a standards file or a check.
- **Tool economy:** expensive or repeated tool calls, or a CLI or MCP tool that wastes tokens.
- **No-ops:** steering lines that change no behaviour. Cut them.
- **Information access:** a fact the agent needed but could not reach, such as dev server logs or read-only access to a service.

## Where each fix goes

Sort every finding once:

- **Mechanical** (a fixed pattern, banned API, import shape, file location): the strongest level below that stops the mistake, 1 first.
- **Judgement call** (consistency, fit with surrounding code): a standards file, because review is where it is enforced.
  The numbered ladder below orders mechanical findings only.

1. **Architecture.** One owner per piece of state, one supported way to do the task, old way deleted.
   The wrong import fails, the stale copy is gone, the hand-synced list is the one source of truth.
   A lint that bans a copy leaves the copy for the next agent to find; deleting it does not.
   Homes: `../standards/LAYERS.md`, `../standards/MODULARITY.md`, `../standards/FACETS.md`.
2. **Types, then a check whose message names the fix.** Make the bad state unwritable; where the shape cannot express it, a lint, hook or CI job that names the file, type or function to use instead.
   In `~/dotfiles/skills`, `hooks/` or `skillsmith/scripts/skill_audit.py`.
   Where the pattern is already widespread, fail only on additions and leave the backlog: [ratchets](../tdd/TEST_CRAFT.md#suite-gates-and-ratchets).
3. **A test.** The behaviour test that would have failed.
   Fix or delete a test that still passes when the behaviour it checks breaks, or that fails when only the internals change.
4. **A standards line or an AGENTS.md pointer, last.** Nothing fails when an agent skips it, so it carries only judgment no check can take.

Keep AGENTS.md to navigation pointers and rules every session needs.
Standards are read at review time, so they carry the rules review enforces.
Before adding a hook, apply `~/dotfiles/skills/shared/HOOK_PRINCIPLES.md`; a hook that costs more than the miss it prevents is a downgrade.

## Mechanical gate

Never write the same comment twice. A mechanical finding is not resolved by
fixing the one instance — it is resolved only when a deterministic check will
catch the next instance. For each mechanical finding, the outcome must be one
of, in order of preference:

1. **Checked** — a lint rule, commit hook, CI job, audit-script assertion or
   test now fails on the pattern. Prove it on the real mistake: run the check over
   the commit, file or diff that caused the correction and show it fail (red),
   then pass once the fix lands (green). A pattern you invent afterwards proves
   the pattern, not the occurrence.
2. **Deferred** — the user explicitly accepts no check, with a one-line reason
   recorded in the finding (e.g. "too rare to be worth a rule").

"Noted" and "fixed by hand" are not valid outcomes for a mechanical finding.
Judgement-call findings are exempt: they go to a standards file and are
enforced at review time, not by a check.
Level 4 of the ladder is judgement-only, so it takes that exemption too.

A correction against a rule that is already written is a repeat: the rule did
not hold, so move it to a higher level in the same change instead of restating it.

## Output

List findings by severity, highest first.
For each: what happened (a session quote or step, or the commits and PRs), the category, the level its fix takes, and its destination file or check.
For a history class, add its two instances as evidence and name why each higher level did not work.
Apply only the fixes the user approves.
