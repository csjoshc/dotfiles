---
name: todo
description: "Drive the planning-to-build pipeline. Default is to run it."
disable-model-invocation: true
---

# /todo

`/todo` is the single entry point for work that needs planning, tickets, and
implementation. Bare `/todo` drives. `/todo auto` is an alias.

- **Drive (default):** detect state, create missing artifacts from the request
   and the repo, then run each required stage. Pause only for load-bearing
   decisions in [references/auto-driver.md](references/auto-driver.md).
- **Manual:** do the orchestrator's bookkeeping, then emit the next stage's prompt instead of running it ([Manual](#manual)).

A drive lands every ticket as a commit on one feature branch, for one PR and
one merge at the end; a ticket that must ship on its own is its own plan.

**Drive mode** `ask` changes one part of the drive for one invocation, as in
`/todo ask <work>`: hold each increment until its open decisions are answered
and recorded. Read [references/ask-mode.md](references/ask-mode.md) only when
it is named.

**Endpoints** set where the run stops. Say one after the request, as in
`/todo <work> through PR`:

- **build (default):** build, then the delivery handoff.
- **`through PR`:** also run `pr-create` through its push and the PR.
- **`through merge-ready`:** also report CI and review state, stage the
  merge command, and stop.

Merge authorization stays with the user ([Forbidden](references/auto-driver.md#forbidden)).

`/todo status` prints state without driving. `/todo handoff` writes
`.agent-local/handoff/<slug>.md` via the handoff skill.

For a small, already-scoped change that fits one session, skip `/todo` and use
the relevant skill directly. For frontend UI work, that entry is `/ui`.

## Pipeline

```text
Full: challenge → spec → build
Lite: spec → build
Build: subagent per ticket; /tdd + /verify; Stage NEW → BUILD → COMPLETE
Land: each ticket's commit onto the one feature branch
Endpoint: build (default) → PR → merge-ready
```

The DAG and tickets on disk are the guardrails against drift.
`.agent-local/plan/` owns order; `.agent-local/tickets/` owns scope, ACs and Stage.
ticket-review is optional and never a build gate.
See [references/state-detection.md](references/state-detection.md).

## Bookkeeping

Start every drive with `python3 ~/dotfiles/skills/todo/scripts/todo.py status <dag>`.
The DAG lives in the primary checkout.
When resuming, read the handoff file for context if it exists.
`Stage` records the ticket's lifecycle stage, and `Dispatches` records its attempt number.
Use the helper's `Next:` commands for the selected tickets; a refusal is a boundary to resolve, not a reason to edit fields or repair Git by hand.
On another machine, restore the drive's files at their recorded paths or scope a new drive from the pushed branch and PR `Resume` line.
`dispatch` creates or resumes isolated workers and prints their briefs.
Claim only the tickets you can start now, and prefer a fresh worktree for a retry when the helper can recut the worker.
`record` saves returned results and verdicts, read with `--file` from the result file each brief names; `brief` generates review and gate prompts.
`land` prepares a scratch candidate, then validates the agent's external test log before advancing the feature branch.
The helper never runs agents, suites or waits; wave selection, evidence judgment and escalation stay with the orchestrator.
`status` retries failed bead updates, renews node-local leases, and checks finished plans for merged PRs.
`status --readonly` only reports the same state: it settles no beads, renews no leases and writes nothing, so inspection cannot disturb a drive in flight.
`link <dag> <pr>` updates the board after opening the PR or pushing a rebased head.
`append <dag> <ticket-file> --reason <text> [--after <id>]` adds a written ticket to the plan.
`cancel <dag> <id> --reason <text> [--with-dependents]` retires a ticket that will not be built.
`status` prints `Growth: original=<n> added=<n> cancelled=<n>`; `stats` reports the same counts per plan.
The [drive loop](references/auto-driver.md) owns the ordering and recovery rules.
`stats <dag>|<plan-dir>... [--json]` counts each plan's dispatches, retries, halts, landing failures, verdicts and times without Git.
Run it in `/retro` to judge a change to the pipeline by its retry, halt and landing-failure rates, not by anecdote.

Every ticket builds and commits on its own branch; there is no uncommitted build mode.

## Drive

Follow [references/auto-driver.md](references/auto-driver.md).

1. Detect planning artifacts, then run `todo.py status <dag>` for ticket state.
   Do not ingest every ticket body or maintain a second progress store.
2. If fresh and the user named work: write a thin DAG + compact tickets, or skip
   tickets for a small change. Proceed with authorized, evidence-supported assumptions.
3. Spawn one BUILD subagent per implementation ticket.
   Each ticket, parallel or solo, builds in its own worktree that
   `todo.py dispatch` prepares. After spec writes a ticket,
   only the orchestrator writes its bookkeeping fields, through the helper.
4. Check returned evidence against ACs
   (`../shared/EVIDENCE_REVIEWER.md`). Drift or missing evidence → halt.
5. Loop until complete or a load-bearing halt; on completion, run the
   delivery handoff.

Never commit `.agent-local/plan/` or `.agent-local/tickets/`. Push only the
endpoint's PR branch (auto-driver.md, Build waves). Require a
clean working tree before the first source change; if it is dirty, ask the
user to commit, stash, or choose a separate worktree.

## Manual

The session running `/todo manual` is the drive's orchestrator.
Each invocation starts from `todo.py status <dag>` and does one step.
Before the build it uses [references/prompt-templates.md](references/prompt-templates.md); during the build it emits the helper's generated brief unchanged.
With each prompt, it tells the user to run it and pass its last line to the next `/todo manual`.
In the build, each step is the orchestrator's part of the [drive loop](references/auto-driver.md#build-waves); step numbers are its Build waves steps:

- Before the first build: the baseline run (step 1), then the first dispatch.
- Ready tickets: pick the wave (steps 2 and 3), run `todo.py dispatch <dag> <id>...` and emit each brief.
- A returned `RESULT:` line: pass the message to `todo.py record <dag>`.
  For COMPLETE, emit `todo.py brief <dag> review <id>` for a fresh session; otherwise apply the drive loop's one-retry rule.
- A returned verdict: pass it to `todo.py record <dag>`.
  Once the wave is all VERIFIED, land each in DAG order: run `todo.py land <dag> <id>`, run the covering suites in its candidate worktree, then pass that log to `todo.py land <dag> <id> --log <log>`.
  For an ejected ticket, follow the drive loop's after-wave recovery, then emit the resume brief from `todo.py dispatch`.
  DRIFT-DETECTED or EVIDENCE-INSUFFICIENT is the drive loop's halt.
- Once the wave has landed or been ejected: step 7, before the next dispatch.
- A ready gate: emit `todo.py brief <dag> gate <id>`; pass its returned GATE line to `todo.py record <dag>`.
  A FAIL is the drive loop's halt.
- A ticket whose builder is in flight and has no passed line: report it as in flight and emit nothing new for it until the user passes its line or says the builder is gone; then the [resume rules](references/state-detection.md#stage-inference) apply.
- A ticket found missing: `todo.py append <dag> <ticket-file> --reason <text>` adds it.
- A ticket that will not be built: `todo.py cancel <dag> <id> --reason <text>` retires it.

A `through PR` or `through merge-ready` endpoint adds the [pr-create prompt](references/prompt-templates.md#pr-create) after the build stage.

## Escalation

Halt per the drive loop's halt conditions or a required sign-off not already granted.
Record load-bearing assumptions in the ticket's `## Notes`.
See `~/dotfiles/skills/shared/ASSUMPTION_TIERS.md`.

## Status output

For `/todo status`, list the detected state, present artifacts, ticket stages,
staleness warnings, and the recommended next skill. Do not execute that skill.
When a drive DAG exists, `todo.py status <dag>` gives ticket states and `Next:` commands.
Before a DAG exists, report the pre-drive inventory without creating or editing artifacts.

When tickets exist, show a Markdown table with `Stage` and `Tickets` columns,
counting implementation tickets by their current `Stage:` values.
Keep each source stage distinct, including FAILED, and flag missing or unknown stages.
Follow it with `N/M implementation tickets complete`, the in-flight ticket IDs,
blockers, and the next action.
Count only `Stage: COMPLETE` as complete.
Report integration gates separately; exclude them from the implementation total.

Read progress through the helper on each run; no progress files, history, percentages, bars or diagrams.

Driving: short status, then either the next halt question or the delivery handoff.

## Delivery handoff

Print this when the run reaches the requested endpoint, before continuing
past it or stopping:

```text
**Endpoint:** <build | PR | merge-ready>
**Done:** tickets complete, evidence reviewed, aggregate scope checked
Growth: original=<n> added=<n> cancelled=<n>
**Still local:** uncommitted, unpushed, unreviewed, open findings
**Cleanup for you:** <once per drive: gate cleanup no agent may do (remote branches to delete); omit when none>
**Next:** <exact command, or the halt question that comes first>
```

Name only what is true; check `git status`, `git log @{u}..`, and the PR state.
`pr-create` keeps its own gates: its Phase 0 review is the aggregate review.
It runs once, alongside the plan's last gate when there is one, and on a drive in the feature worktree.
`through merge-ready` reports CI, review state and open findings, then stages
the `gh pr merge` line in a side pane
(`~/dotfiles/skills/shared/scripts/side-pane.sh stage`) and stops.

On the default endpoint, add one line suggesting `/retro` on the run to turn any
review comment or rework into a check or standard so it is not repeated.
`/todo handoff` returns the file path plus 2-4 sentences; no paste block.

## Companion files

- [references/state-detection.md](references/state-detection.md): state map
- [references/prompt-templates.md](references/prompt-templates.md): challenge / spec start prompts
- [references/execution-templates.md](references/execution-templates.md): BUILD / resume / review / gate briefs; the spike brief lives in `spike-templates.md`
- [references/plan-changes.md](references/plan-changes.md): adding, cancelling or spiking a ticket mid-drive
- [references/auto-driver.md](references/auto-driver.md): drive loop
- [references/ask-mode.md](references/ask-mode.md): `ask` decision gate and record
- [../shared/EVIDENCE_REVIEWER.md](../shared/EVIDENCE_REVIEWER.md): BUILD evidence review
