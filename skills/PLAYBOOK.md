# Skill Playbook

Which skill to reach for.
Skills also trigger from their `description:`; this is the human-readable map.
Skills marked *(typed)* are user-invoked: they fire only when you type their name, and no other skill can call them.
Each skill's SKILL.md is authoritative; this file only routes.
Before stating what a skill does or advising that a step be skipped, read that skill's SKILL.md; the notes here are for orientation only.

A capability an existing skill's trigger can honestly claim becomes a verb in that skill, not a new skill: add the verb to its SKILL.md, give it a companion when it needs one, and name the verb in the description and in its row above.
Add a row only when no existing trigger covers the request; a skill whose only job is routing to other skills is a row here.

| You're about to... | Use | Notes |
|---|---|---|
| Start a change, or decide where code belongs | `controls` | Plan mode cites the governing rule and measures the reader set before the first edit. |
| Make a small, scoped change | implement directly, `tdd` if you want test-first | No pipeline needed. |
| Fix a bug | `tdd` (Prove-It path) | Reproduce with a failing test first. |
| Build a defined feature (a few tickets) | `/todo` or `/todo <feature>` *(typed)* | Bare `/todo` drives spec then subagent builds. |
| Build something risky, contested or large | `/todo <feature>` *(typed)* | challenge runs Fast Mode first and escalates only if needed. |
| Be asked before each build decision | `/todo ask <feature>` *(typed)* | Drives like `/todo`, pauses before each increment on open decisions, and records each answer in the repo's decision record. |
| Explore a fuzzy idea | `challenge` | Quick check by default; ask for the full plan to get a PRD. |
| Resume or hand off mid-pipeline | `/todo`, `/todo handoff` *(typed)* | Reads state from `.agent-local/plan/` and `.agent-local/tickets/`. Bare `/todo` drives. |
| Move work to a new harness, directory or colleague | `handoff` | Writes `.agent-local/handoff/<slug>.md`; replies with the path. |
| Claim "done" | `verify` | Inside a red-green loop the failing test is the evidence; use it at the end. |
| Open a PR | `pr-create` | |
| Self-check your branch | one substantive reviewer: built-in review or `pr-review --local`, not both | `pr-create` Phase 0 owns the choice; that phase stays read-only and reuses `verify` evidence. |
| Review someone else's PR | `pr-review` | Read-only by default; posts only when asked to post. |
| Address review comments | `pr-fix` | One comment at a time. |
| Audit a repo, package or directory | `cleanup` | Use `cleanup coherence` for cognitive load and intellectual debt. Branch diffs go to code review. |
| Explain why code or a decision is shaped a certain way | `docs` (`why`) | Reads commits, PR discussion and `docs/decisions/`; cites authors and marks inference. |
| Strip unused template packages | `prune` | Run before `cleanup`. |
| Document a fork | `/fork-audit` *(typed)* | |
| Sync skills or MCP servers across tools | `/sync` *(typed)* | |
| Look back after a pass, a session that went sideways, or a mistake that keeps recurring | `/retro` *(typed)* | Turns repeated mistakes into architecture, hooks, lint, tests or standards. Run it before clearing. |

## Phase boundaries

### Authoring and review workflow map

The [shared change-quality contract](shared/CHANGE_QUALITY_PASS.md) owns the rubric.
The phase map in [WORKFLOW_GATES](onboard/WORKFLOW_GATES.md#phase-map) owns navigation from establish through review; skills own execution and evals check behavior.
Carry the same claims forward in the existing ticket, chat brief, or PR body, not a new document per stage.

Read a cross-skill policy change in this order: shared contract, corrected contradictions, caller wiring, then evals.
Change obligations in the contract; change when/how they apply in the owning skill.

### Session transitions

A phase is a chunk of work inside a session (grilling, implementing, QA).
Decide at the boundary between phases; mid-phase, continue or split the rest into subagents.
Ask in order; the first yes wins:

1. **Continue**: the next phase needs this one as a primary source, or there is room left in the window. Free and lossless.
2. **`/clear`**: nothing here matters to what comes next. Clearing relevant context loses the why for good.
3. **`handoff`**: the work is moving to a new harness, a new directory, a colleague, or a side task forked mid-phase.
4. **Subagent**: the task is scoped tightly enough to run unattended (review, research) and report back.
5. **`/compact`**: the default when nothing above fits. Pass an instruction so the summary keeps what the next phase needs.

Adapted from Matt Pocock's `ask-matt` phase boundaries (MIT).

## Hooks

`hooks/merge-gate.py` owns gate policy; harness adapters in `hooks/adapters/` translate input and verdicts.
The merge gate accepts no marker-file bypass.
Read `shared/HOOK_PRINCIPLES.md` before adding a hook.

## Use skills sparingly

- Invoke a skill when its trigger actually fits; a precise trigger keeps people trusting them.
- Run one substantive review per self-check (built-in or `pr-review --local`), reusing applicable evidence; `pr-create` Phase 0 owns that choice.
- Run `tdd/MUTATION.md` at the end of a cycle.
