# PR Fix Workflow

## Gather and assess

Read the current diff, review threads and surrounding code.
Ignore resolved or outdated comments and status-only bot messages.
Check each remaining request against requirements and existing behavior; report an incorrect or ambiguous request with evidence.
Load the matching platform context when a comment depends on platform-specific behavior.
Order actionable fixes by risk and dependency, keeping related tests and consumer updates with their fix.

## Fix and verify

For each independent finding, read its context, reproduce user-facing bugs, apply the smallest coherent correction and run relevant verification.
A finding names a defect class: fix every listed `instance` and search the change for unlisted ones, or report the ones left with a reason.
Preserve unrelated edits and behavior outside the established contract.
Use a suggestion verbatim when correct; when it is broken and its intent is clear, correct it and explain the deviation.
If a test exposes a source defect, fix the defect when it is in scope instead of changing the expected result to match broken behavior.

For a claimed test, use a targeted failure scenario or `mutation-critic` when needed to establish that it detects the relevant failure.
If the test is stale, strengthen the assertion or add a test in scope, then rerun it.
Report an unverified gap if a meaningful check cannot be established.

When verification fails, inspect the error, distinguish pre-existing failures, and try an evidence-based correction.
Continue while progress is possible and within the available budget.
If stalled or unsafe, leave the finding unresolved, preserve the user's work and report the failure and next action.
Continue independent fixes where safe.

## Final verification and report

Run applicable project checks on the final state, inspect all changed hunks and required consumer updates, and recheck areas affected by fixes.
Report fixed and unresolved findings, commands and results, and pre-existing failures separately.
A re-review of these fixes is the next `pr-review` round: delta only, inside its three-round cap.
Follow the invoking task's commit authority and the user's push and merge rules.
