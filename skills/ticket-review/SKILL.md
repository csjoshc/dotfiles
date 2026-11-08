---
name: ticket-review
description: "Audits .agent-local/tickets/ before build for dependency, security and scope blockers. Use when checking ticket readiness before implementation."
---

# ticket-review

Optional specialist review for ticket readiness, dependency safety, and standards alignment.
It does not write code, and it is not a `/todo` pipeline gate.
Use it when the user asks for a pre-build audit of `.agent-local/tickets/`.

## Quick Start

1. Read each ticket against [`~/dotfiles/skills/shared/TICKET_CONTRACT.md`](../shared/TICKET_CONTRACT.md).
2. Review applicable risks against the [shared anti-patterns](../shared/ANTI_PATTERNS.md).
3. Auto-resolve only when standards already answer the question.
4. Return `PASS` or `BLOCKED` per ticket, with evidence for every finding.

## What the critic judges

These need a reader, not a script:

- **Load-bearing checks:** does each AC's check prove its Then clause, or could it pass while the behaviour is broken (a grep that matches the prompt, a test that asserts only the return value, a preservation check standing in for a behaviour)?
- **Test names:** a test id names the behaviour (`test_rejects_expired_token`), never `works`, `handles` or `should`.
- **Facts:** claims about other code (a function exists, a branch contains a commit, a tool takes a flag) are checked against the code or the tool, not taken on trust.
- **Files coverage:** the tests that read the ticket's changed paths are in `Files` (in `~/dotfiles`, `python3 -B tests/scope.py --paths <paths>` names them); a missing one is a BLOCKER, since the builder will stop on it and the ticket comes back for a re-scope.
- **Design:** can the change be bypassed by the thing it guards against, does it widen blast radius, does it leak data across a boundary, does it conflict with a settled PRD decision?
- **Tiers:** each AC's tier matches the PRD risk surface.

A `BLOCKER` makes the ticket `FAIL`. A `WARN` is recorded but does not block.
Do not change ticket files or stages; route failures to spec.

## Risk audit

Use the shared catalog for applicable risks; report only findings (`BLOCKER` or `WARN`) with evidence and remediation.
Use the catalog's AP IDs when naming findings.

- Check relevant scope, trust boundaries, dependencies, success criteria, and evidence.
- For runtime changes, check the affected artifact and operator entry point.
- For a `/todo` build wave, use the [evidence reviewer](../shared/EVIDENCE_REVIEWER.md).

**More than 5 tickets:** subagents are suggested (see `~/dotfiles/skills/shared/SUBAGENTS.md`); otherwise audit in batches inline. When delegating, provide the ticket, relevant catalog entries, and project context. Any BLOCKER is reported to the user; `/todo` does not wait on this skill. See [references/scaled-audit.md](references/scaled-audit.md).

## E2E Validation Gap

Check whether the proposed evidence covers the integration risks introduced by the ticket.
When runtime or pipeline behavior is material, require a check at that boundary or report the gap.
See [references/e2e-validation-gap.md](references/e2e-validation-gap.md).

## Auto-Resolution Policy

Resolve questions from the ticket, project instructions, code, and applicable standards.
Mark a blocker when a consequential unresolved decision prevents safe implementation; do not block on a missing generic standard alone.

## Output Contract

Reply with one line per ticket, then findings:

```markdown
PASS T-1
FAIL T-2: <reasons, semicolon separated>

## T-2
- BLOCKER AP-28: <finding> (<file:line or section>). Fix: <remediation>.
- WARN AP-30: <finding>. Fix: <remediation>.
```

Write `.agent-local/plan/critic-report.md` only if the user asks to persist the audit.

## Assumptions and Escalation

Canonical assumption tiers: [`~/dotfiles/skills/shared/ASSUMPTION_TIERS.md`](../shared/ASSUMPTION_TIERS.md)

Escalate immediately when:

- A consequential safety or security decision is unresolved
- Architecture decisions conflict and no authority is declared
- Required evidence cannot be established from ticket + standards

## Specialized Review Rules

1. Specialist lens only (ticket readiness/risk), not generic code review.
2. Ask load-bearing questions before judgement; skip mechanical theater.
3. Evidence-backed findings only.
4. Clear separation from build/spec agents.

## Companion files

Read only when the situation matches:

- [shared anti-patterns](../shared/ANTI_PATTERNS.md): risk signals and probes (read for every audit)
- [`~/dotfiles/skills/shared/TICKET_CONTRACT.md`](../shared/TICKET_CONTRACT.md): the ticket format
- [references/scaled-audit.md](references/scaled-audit.md): auditing more than 5 tickets; which patterns apply to which ticket surface
- [references/e2e-validation-gap.md](references/e2e-validation-gap.md): the ticket has no E2E validation strategy
- [examples/audit-findings.md](examples/audit-findings.md): what good findings look like
- [references/integration.md](references/integration.md): how this skill hands off to spec, tdd, onboard and cleanup
- [references/super-prompts.md](references/super-prompts.md): ready-made prompt pack
- [`~/dotfiles/skills/shared/QUALITY_RUBRIC.md`](../shared/QUALITY_RUBRIC.md): supplementary rubric (M1-M12, Tiers A-I)
