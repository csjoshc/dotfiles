# Assumptions and decisions

Use these tiers to assess the consequence of an unresolved assumption, not as automatic approval rules.
User instructions, project rules, and existing approvals take precedence.
Do not confuse these tiers with a ticket's T1/T2/T3 test-risk ratings.

## Assess the assumption

1. Check the request, relevant code, project instructions, and applicable standards.
   Distinguish observed facts and user decisions from inferences.
2. Estimate the consequence if the inference is wrong.
   Tier 1 is easy to reverse; Tier 2 affects a meaningful design or contract; Tier 3 can cause material security, safety, privacy, or data harm.
   The tier depends on the actual change, not just whether it touches an API, schema, or multiple files.
3. Resolve what you can from evidence or an authorized, reversible check.
   Record assumptions that affect the outcome and state how to validate them.
4. Proceed when the decision is within the authorized scope and existing rules resolve it.
   Reuse prior approval; tests or feature flags alone do not authorize a decision.
5. Ask when a consequential choice is unresolved, conflicts with an existing decision, exceeds authorization, or the success criteria cannot be inferred.
   Continue work that does not depend on the answer.

When deferring an unresolved assumption, name its risk and the check or decision that will resolve it.
Use a register only when the work needs one; do not label observed facts as assumptions.
File count and the number of affected layers are not approval gates.

For source-change boundaries and prior approvals, follow [the change-quality pass](QUALITY_RUBRIC.md#change-quality-pass).
