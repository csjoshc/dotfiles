---
name: todo
description: "Drive the planning-to-build pipeline. Default is to run it."
disable-model-invocation: true
---

# /todo

`/todo` is the single entry point for work that needs planning, tickets, and
implementation. Bare `/todo` drives. `/todo auto` is an alias.
`/todo manual` runs no stage itself: it does the orchestrator's bookkeeping and emits the next stage's prompt.

- **Drive (default):** detect state, create missing artifacts from the request
   and the repo, then run each required stage. Pause only for load-bearing
   decisions in [references/auto-driver.md](references/auto-driver.md).
- **Manual:** do the orchestrator's bookkeeping, then emit the next stage's prompt instead of running it ([Manual](#manual)).
   The user runs that prompt and passes its last line (the builder's `RESULT:` line, the reviewer's verdict line, or the gate review's `GATE` line) to the next `/todo manual`.

**Drive modes** each change one part of the drive for one invocation, and they
combine, as in `/todo ask big <work>`. Read a mode's file only when it is named:

- **`ask`:** hold each increment until its open decisions are answered and
  recorded. See [references/ask-mode.md](references/ask-mode.md).
- **`big`:** land every ticket as a commit on one branch, for one PR and one
  merge at the end. See [references/big-mode.md](references/big-mode.md).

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

## Bookkeeping

For a commit-mode drive, start with `python3 ~/dotfiles/skills/todo/scripts/todo.py status <dag>`.
The DAG lives in the primary checkout and names the feature worktree, branch and baseline log.
Use the helper's `Next:` commands for the selected tickets; a refusal is a boundary to resolve, not a reason to edit fields or repair Git by hand.
`dispatch` creates or resumes isolated workers and prints their briefs.
`record` saves returned results and verdicts; `brief` generates review and gate prompts.
`land` prepares a scratch candidate, then validates the agent's external test log before advancing the feature branch.
The helper never runs agents, suites or waits; wave selection, evidence judgment and escalation stay with the orchestrator.
The [drive loop](references/auto-driver.md) owns the ordering and recovery rules.

The no-commit exception keeps its existing single-worker, snapshot-based prose path.
Its removal or migration is the local follow-up `No-commit helper coverage or retirement`, named in the delivery PR body.
The helper does not automate the `Lands: alone` standalone-PR step either.

## Drive

Follow [references/auto-driver.md](references/auto-driver.md).

1. Detect planning artifacts, then run `todo.py status <dag>` for ticket state.
   Do not ingest every ticket body or maintain a second progress store.
2. If fresh and the user named work: write a thin DAG + compact tickets, or skip
   tickets for a small change. Proceed with authorized, evidence-supported assumptions.
3. Spawn one BUILD subagent per implementation ticket. Parallel only when
   `Depends-On` is satisfied, `Files:` are disjoint, and risk is low.
   Serialize overlapping files, mutation hubs, integration gates, and
   medium-or-higher risk. When the harness has a phased subagent runner,
   the wave runs as one throwaway script; tickets stay the only state.
   Each ticket, parallel or solo, builds in its own worktree that
   `todo.py dispatch` prepares; when the user says not to commit, tickets build one
   at a time in the feature worktree instead. After spec writes a ticket,
   only the orchestrator writes its bookkeeping fields, through the helper
   in commit mode.
4. Check returned evidence against ACs
   (`../shared/EVIDENCE_REVIEWER.md`). Drift or missing evidence → halt.
5. Loop until complete or a load-bearing halt; on completion, run the
   delivery handoff.

For a ticket whose scope changes frontend UI, the BUILD subagent calls the
Skill tool with `ui` while preserving ticket ACs, `/tdd`, and `/verify`.

Never commit `.agent-local/plan/` or `.agent-local/tickets/`. Push only as the
drive-start answer allows (auto-driver.md, Build waves). Require a
clean working tree before the first source change; if it is dirty, ask the
user to commit, stash, or choose a separate worktree.

## Manual

The session running `/todo manual` is the drive's orchestrator and, once spec has written them, the only writer of its tickets.
It detects state with `todo.py status <dag>`, does one step per invocation, and emits the next stage's prompt.
Before the build it uses [references/prompt-templates.md](references/prompt-templates.md); during a commit-mode build it emits the helper's generated brief unchanged.
With each prompt, it tells the user to run it and pass its last line to the next `/todo manual`.
In the build, each step is the orchestrator's part of the [drive loop](references/auto-driver.md#build-waves); step numbers are its Build waves steps:

- Before the first build: the baseline run (step 1).
- A ready ticket: run `todo.py dispatch <dag> <id>` and emit its brief.
- A returned `RESULT:` line: pass the message to `todo.py record <dag>`.
  For COMPLETE, emit `todo.py brief <dag> review <id>`; otherwise apply the drive loop's one-retry rule.
- A returned verdict: pass it to `todo.py record <dag>`.
  For VERIFIED, run `todo.py land <dag> <id>`, run the covering suites in its candidate worktree, then pass that log to `todo.py land <dag> <id> --log <log>`.
  For a `Lands: alone` ticket, emit the `pr-create` prompt for its own branch instead of opening the PR.
  For an ejected ticket, follow the drive loop's after-wave recovery, then emit the resume brief from `todo.py dispatch`.
  DRIFT-DETECTED or EVIDENCE-INSUFFICIENT is the drive loop's halt.
- A ready gate: emit `todo.py brief <dag> gate <id>`; pass its returned GATE line to `todo.py record <dag>`.
  A FAIL is the drive loop's halt.
- A ticket whose builder is in flight and has no passed line: report it as in flight and emit nothing new for it until the user passes its line or says the builder is gone; then the [resume rules](references/state-detection.md#stage-inference) apply.

For the no-commit exception, retain the drive loop's manual fields and snapshot briefs instead of helper write commands.
A `through PR` or `through merge-ready` endpoint adds the `pr-create` prompt after the build stage.

## Escalation

Halt for an unresolved consequential decision, conflicting tickets, undefined
success, a failed evidence review, or a required sign-off not already granted.
Record load-bearing assumptions on the ticket.
See `~/dotfiles/skills/shared/ASSUMPTION_TIERS.md`.

## Status output

For `/todo status`, list the detected state, present artifacts, ticket stages,
staleness warnings, and the recommended next skill. Do not execute that skill.
When a drive DAG exists, use `todo.py status <dag>` as the source for ticket states and `Next:` commands.
Before a DAG exists, report the pre-drive inventory without creating or editing artifacts.

When tickets exist, show a Markdown table with `Stage` and `Tickets` columns,
counting implementation tickets by their current `Stage:` values.
Keep each source stage distinct, including FAILED, and flag missing or unknown stages.
Follow it with `N/M implementation tickets complete`, the in-flight ticket IDs,
blockers, and the next action.
Count only `Stage: COMPLETE` as complete.
Report integration gates separately; exclude them from the implementation total.

Read current progress through the helper on each run, not from a previous response.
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
- [references/execution-templates.md](references/execution-templates.md): BUILD / resume / review / gate briefs
- [references/auto-driver.md](references/auto-driver.md): drive loop
- [references/ask-mode.md](references/ask-mode.md): `ask` decision gate and record
- [references/big-mode.md](references/big-mode.md): `big` one-branch landing
- [../shared/EVIDENCE_REVIEWER.md](../shared/EVIDENCE_REVIEWER.md): BUILD evidence review
