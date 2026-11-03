---
name: pr-fix
description: "Addresses PR review feedback with evidence and per-fix verification. Use when fixing review comments."
---

# PR Fix

Address actionable review feedback one fix at a time.
Read [WORKFLOW.md](WORKFLOW.md) before the first fix and [COMMENT_TYPES.md](COMMENT_TYPES.md) for relevant comment types.

1. Gather the current diff and comments; skip resolved, outdated and status-only comments.
2. Validate each request against the contract and code, then order the work by risk and dependencies.
3. Apply the smallest coherent fix, including required tests and consumers; verify before the next independent fix.
4. Diagnose verification failures and continue while there is a credible next step.
   If progress stalls, preserve unrelated edits and report the unresolved finding, evidence and next action.
5. Inspect the final diff and run applicable aggregate checks (long ones per [LONG_RUNNING_CHECKS.md](../shared/LONG_RUNNING_CHECKS.md)); report fixed and unresolved findings and verification.

Reproduce user-facing bugs before fixing them.
Preserve existing behavior except where the established contract or feedback calls for a correction.
Treat reviewer suggestions as proposals: verify them and correct a broken suggestion when its intent is clear.
If a claimed test is stale, strengthen it or add a meaningful test within scope; report any remaining gap.
Apply the [change-quality pass](../shared/QUALITY_RUBRIC.md#change-quality-pass) before verification.

Commit local fixes when authorized by the task, respecting explicit no-commit instructions.
Push only when the user says push; merge or approve only under the user's explicit merge instruction.
