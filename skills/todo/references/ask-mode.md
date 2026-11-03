# Ask mode

`/todo ask` drives the pipeline and holds each increment until the decisions it
would settle are answered and recorded.
The output is a decision trail a stranger can read later; comprehension is
evidenced by the increment's tests and review, never by a quiz.

## The gate

An increment is one build wave, or one ticket in Lite mode.
Before it starts, list the decisions it settles that cross the
[decision boundary](../../shared/QUALITY_RUBRIC.md#change-quality-pass): a new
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

Follow [grilling](../../shared/GRILLING.md): up to five numbered questions,
highest impact first, each carrying a recommended answer so a plain "yes"
accepts it.
Look facts up in the repo, code, or docs rather than asking for them.
Wait for the answers before the increment starts; when the user declines to
choose, continue on the recommended answers and record that they were assumed.

## Decision record

Each answered decision becomes one row in the repo's architecture record.

| Decision | Chosen design | Alternative considered | Reason |
| --- | --- | --- | --- |

- Path: `DESIGN.md` at the repo root, or the record the project's `AGENTS.md`
  names, or an existing ADR directory.
- No record yet: create `DESIGN.md` with a `## Decision record` heading and the
  table above.
- Write the row before implementation and commit it with the increment it
  governs, so the reason outlives the run.
- `.agent-local/` stays gitignored planning state; the record belongs in the repo.

## Pause output

Show the increment, the questions, and the answer assumed for each.

```text
**Increment:** 003-chart-drilldown
Q1 - <question>: <body>
Recommended: <answer>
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
