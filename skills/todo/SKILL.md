---
name: todo
description: "Drive the planning-to-build pipeline. Default is to run it."
disable-model-invocation: true
---

# /todo`/todo` is the single entry point for work that needs planning, tickets, and
implementation. Bare `/todo` drives. `/todo auto` is an alias. `/todo manual`
emits the next-stage prompt without driving. `/todo ask` drives and holds each
increment on its open decisions.

- **Drive (default):** detect state, create missing artifacts from the request
   and the repo, then run each required stage. Pause only for load-bearing
   decisions in [references/auto-driver.md](references/auto-driver.md).
- **Ask (`/todo ask <work>`):** drive as above, with a gate in front of every
   increment. See [Ask mode](#ask-mode).
- **Manual:** report the next skill and emit its prompt. The user runs that
   stage, then invokes `/todo manual` again.

**Endpoints** set where the run stops. Say one after the request, as in
`/todo <work> through PR`:

- **build (default):** build, then the delivery handoff.
- **`through PR`:** also run `pr-create` up to its push gate, then push if you
  allowed it when the drive started; otherwise stop and ask.
- **`through merge-ready`:** also report CI and review state, stage the
  merge command, and stop.

Each phase stays owned by the skill that documents it. Push and merge
authorization stay with the user
([Forbidden](references/auto-driver.md#forbidden)).

`/todo status` prints state without driving. `/todo handoff` writes
`.agent-local/handoff/<slug>.md` via the handoff skill and replies with its path plus a
few sentences.

For a small, already-scoped change that fits one session, skip `/todo` and use
the relevant skill directly. For frontend UI work, that entry is `/ui`.

## Pipeline

```text
Full: challenge → spec → build
Lite: spec → build
Build: subagent per ticket; /tdd + /verify; Stage NEW → BUILD → COMPLETE
Endpoint: build (default) → PR → merge-ready
```

The DAG and tickets on disk are the guardrails against drift.
`.agent-local/plan/` owns order; `.agent-local/tickets/` owns scope, ACs and Stage.
ticket-review is optional and never a build gate.
See [references/state-detection.md](references/state-detection.md).

## Drive

Follow [references/auto-driver.md](references/auto-driver.md).

1. Detect state from paths and ticket frontmatter. Do not ingest every ticket body.
2. If fresh and the user named work: write a thin DAG + compact tickets, or skip
   tickets for a small change. Proceed with authorized, evidence-supported assumptions.
3. In ask mode, hold the first wave until its gate questions are answered and
   recorded. An unanswered gate is a `needs-input` halt, never a guess.
4. Spawn one BUILD subagent per implementation ticket. Parallel only when
   `Depends-On` is satisfied, `Files:` are disjoint, and risk is low.
   Serialize overlapping files, mutation hubs, integration gates, and
   medium-or-higher risk. When the harness has a phased subagent runner,
   the wave runs as one throwaway script; tickets stay the only state.
5. Check returned evidence against ACs
   (`../shared/EVIDENCE_REVIEWER.md`). Drift or missing evidence → halt.
6. Loop until complete or a load-bearing halt; on completion, run the
   delivery handoff.

For a ticket whose scope changes frontend UI, the BUILD subagent calls the
Skill tool with `ui` while preserving ticket ACs, `/tdd`, and `/verify`.

Never commit `.agent-local/plan/` or `.agent-local/tickets/`. Push only as the
drive-start answer allows (auto-driver.md, Build waves). Require a
clean working tree before the first source change; if it is dirty, ask the
user to commit, stash, or choose a separate worktree.

## Ask mode

`/todo ask <work>` drives like `/todo` and stops before each increment on the
open decisions that increment would settle.
The gate applies the [change-quality decision
boundary](../shared/QUALITY_RUBRIC.md#change-quality-pass): a new dependency,
persistence mechanism, shared mutable state, public contract, or responsibility
transfer. Anything below that boundary proceeds without asking.

Ask in [grilling](../shared/GRILLING.md) rounds before the increment starts: up
to five numbered questions, highest impact first, each with a recommended answer
so a plain "yes" accepts it.
Record each answer in the repo's decision record (`DECISIONS.md` when it keeps
none) and commit it with the increment that it governs.

Ask mode selects for one invocation, so the next `/todo` is a normal drive.
Gate rules, record format and pause output: [ask-mode.md](references/ask-mode.md).

## Manual

Read paths, ticket frontmatter, and artifact mtimes. Emit the matching template
from [references/prompt-templates.md](references/prompt-templates.md) or
[references/execution-templates.md](references/execution-templates.md).
A `through PR` or `through merge-ready` endpoint adds the `pr-create` prompt after the build stage.

## Escalation

Halt for an unresolved consequential decision, conflicting tickets, undefined
success, a failed evidence review, or a required sign-off not already granted.
Record load-bearing assumptions on the ticket.
See `~/dotfiles/skills/shared/ASSUMPTION_TIERS.md`.

## Status output

For `/todo status`, list the detected state, present artifacts, ticket stages,
staleness warnings, and the recommended next skill. Do not execute that skill.

When tickets exist, show a Markdown table with `Stage` and `Tickets` columns,
counting implementation tickets by their current `Stage:` values.
Keep each source stage distinct, including FAILED, and flag missing or unknown stages.
Follow it with `N/M implementation tickets complete`, the in-flight ticket IDs,
blockers, and the next action.
Count only `Stage: COMPLETE` as complete.
Report integration gates separately; exclude them from the implementation total.

Derive progress from `.agent-local/tickets/` and `.agent-local/plan/` on each run.
No progress files, history, percentages, graphical bars, or generated diagrams.

Driving: short status, then either the next halt question or the delivery handoff.

## Delivery handoff

Print this when the run reaches the requested endpoint, before continuing
past it or stopping:

```text
**Endpoint:** <build | PR | merge-ready>
**Done:** tickets complete, evidence reviewed, aggregate scope checked
**Still local:** uncommitted, unpushed, unreviewed, open findings
**Next:** <exact command, or the halt question that comes first>
```

Name only what is true; check `git status`, `git log @{u}..`, and the PR state.
`pr-create` keeps its own gates: its Phase 0 review is the aggregate review,
so per-ticket build reviews do not replace it. It runs once, alongside the
plan's last gate when there is one.
`through merge-ready` reports CI, review state and open findings, then stages
the `gh pr merge` line in a side pane
(`~/dotfiles/skills/shared/scripts/side-pane.sh stage`) and stops.

On the default endpoint, add one line suggesting `/retro` on the run to turn any
review comment or rework into a check or standard so it is not repeated.
`/todo handoff` returns the file path plus 2-4 sentences; no paste block.

## Companion files

- [references/state-detection.md](references/state-detection.md): state map
- [references/prompt-templates.md](references/prompt-templates.md): challenge / spec start prompts
- [references/execution-templates.md](references/execution-templates.md): BUILD / resume / gate briefs
- [references/auto-driver.md](references/auto-driver.md): drive loop
- [../shared/EVIDENCE_REVIEWER.md](../shared/EVIDENCE_REVIEWER.md): BUILD evidence review
