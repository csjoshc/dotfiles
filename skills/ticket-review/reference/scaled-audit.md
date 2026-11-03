# Reviewing multiple tickets

Review tickets in manageable batches.
Delegate independent reviews when requested or when the applicable workflow permits it; see `../../shared/SUBAGENTS.md`.

Give each reviewer the ticket path, relevant entries in `../../shared/ANTI_PATTERNS.md`, and the project context needed to verify claims.
Ask for evidence-backed findings and fixes, not a line for every entry.
The parent reconciles findings and reports blockers.
Write `.agent-local/plan/critic-report.md` only when requested.

Select entries by the behavior and boundaries affected, not just filenames.
For example, a runtime change may need AP-20, AP-22, AP-23, and AP-26 even when the operator command itself is unchanged.
