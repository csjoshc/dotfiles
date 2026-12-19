---
name: challenge
description: "Plans a contested or risky change in one session: interrogates requirements, runs a panel of lens subagents (minimal, boundaries, failure, seams) against the draft, then writes .agent-local/plan/PRD.md and task-sequence.md and hands off to spec. Quick check by default. Use when stakes are high, requirements are contested, or plans keep getting rebuilt."
---

# challenge

Goal: one planning session that ends with a plan a fresh implementer can build without asking questions.
You interrogate and you also suggest; state every assumption you make.

**Invariant:** nothing enters the plan until the user has demanded it, justified it and made it testable at a named seam.
Everything the repo or the provided artifacts can answer, read instead of asking.

## Quick check (default)

Answer against the proposed change, each in at most 3 sentences:

1. What is the **smallest end-to-end change** that accomplishes it?
2. What **complexity is added only for the future** and can be cut?
3. How can it **fail in production**?
4. What **signal** says keep, roll back or revise?
5. What must **keep working**, and what proves it?

Name a hit anti-pattern inline ([shared catalog](../shared/ANTI_PATTERNS.md)).
End with `→ spec`, `→ tdd` or `→ plan`.
No PRD, no ticket list.

Go to **Plan** when the user asks for a PRD or the full flow, the work is clearly over 5 tickets, it is greenfield or has novel integrations, or the quick check leaves architectural questions open.
Say which mode you chose and why in one line; the user can switch at any time.

## Plan

One continuous flow.
No phase announcements, no per-response checklists.

### 1. Intake (silent)

- Scan the repo once for conventions, test runner, existing seams and the behavior the change touches. Skip if greenfield.
- Treat provided material (repos, docs, screenshots, APIs) as **evidence, not spec**: list its parts and ask what exactly to adopt; the rest become non-goals. See `references/artifact-ingestion.md`.
- Start `.agent-local/plan/ledger.md` (below). Do not print it each turn; show it when the user asks or at the checkpoint.

### 2. Interrogate

Ask in rounds per `../shared/GRILLING.md`: the current frontier of the decision graph, through the harness question tool, with your recommended option first.
There is no fixed question count; later questions appear only once earlier answers settle their prerequisites.
Cover the problem, the 1-3 real users, the one flow that must work end to end (the minimum testable product), then the design.
Requirements come before components, but do not stall design talk the user opens early; record it and keep going.

- Reject vagueness ("flexible", "might need"): make them decide, or defer with the cost named.
- A requirement is real only as Given/When/Then at a named seam. No seam, no requirement.
- For every new component, abstraction or protocol: why not a function in the existing module, or something already available?
- Brownfield: name behavior that must not break and the evidence needed to preserve it.
- Assess consequential assumptions using `../shared/ASSUMPTION_TIERS.md`; reuse prior decisions and ask only when a load-bearing choice remains unresolved.
- Name each slice's blast radius: which existing callers, layers or stored state can it break, and does it reach production through one seam (`../standards/MODULARITY.md`)? A slice that cannot land as a leaf says what makes that unavoidable.
- Name an anti-pattern from the [shared catalog](../shared/ANTI_PATTERNS.md) only when you hit one.
- Be relentless, not hostile. Fatigue is not a reason to ship speculative architecture.
  If the user wants to stop with items open, push back once with the list and the risk, then comply: record each as `Deferred (user override)` with a named validation task.

### 3. Draft

When the open list is empty or deferred, write the drafts straight to disk:

- `.agent-local/plan/PRD.md` using the concise template in `../shared/PRD_TEMPLATES.md#prd-template-concise`. Drop sections that have nothing to say.
- `.agent-local/plan/task-sequence.md`: ordered stubs with scope, dependencies, and the criteria each slice needs.
  For parallel slices, try a change to the shared rule and one to a single consumer.
  Land a changing interface or hub shape before consumers that need it.
  Keep readers of a stable interface independent.
  `spec` expands them into tickets; do not write ticket bodies.
  Add an integration gate when separate evidence is needed; follow `../shared/TICKET_CONTRACT.md`.

### 4. Panel

Run the lens panel in `references/lenses.md` against the drafts: parallel read-only subagents, one round.
Skip launching it for 3 tasks or fewer in a known brownfield area.
When the panel already ran, read the synthesis rules in `references/lenses.md` before you record an outcome.
Apply what the lenses agree on, drop preferences, and bring only real trade-offs to the user as forced-choice questions.
Record each finding as accepted, rejected with a reason, or escalated.
A finding that leaves a known failure mode open is escalated with the risk named, never rejected or filed as Deferred by you.
The user's answer goes under Decided before the plan is approved, so the build does not reopen it.
Then run the comprehension pass in `references/lenses.md`: one subagent that reads only the two drafts and restates each slice.
A guess that would change what an implementer builds means the draft is under-written; fix its text, and scope stays what the user demanded.

### 5. Checkpoint and handoff

Before showing the user, answer these. A "no" is a blocker: fix the artifacts first.

- Does every task map to a demanded requirement, and every demanded requirement to a task?
- Did a user-cut non-goal leak back in?
- Does every `Files:` path exist or say CREATE?
- Can a fresh reader restate each slice's intent, seam and evidence from the two drafts alone, with no guess that changes the build?
- Was every panel finding accepted, rejected with a reason, or escalated and answered by the user?
- For over 10 tasks: run `references/coverage-auditor.md` once against the transcript.

An escalated finding the user has not answered stays open.
Ask that question, with the risk named, and do not ask them to approve or hand off the plan in the same turn.
When every finding is settled, ask one question: approve the plan, and hand off how?

1. **Subagent (recommended):** launch `spec` in a subagent with a clean context, given the two plan files and the ledger path.
2. **Fresh session:** print the file list to load.
3. **Keep refining.**

After handoff, `/todo` drives the tickets, one subagent each, using `tdd` in a worktree.
`/todo status` shows progress.

## Ledger

`.agent-local/plan/ledger.md`, a working file, one line per item:

- **Decided:** decision, why. Only the user decides these; record their answer, and do not overturn one.
- **Open:** question, what closes it.
- **Deferred:** item, risk, validation task. A user override only, not a panel outcome.
- **Non-goals:** item.
- **Assumptions:** text, tier.
- **Panel:** lens, finding, outcome.

A plan may not be written while any Open item remains that blocks a requirement.

## Planning failed safely

"No plan" is a valid end.
If requirements are too ambiguous, write down the blocking questions, the unaccepted assumptions and the business choices needed, and recommend resolving them before re-running.
That beats a speculative plan that gets rebuilt.

## Files

- `references/lenses.md`: panel lenses, prompt, synthesis rules, comprehension pass.
- `../shared/ANTI_PATTERNS.md`: shared planning and ticket-review risks.
- `references/artifact-ingestion.md`, `references/domain-model.md`: load when material is provided or domain terms and ADRs come up.
- `references/coverage-auditor.md`: large plans only.
