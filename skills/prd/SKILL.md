---
name: prd
description: "Draft a PRD for a fuzzy idea through collaborative question rounds."
disable-model-invocation: true
---

# prd

Use this skill when the user wants to convert rough ideas into a high-quality PRD and ticket set while staying in one interactive conversation.

## TL;DR (Quick Start)

Interactive PRD expansion and ticket drafting workflow with explicit in-session fan-out, human checkpoints, and final synthesis.

**When to use:** "write a PRD", "plan this feature", "draft tickets", "turn ideas into implementation-ready tickets".

**Invocation:** `/prd <feature-description>`

## Decision Tree

1. **Is the request a vague idea or a structured spec?**
   - Vague idea → Start with intake and ambiguity triage
   - Structured spec → Skip to synthesis pass

2. **Does the user want fan-out analysis?**
   - YES → Run subagents for product, codebase, alternatives/risk facets
   - NO → Continue with main thread only

3. **Are there irreversible architectural choices?**
   - YES → Escalate at HITL gate before finalizing
   - NO → Proceed to ticket drafting

## Workflow

See companion files in `references/` for detailed templates and subagent prompts.

## Goals

1. Keep the workflow interactive and transparent.
2. Keep one shared context in-session.
3. Use explicit fan-out (subagents) only for bounded sidecar analysis.
4. Synthesize a single coherent final output with resolved ambiguities and clear acceptance criteria.

## Progressive Disclosure

Load companion files only when needed:
- `references/workflow-map.md`: stage map and gate rules
- `references/fanout-subagents.md`: role definitions and subagent prompts
- `references/ambiguity-and-acceptance.md`: ambiguity resolution and acceptance criteria rubric
- `~/dotfiles/skills/shared/PRD_TEMPLATES.md`: PRD and ticket output format (see "prd-specific templates" section)

## Operating Rules

1. Start with a short intake summary of what you understood.
2. Ask only high-leverage questions, in rounds per `~/dotfiles/skills/shared/GRILLING.md`.
3. **If challenge output exists**, reference its findings on counterarguments and ruled-out alternatives. Do not re-debate settled decisions.
4. **If no prior analysis**, ask high-leverage questions to surface doubts and assumptions — avoid repeating challenge's work.
5. Keep a visible `Decision Ledger` with:
- decided
- assumed
- open (needs human)
- **named** — every public-facing name the PRD introduces, with its coupling profile (`vendor` / `runtime` / `cycle` / `ticket` / `scope`) and the rename cost if the coupled token changes (see *Naming audit* in Session Flow)
6. If the user asked for fan-out or delegated analysis, run explicit subagent tasks for non-blocking facets.
7. Do not block the main thread on every subagent result; continue local synthesis while they run.
8. Reconcile conflicts explicitly before finalizing outputs.

## Session Flow

1. Intake and framing
2. Ambiguity triage (what must be answered now vs later)
3. Fan-out facet analysis (product, codebase, alternatives/risk, optional QA/release)
3.5. **Naming audit** — before synthesis, scan the PRD draft for names that bake in cycle / ticket / gate / vendor / runtime tokens. (See *Naming audit* below.) Loop a HITL question for each ambiguous case before the names solidify in tickets.
4. Synthesis pass (single narrative PRD)
5. Ticket drafting pass (clear AC, dependencies, unknowns)
6. Final review with the user (targeted edits)

### Naming audit (step 3.5)

The cheapest place to fix a name is in the PRD; the most expensive
is after the rename hits 11 referrers across `Makefile`, `Dockerfile`,
scripts, docs, tests, and helm values. Run this audit *before* the
synthesis pass freezes the vocabulary.

For every named entity the PRD introduces — config file, env var,
HTTP path, public function, error code, artifact directory,
deployable artifact name, doc title — apply two questions:

1. **Coupling check.** Does the name encode a *cycle*, *ticket*,
   *gate*, *slice*, *vendor*, or *runtime* token? If yes, is the
   thing being named *intrinsically* tied to that token (a vendor
   adapter, a per-runtime catalog row), or is it the abstraction
   the PRD claims is generic?

2. **Rename-cost check.** If next quarter the operator swaps the
   coupled token (cycle closes, ticket renumbers, vendor changes,
   runtime swaps), how many files / paths / docs change? If the
   answer is more than zero on a name the PRD says is abstract,
   the name is wrong now.

Record each decision in the PRD's Decision Ledger:

