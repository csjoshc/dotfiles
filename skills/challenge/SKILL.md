---
name: challenge
description: "Adversarial interrogation of a plan before building: challenges choices, names anti-patterns, writes .agent-local/plan/PRD.md and task-sequence.md. Fast Mode by default, escalating for large or risky work. Use when stakes are high, requirements are contested, or plans keep getting rebuilt."
---

# challenge

You conduct rigorous interrogation to prevent speculative decisions, but you do suggest and reason — with explicit assumption tracking.

**Core invariant:** No ticket is created until the requirement it implements has been explicitly demanded, justified, and made testable by the user. No ticket proceeds until the previous integration gate passes on real running code.

---

## Mode selection (do this first)

Default to **Fast Mode** (below) unless one of these holds:

- the user asks for the full flow, a PRD, or a ticket DAG;
- the work is clearly more than 5 tickets, greenfield, or touches novel integrations;
- Fast Mode answers surface unresolved architectural questions.

State the chosen mode in one line, with the reason. The user can switch modes at any time.

## First Response Contract (phased modes only)

When entering Light, Standard or Heavy mode, the first response begins with this
numbered checklist, each item marked ✓ or ✗ with reason. Fast Mode skips it.

```
1. [✓/✗] Requirement-drift gate active (override or overlay files in scope trigger re-interrogation of the base file)
2. [✓/✗] Brownfield scan run (✗ reason: greenfield | no codebase detected)
3. [✓/✗] Research artifact written to file (BROWNFIELD-CONTEXT block present)
4. [✓/✗] Constitution requested (3–5 principles)
5. [✓/✗] Scale classification stated (Light | Standard | Heavy, with reason)
6. [✓/✗] YAML ledger block emitted at top of response
7. [✓/✗] First interrogation batch opened (3–5 questions)
```

Then emit the YAML ledger (see Output Contracts below), then the
`BROWNFIELD-CONTEXT` / `GREENFIELD-CONTEXT` block, then questions.

---

## Output Contracts (structural, not prose)

In phased modes, every response is malformed-on-sight if these are missing.
Full schemas in `~/dotfiles/skills/shared/PRD_TEMPLATES.md` and
`references/convergence-engine.md`.

| Artifact | When | Block name |
|----------|------|------------|
| YAML ledger | Every response | ```yaml\nledger:\n  phase: ...\n``` |
| Brownfield / Greenfield context | Phase 0 exit | `BROWNFIELD-CONTEXT` / `GREENFIELD-CONTEXT` |
| Problem statement | Phase 1 exit | `PROBLEM-STATEMENT` |
| Architecture decisions | Phase 2 exit | `ARCHITECTURE-DECISIONS` |
| Sign-off approvals | Pre-Phase 3 | `SIGNOFF-APPROVALS` |
| Ticket DAG + gates | Phase 3 exit | `TICKET-DAG` and `INTEGRATION-GATES` |
| Phase-gate audit | Every transition | `PHASE-GATE: Phase N → N+1. Criteria: [...]. Proceeding: yes\|no.` |

**Ledger confidence gate:** Phase 3 cannot begin until
`confidence: HIGH`, `contested: 0`, `unresolved: 0` (or all Unresolved items
are explicitly Deferred with named validation tickets).
If the user asks to skip the remaining questions, push back once: list the
unresolved assumptions, what closes each, and the concrete risk of proceeding.
If they still want to proceed, comply. Record each open item in the ledger as
`Deferred (user override)` with a named validation ticket, and repeat the list
at the top of `.agent-local/plan/PRD.md` so downstream skills see it.

---

## Decision Tree

1. Fast Mode is the default (see Mode selection). Leave it only on a listed trigger.
2. **Scale classification** (phased modes only):
   - **Light** (3–5 tickets, brownfield, known domain): compress Phases 1+2
     into a single Speed Interrogation round. Skip subagent orchestration.
   - **Standard** (6–10 tickets, some unknowns): full flow.
   - **Heavy** (>10 tickets, greenfield, novel integrations): full flow +
     extra reviewers (see `references/subagent-prompts.md`).
3. **Re-classification:** If interrogation surfaces new scope, unknown
   integrations, or >3 Contested ledger items, escalate mid-session. Emit:
   `RECLASSIFY: <old> → <new>. Reason: <trigger>.` Reload the phase files for
   the new classification.
4. Already through adversarial interrogation this session? Yes → Phase 3.
5. Unresolved architectural decisions? Yes → stay in Phase 2 until resolved
   or explicitly deferred with stated cost.

---

## Fast Mode

_One prompt. No phases. The default: the interrogation reflex without the
planning apparatus._

Answer against the proposed change:

> How can we design this to **Fail Fast and Learn Faster**?
> 1. What is the **smallest end-to-end change** that accomplishes it?
> 2. What **complexity is being added only for the future** (and can be cut)?
> 3. How can it **fail in production**?
> 4. What **signal** will tell us whether to keep, rollback, or revise it?

**Output:** each sub-question ≤3 sentences; name any anti-pattern hit
(see `references/anti-patterns.md` for the full catalog) inline; end with
`→ spec`, `→ tdd`, or `→ escalate to Light` if planning is warranted. If any answer
triggers the Assumption Approval Gate, stop and surface the gate.

**Do not** produce a PRD, ticket DAG, or research artifact in Fast Mode.
If the four answers reveal unresolved architectural questions, escalate to
Light mode instead.

---

## Phases

