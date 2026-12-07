# Ask mode

`/todo ask` drives the pipeline and holds each increment until the decisions it
would settle are answered and recorded.
The output is a decision trail a stranger can read later; comprehension is
evidenced by the increment's tests and review, never by a quiz.

## The gate

An increment is one build wave, or one ticket in Lite mode.
Before it starts, list the decisions it settles that cross the
[decision boundary](../../shared/CHANGE_QUALITY_PASS.md): a new
dependency, persistence mechanism, shared mutable state, public contract, or
responsibility transfer.

| Gate result | Action |
| --- | --- |
| Nothing crosses the boundary | Start the increment |
| One or more decisions open | Ask the round, then start on the answers |
| A decision already settled by `challenge`, a ticket, or project rules | Reuse it without asking |

Ask before the work, never after it.
Approval of one increment does not approve the decisions in the next.

## Rounds

Follow [grilling](../../shared/GRILLING.md): the open frontier only, no fixed count,
highest impact first, asked through the harness question tool with the
recommended option first.
Look facts up in the repo, code, or docs rather than asking for them.
Wait for the answers before the increment starts: an unanswered gate is a
`needs-input` halt, never a guess.
When the user declines to choose, continue on the recommended answers and
record that they were assumed.

## Decision record

Each answered decision goes into the record the repo already keeps, in this
order of preference:

| Repo state | Where the answer goes |
| --- | --- |
| An ADR directory (`docs/adr/`, or the path `AGENTS.md` names) | One new numbered file, one paragraph, `Status: accepted` |
| A single-file decision record (`docs/decisions.md`, `ADR.md`) | One numbered `DRY-NNN` entry (or the repo's chosen numbering), prefixed by date |
| No record | Create `DECISIONS.md` with one `## <decision> (<date>)` section per decision |

Use a table row only where the file already tables its decisions:

| Decision | Chosen design | Alternative considered | Reason |
| --- | --- | --- | --- |

Name the file for what it holds. `ADR.md` reads as a numbered ADR directory, and
a `DESIGN.md` containing only decisions misnames the design document a later run
will want. Write the entry before implementation; the orchestrator commits it
on the feature branch before the wave's dispatch, so every worktree of the
wave starts from it and the reason outlives the run. `.agent-local/` stays gitignored
planning state; the record belongs in the repo.

### Keeping the record current

The record states what governs the code now; git holds the history.

- **One entry per decision.** A revision edits that entry in place, updates its
date, and lands in the same commit as the change. A second entry for the same
decision is a log starting.
- **One sentence per cell.** A reason that needs a paragraph is two decisions.
- **An entry names what it constrains.** When the code, file, or boundary it
governs is removed, the same commit removes or rewrites the entry.
- **A trigger, not a hope.** Adding an entry to a record already past 20 entries
means retiring first: delete the entries that no longer constrain anything.
If none can be retired, the gate is recording non-decisions, so narrow what it
asks rather than growing the file.
- **An ADR directory is history by design.** Supersede by setting the old file's
`Status: superseded by NNNN` and writing one new file; never rewrite an accepted
ADR's decision text.

## Pause output

Show the increment, then each question in the drive loop's [decision shape](auto-driver.md#halt-output) and nothing else: a `Decide:` line of 10 to 20 words, the problem in 2 to 3 sentences, a `Seen today:` line (the evidence found, or that the case is hypothetical), then short plain options with one marked (recommended).

```text
**Increment:** 003-chart-drilldown
Q1
<the question, in the decision shape>
Waiting on Q1. Starting on the recommendation if you agree.
```

## Boundaries

- **Unit is the increment.** Files and commits stay inside it; approval is never
  sought per file.
- **Evidence over quizzes.** Tests, review, and the recorded reason carry the
  claim; a quiz on the agent's own account adds nothing.
- **Per invocation.** Naming the mode selects it, and the next `/todo` is a
  normal drive, so no stale flag changes behaviour later.
- **Settled stays settled.** A decision recorded in the run or the repo is not
  asked again.
- **The record is the deliverable.** A gate that asks and then implements
  without recording the answer has not run.