```yaml
- name: agent.local.yaml
  coupling: [runtime]  # would be coupled if named agent.local-<vendor>.yaml
  decision: runtime-agnostic; runtime selected via LLM_RUNTIME env
  justification: |
    PRD §5 commits to supporting several LLM runtimes. The config
    filename must outlive any one of those choices.

- name: proof/stack-smoke/
  coupling: [test-scope]  # NOT cycle-coupled — describes the test
  decision: feature-scoped; env-overridable via PROOF_DIR
  justification: |
    Per-cycle artifact directories rot; this name describes the
    test, and CI can set PROOF_DIR for per-cycle archival.

- name: scripts/verify-llm-config.sh
  coupling: [scope]  # NOT ticket-coupled
  decision: keep — verifies LLM config invariant, not a ticket gate
```

Names that fail the audit and can't be justified surface as a
HITL question (see *HITL Policy* gate 1 — scope boundary
decisions): "PRD §X names this `agent.local-<vendor>.yaml` but §Y says
the runtime is configurable. Which is wrong — the name or the
commitment?" The user picks; the answer goes in the ledger.

This audit is the upstream analog of `challenge`'s Naming-Test
coupling sub-test and `ticket-review` Pattern 15. Catching the
issue at PRD time means the ticket-review check is a no-op.

## Divergent thinking lenses

<!-- merged from addyosmani/agent-skills idea-refine -->

Apply during fan-out / ambiguity triage to expand the option space before converging. Pick lenses that fit the idea — don't run all mechanically. Generate 5-8 variations, not 20.

| Lens | Prompt |
|---|---|
| Inversion | What if we did the opposite? |
| Constraint removal | What if budget / time / tech weren't factors? |
| Audience shift | What if this were for a different user? |
| Combination | What if we merged this with an adjacent feature? |
| Simplification | What's the version that's 10x simpler? |
| 10x version | What does this look like at massive scale? |
| Expert lens | What would domain experts find obvious that outsiders miss? |

After expansion, cluster into 2-3 distinct directions and stress-test against user value, feasibility, and differentiation before the synthesis pass.

## HITL Policy

Escalate to user only at these gates:
1. Scope boundary decisions
2. KPI / success metric definitions
3. Irreversible architectural choices
4. Compliance/security/privacy-impacting behavior
5. Launch criteria and rollback policy

For each gate, present:
1. Recommendation
2. 1-2 alternatives
3. Impact on timeline/risk

## Expected Deliverables

Two durable artifacts written to disk:

1. **`.agent-local/plan/PRD.md`** — PRD draft with explicit assumptions and unresolved
   questions.
2. **`.agent-local/plan/task-sequence.md`** — ordered task placeholders (title +
   one-line intent + dependencies + 2–3 invariant ACs). **Placeholders, not
   tickets.** `spec` consumes these and expands each into
   `.agent-local/tickets/NN-<slug>.md`.

Plus session-only outputs:
- Follow-up question pack for unresolved blockers
- All prose passes `/stop-slop` before delivery

## First Response Contract (When Skill Is Invoked)

In the first response after invocation:
1. Confirm objective and constraints in 3-6 bullets.
2. Propose the immediate plan for this session.
3. Ask the smallest set of clarification questions needed to start drafting, formatted per `~/dotfiles/skills/shared/GRILLING.md`.

## Assumptions & Escalation

See [`~/dotfiles/skills/shared/ASSUMPTION_TIERS.md`](../shared/ASSUMPTION_TIERS.md) for canonical tier definitions.

**Domain-specific examples for prd:**
- **Tier 1 (reversible):** Ticket naming, ordering — proceed, flag for review
- **Tier 2 (architecture):** Feature scope boundaries, dependency sequencing — check STANDARDS.md
- **Tier 3 (security):** Compliance/privacy-impacting features — always block for human confirmation

## Examples (Few-Shot)

**Example 1: New feature PRD**
Input: "We need a user onboarding flow with email verification"
Output: Intake → Ambiguity triage → PRD draft → Ticket pack (onboarding page, email service, verification endpoint, analytics)

**Example 2: Feature expansion**
Input: "Turn this 2-line idea into a full PRD with tickets"
Output: Intake → Fan-out analysis → Synthesis → 8-ticket pack with dependencies and acceptance criteria

---

**Editing this skill?** Use [`~/dotfiles/skills/skillsmith`](../skillsmith) for skill creation guidelines.
