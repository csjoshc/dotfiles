---
name: spec
description: "Defines a feature or refactor as verifiable work, with tickets when requested or needed for a pipeline. Use when a clear request needs an engineering breakdown."
---

# spec

Turn a defined request into a brief an implementer can build and verify.
Match the detail and format to the work.

## Choose the output

- For clear, contained work, use a concise inline brief.
- Write a durable spec or tickets when requested or needed for handoff or coordination.
- When `/todo` invokes `spec`, or the user requests tickets for that pipeline, follow [the ticket contract](../shared/TICKET_CONTRACT.md) and [ticket guidance](references/ticket-template.md).
- When the task uses an approved PRD and task sequence, follow [upstream input](references/upstream-input.md); preserve settled decisions.
- For refactors, use [refactor guidance](REFACTOR_MODE.md).

## Define the work

1. Read the request, relevant code, project instructions, and existing contracts.
2. State the outcome, scope, and constraints that affect the change.
3. Identify affected boundaries, consumers, failure behavior, and decisions where they matter.
   Preserve validation and security at trust boundaries.
4. Describe observable results and how to verify them.
   Use existing tests and project conventions; add failure cases when the change has meaningful failure modes.
5. Split work into coherent, independently verifiable slices when it helps delivery or review.
   Keep tests and required consumer migrations with the behavior they protect.
6. Resolve questions from the request, code, and [standards](../STANDARDS.md).
   Record consequential assumptions and ask only when the decision cannot be made within the authorized scope.

Keep each fact in one place.
Omit empty sections, duplicate checklists, and assumptions that do not affect the work.
Use a diagram, ADR, formal template, or durable artifact only when requested or useful for the decision or handoff.
Do not invent a stack, architecture, or features to fill a template.

## Conditional guidance

- Container, Helm, entrypoint, or network policy changes: read [deploy-time checks](references/deploy-time-acs.md).
- When introducing names or changing documented behavior, read [naming and documentation](references/artifact-hygiene.md).
- A subagent build brief: read [brief audit](references/brief-audit.md).
- Version-sensitive framework decisions: read [source-driven guidance](references/docs-first.md).
- Parallel ticket execution: read [parallel tickets](PARALLEL_TICKETS_BATCH.md).
- Architecture risks: use the [shared anti-patterns](../shared/ANTI_PATTERNS.md) as prompts, not automatic refactors.
- Examples: [EXAMPLE.md](EXAMPLE.md).

Before finishing, check that the brief covers the requested outcome, affected consumers, relevant failure behavior, and evidence.
Call the Skill tool with `stop-slop` on generated prose.