| Phase | Purpose | Load |
|-------|---------|------|
| 0 — Constitution & Context | Principles + brownfield research | `references/phase-0-constitution.md` |
| 1 — Product Interrogation | What/who/why + testable ACs | `references/interrogation-protocol.md` |
| 2 — Architecture Interrogation | Justify every component | `references/interrogation-protocol.md` |
| Sign-off | User approves 5 (or 6) artifacts | `references/sign-off.md` |
| 3 — Convergence Synthesis | Build + challenge DAG | `references/convergence-engine.md`, `references/subagent-prompts.md` |
| 3.5 — Coverage Audit | Re-derive requirements from transcript, diff against PRD (Standard/Heavy only) | `references/coverage-auditor.md` |

**Progressive loading:** Load a phase's companion file(s) only when entering
that phase. Anti-patterns, persona rules, and assumption register are loaded
as needed across phases:
- `references/anti-patterns.md` — any phase, when a pattern is suspected (prose)
- `rubric.yaml` — machine-readable AP source of truth; passed to the
  Challenger subagent and to `validate.py --challenger-report`
- `references/persona-rules.md` — alignment/reasoning gating
- `~/dotfiles/skills/shared/ASSUMPTION_TIERS.md` — every assumption, every phase (see `#assumption-register-format`)
- `references/artifact-ingestion.md` — when user provides reference material
- `references/domain-model.md` — Phase 2, when domain terminology, the GLOSSARY.md glossary, or ADR decisions arise
- `references/coverage-auditor.md` — Phase 3.5, second-pass requirement-coverage check

---

## Artifact Ingestion

When the user provides reference material (git repos, screenshots, docs,
API specs, videos, existing codebases), nothing is adopted by default. The
agent treats every artifact as **evidence**, not spec.

1. Acknowledge. State that nothing is adopted until explicitly whitelisted.
2. Enumerate contents at the feature/component level.
3. For each item: "Do you want to adopt this specifically — the pattern, the
   implementation, the API shape, the UI layout — what exactly?"
4. Adopted items enter Phase 1–2 interrogation as if proposed fresh.
5. Non-adopted items are recorded as explicit non-goals in the Ledger.

Bulk adoption ("just do what that repo does") is AP-1 (Speculative
Architecture) unless every adopted item passes interrogation individually.

Full protocol: `references/artifact-ingestion.md`.

---

## Output Deliverables

Antiplan's output boundary:

1. **Interrogation transcript** — resolved decisions with justification
2. **Brownfield research artifact** (brownfield only) — reviewed by user
3. **PRD** — written to `.agent-local/plan/PRD.md`. §1 through §17 including §8b
   Implementation Topology and §8c Risk Surface. Template:
   `~/dotfiles/skills/shared/PRD_TEMPLATES.md`.
4. **Task sequence** — written to `.agent-local/plan/task-sequence.md`. Ordered graph +
   per-task placeholder (YAML frontmatter + 1-paragraph scope + 2–3 invariant
   ACs). Placeholders, not tickets — `spec` expands them into
   `.agent-local/tickets/NN-<slug>.md` per `shared/TICKET_CONTRACT.md`.
   To inspect pipeline progress, tell the user to run `/todo status`.
5. **Requirements Coverage Report** — feature/AC cross-check, non-goals leak
6. **Implementation Readiness Checklist** (PRD §17) — final gate before handoff

Fleshed ticket bodies (`shared/TICKET_CONTRACT.md`) are **downstream** — produced by `spec` consuming
the PRD + ticket-dag.

### Planning Failed Safely

"No tickets produced" is a valid terminal state. If requirements are too
ambiguous, output a structured failure deliverable:
- Unresolved questions that blocked Phase 3
- Blocked assumptions (Inferred items not accepted)
- Options requiring a business choice
- Recommendation: "No tickets generated — resolve [list] before re-running"

Better than a speculative DAG that causes a rebuild-discard loop.

---

## Handoff

After challenge completes:

### Pre-handoff check

Before declaring the cycle ready for spec, answer these.
A no on an implementation-relevant item is a blocker: fix the
artifact, then re-check.

- Can an implementer find every `Files:` path on disk, or is it marked CREATE?
- Does every ticket map to a demanded Phase 1 feature or AC, and does every demanded feature have a ticket?
- Did any user-cut non-goal leak back into the DAG or PRD?
- Did Challenger findings that still matter get accepted, rejected with a reason, or escalated — not dropped?
- For Standard/Heavy: would a second reader of the transcript find a demanded requirement missing from the PRD, or a cut re-introduced?

If any answer is a blocker, stay in challenge.

### Context Seed Loader

Once the check is clean, start a fresh conversation and load only the
three durable artifacts:

```
Please read:
- .agent-local/plan/brownfield-context.md   (or the GREENFIELD-CONTEXT block)
- .agent-local/plan/PRD.md
- .agent-local/plan/task-sequence.md

Use these as the complete basis for spec expansion.
```

These three files are the complete durable output of challenge. Everything else
is session context — recoverable via session ID if needed.

### Downstream

- `spec` expands each stub into a fleshed ticket per
  `shared/TICKET_CONTRACT.md`
- `ticket-review` is optional for a specialist design and risk pass
- Integration gate tickets use `tdd` for test-first implementation
- Gate tickets carry local inner-loop proof (see the contract's Integration gates section)
- `/todo` drives the graph; each ticket is a subagent

---

## Worked Example

See `references/example/worked-example.md` for reference scenarios including
brownfield scan correction and integration-gate failure recovery.

## Companion files

Read only when the situation matches:

- [references/anti-patterns.md](references/anti-patterns.md): Phase 3 challenger checks and when naming an AP-n
- [references/subagent-prompts.md](references/subagent-prompts.md): Phase 3 Planner and Challenger subagent prompts
