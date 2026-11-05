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
| `<Worktree>/.agent-local/tickets/tdd/toq-<ticket-id>.yaml` | /tdd Phase 0 has scoped this ticket |

For a named plan, read `ledger.md`, `PRD.md` and `coverage-audit.md` from its DAG's folder.
This drive's tickets are the ones its DAG lists, matched by the path the DAG gives, else by ticket id.
A ticket file outside the DAG belongs to another drive: never resume, build or count it.
`Worktree`, `Builder-Result` and the other ticket fields the orchestrator writes are defined in [TICKET_CONTRACT.md](../../shared/TICKET_CONTRACT.md#fields-the-orchestrator-writes).
Every dispatched ticket has a `Worktree`, the feature worktree when the user said not to commit, so its TOQ is always under that worktree, never the primary checkout's.
Run `python3 ~/dotfiles/skills/todo/scripts/todo.py status <dag>` for this drive's ticket fields and derived states.
Give the primary checkout's DAG path; the helper resolves its repository from that path, regardless of the caller's worktree.
It reads only the DAG's ticket set, prints the feature identity checks, and changes nothing.
Its `Next:` output gives the command or halt reason; follow the drive loop rather than reconstructing ticket state by hand.
Do not read whole ticket bodies in the orchestrator.

### Drive header

Before using the helper, add these plain lines to the DAG:

```text
Feature-Worktree: <absolute path to the linked feature worktree>
Feature-Branch: <branch checked out there>
Baseline-Log: <absolute path to the feature tip's covering-suite log>
```

Update `Baseline-Log` after a rebase and its covering-suite run.
Missing or duplicate header fields refuse with an actionable error, not inferred defaults.
List tickets in one Markdown table whose first column is `Ticket` or `ID`.
Use an optional `Path` column with a primary-relative or absolute ticket path, or link the id to its path.
Without a path, the id must match exactly one ticket under the primary's `.agent-local/tickets/`.
Paths must remain inside that directory; dependencies must name tickets in the same DAG.
The helper accepts scalar frontmatter, inline dependency lists and indented lists including `Files` mappings; unsupported YAML forms refuse rather than being guessed.

## Pipeline modes

- **Full** - the drive's DAG exists.
- **Lite** - `.agent-local/tickets/*.md` exist but no DAG.
  Lite applies only when every ticket under `.agent-local/tickets/` is this drive's; otherwise write a DAG first.
  Skip challenge.
  Before driving, write a thin DAG with the header and explicit dependencies so the same helper handles the build.
  A status-only invocation reports the pre-drive inventory without writing a DAG.

## Stage inference

For commit-mode ticket state, run `todo.py status <dag>` and use the [State to action table](auto-driver.md#state--action).
Handle in-flight work, pending landing and ready gates before selecting another implementation wave.
An in-flight ticket may resume only after the harness reports its builder returned or gone, not because a log is quiet.
A session that did not dispatch that builder asks whether the earlier session is still running before using `dispatch --gone`.
A resume brief handles missing or stale TOQs; the orchestrator does not infer their state from file times.
Unknown stages, missing identity or required evidence halt with the helper's diagnosis.
The no-commit exception retains the contract's single-worker snapshot workflow and manual fields, not a second commit-mode fallback.

Before the build, the artifact map selects the planning stage:

- **fresh** - none of the above. Size the work:
  - small, already-scoped frontend UI → `/ui`
  - small, already-scoped non-UI → skip tickets; implement (tdd if test-first)
  - defined feature → write Lite tickets and drive
  - risky, contested or large → challenge, then spec, then drive
- **planning** — `ledger.md`, no `PRD.md` → continue challenge
- **prd-done-no-dag** — `PRD.md`, no `task-sequence.md` → continue challenge (write the task stubs)
- **audit findings** — `coverage-audit.md` has GAP/INVERTED → fix or ask
- **dag-done** — DAG present, no tickets → spec

When `status` reports every implementation and gate complete, apply the drive loop's aggregate scope checkpoint, then deliver the requested endpoint.

ticket-review is optional. Missing critic output is not a stage.

## Staleness warnings (non-blocking)

- `PRD.md` newer than `task-sequence.md` → DAG may be stale
- `task-sequence.md` newer than any ticket it lists → tickets may be stale
- `PRD.md` or DAG newer than `coverage-audit.md` → Coverage may be stale
- An in-flight ticket whose Scope or ACs changed after its TOQ was written → re-scope before the next RED cycle; the orchestrator's field writes are not a change
- An in-flight ticket whose TOQ `diff_base` is not its `Base` → re-scope
- `.agent-local/plan/ledger.md` has Open items → confirm they are answered or ticketed
