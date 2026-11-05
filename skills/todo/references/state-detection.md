# State Detection

Artifact map, stage inference, and staleness warnings for `/todo`.

## Contents

- Artifact paths
- Pipeline modes
- Stage inference
- Staleness warnings

## Artifact paths

Scan the primary checkout's root for these paths:

| Path | Meaning |
| --- | --- |
| `.agent-local/plan/ledger.md` | challenge session started |
| `.agent-local/plan/PRD.md` | challenge draft PRD written |
| `.agent-local/plan/task-sequence.md`, or `.agent-local/plan/<plan>/task-sequence.md` when the user or a handoff names the plan | the drive's DAG: ticket ids, deps, one-line intent |
| `.agent-local/plan/coverage-audit.md` | challenge Coverage Auditor ran (plans over 10 tasks) |
| This drive's tickets under `.agent-local/tickets/` | spec has run |
| This drive's ticket with `Stage: BUILD` | a ticket build has started |
| This drive's ticket with `Stage: BUILD` and `Builder-Result: COMPLETE` | its builder finished; the ticket awaits review |
| This drive's ticket with `Stage: COMPLETE` | a ticket build has finished |
| `<Worktree>/.agent-local/tickets/tdd/toq-<ticket-id>.yaml` | /tdd Phase 0 has scoped this ticket |

For a named plan, read `ledger.md`, `PRD.md` and `coverage-audit.md` from its DAG's folder.
This drive's tickets are the ones its DAG lists, matched by the path the DAG gives, else by ticket id.
A ticket file outside the DAG belongs to another drive: never resume, build or count it.
`Worktree`, `Builder-Result` and the other ticket fields the orchestrator writes are defined in [TICKET_CONTRACT.md](../../shared/TICKET_CONTRACT.md#fields-the-orchestrator-writes).
Every dispatched ticket has a `Worktree`, the feature worktree when the user said not to commit, so its TOQ is always under that worktree, never the primary checkout's.
Use file-search and read tools for path discovery and the `Stage:`, `Worktree:` and `Builder-Result:` lines.
Do not read whole ticket bodies in the orchestrator.

## Pipeline modes

- **Full** - the drive's DAG exists.
- **Lite** - `.agent-local/tickets/*.md` exist but no DAG.
  Lite applies only when every ticket under `.agent-local/tickets/` is this drive's; otherwise write a DAG first.
  Skip challenge.
  Readiness uses `Depends-On` (or a `Dependencies:` line), else numeric filename order.

## Stage inference

Infer every stage below from this drive's tickets only.
When states overlap, handle this drive's BUILD tickets before starting another ticket.
`Builder-Result: COMPLETE` on a BUILD ticket means its builder finished and the ticket awaits review: never re-dispatch it.
A `Builder-Result` of `BUILD` or `FAILED` follows the drive loop's [one-retry rule](auto-driver.md#halt-conditions).
No `Builder-Result` means a builder is in flight: resume it, in its recorded `Worktree`, only after the harness reports that builder returned or gone, not on silence such as a quiet log or unchanged file times.
For a BUILD ticket without a TOQ, run Phase 0 before resuming.
Otherwise review a ready integration gate before starting the next implementation wave.
If the harness reports several in-flight builders returned or gone, report their tickets and resume one at a time, checking dependencies and file ownership.
If one of this drive's tickets has a missing or unknown stage, or `Stage: BUILD` with no `Worktree` line (it predates recorded worktrees), report it and stop driving until its state is resolved.

- **fresh** - none of the above. Size the work:
  - small, already-scoped frontend UI → `/ui`
  - small, already-scoped non-UI → skip tickets; implement (tdd if test-first)
  - defined feature → write Lite tickets and drive
  - risky, contested or large → challenge, then spec, then drive
- **planning** — `ledger.md`, no `PRD.md` → continue challenge
- **prd-done-no-dag** — `PRD.md`, no `task-sequence.md` → continue challenge (write the task stubs)
- **audit findings** — `coverage-audit.md` has GAP/INVERTED → fix or ask
- **dag-done** — DAG present, no tickets → spec
- **slice-gate-pending** — a NEW integration gate has its dependencies COMPLETE → gate review.
  Recognize `Type: integration-gate`, and retain support for existing `gate: true` or `0G/1G/2G/3G` tickets.
- **lite-ready / ready-for-build / partial-build** — implementation tickets with `Stage: NEW` remain → build waves.
- **mid-build-resume** - a BUILD ticket without `Builder-Result` whose builder the harness reports returned or gone → resume it in its recorded `Worktree`.
  A paused harness run is a hint, not state; the ticket's `Stage:` and `Builder-Result:` lines decide.
- **build-unscoped** - an in-flight BUILD ticket with no TOQ in its `Worktree` → on resume, tdd Phase 0 in that subagent first
- **all-complete** — every ticket COMPLETE → aggregate PR scope/size checkpoint
  in the drive loop, then the delivery handoff and the requested endpoint

ticket-review is optional. Missing critic output is not a stage.

## Staleness warnings (non-blocking)

- `PRD.md` newer than `task-sequence.md` → DAG may be stale
- `task-sequence.md` newer than any ticket it lists → tickets may be stale
- `PRD.md` or DAG newer than `coverage-audit.md` → Coverage may be stale
- An in-flight ticket newer than its TOQ → re-scope before the next RED cycle
- HEAD in an in-flight ticket's `Worktree` past its TOQ `diff_base` → re-scope
- `.agent-local/plan/ledger.md` has Open items → confirm they are answered or ticketed
