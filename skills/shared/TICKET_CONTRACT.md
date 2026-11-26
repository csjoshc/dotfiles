# Ticket contract

The one definition of a `.agent-local/tickets/NNN-slug.md` file.
spec (or a fresh drive's orchestrator) writes it, the orchestrator updates it, and `/tdd` and `/todo` read it.
No other file restates this schema; link here instead.

## Contents

- Frontmatter
- Fields the orchestrator writes
- Body
- Checks
- Defaults
- Integration gates
- Spikes

## Frontmatter

```yaml
---
id: T-3
title: "Red-first on added or changed tests"
Stage: BUILD
Depends-On: [T-2]
Blocks: [IG-1]
Files:
  - action: CREATE
    path: gate/scripts/red_first.py
    test: false
  - action: MODIFY
    path: gate/scripts/test_scope.py
    test: true
Read-First:
  - gate/scripts/gate.py
---
```

Required: `id`, `title`, `Stage`, `Depends-On` (may be `[]`), `Files` (at least one entry).
`Stage` is `NEW` at write, `BUILD` at dispatch, `COMPLETE` after verified ACs, `FAILED` / `BLOCKED` / `CANCELLED`.
After `NEW`, the orchestrator sets every `Stage` ([below](#fields-the-orchestrator-writes)).
`Files[].action` is `CREATE | MODIFY | VERIFY | DELETE`; add a `description` only when the path doesn't say enough.
`VERIFY` is a file the ticket reads and must keep green, never writes.
`dispatch` refuses a ticket whose `Files` omits a test `tests/scope.py --paths` selects.

Optional: `Risk` (`low | medium | high`, required for helper dispatch), `Blocks`, `Type` (`integration-gate` for gates, `spike`), `Time-Box` (`<n>m|h|d`, on a spike), `Gate` (the gate that validates this ticket), `Validates` (on a gate: the tickets it proves), `Read-First`, `Assumptions-Validated` (PRD assumption ids), `Regression-Baseline` (commands that must stay green).
Every ticket lands on the plan's one feature branch; work that must ship on its own is its own plan.
A `BLOCKED` ticket also needs `Blocked-By` and `Unblock-Check`.

Paths are repo-relative, or absolute for other repos.
A `MODIFY`, `VERIFY` or `Read-First` path must exist now or be created by a ticket it depends on, directly or transitively.

## Fields the orchestrator writes

The orchestrator runs a `/todo` drive, dispatching one builder per ticket, or `/todo manual`, doing the same bookkeeping while the user runs each stage.
It alone writes these fields, always through `todo.py` and never by hand; builders and reviewers never edit tickets.
Its checks live in `todo/scripts/todo.py`, and a refusal names the boundary to resolve.

At dispatch (`todo.py dispatch <dag> <id>...`):

- `Stage: BUILD`
- `Worktree: <absolute path>`: where the builder works.
- `Branch: <name>`: checked out there.
- `Base: <full sha>`: the feature-branch commit the builder starts from.
- `Dispatched-At: <ISO time>`
- `Dispatches: <n>`: incremented on every dispatch.
- `Ticket-Hash: <sha256>`: of `Files`, `Depends-On`, Scope, Acceptance Criteria → Tests and Verify.
  A changed hash makes the next dispatch a re-scope.
- `Bead: <id>`: the ticket's bead on the board.

A re-dispatch removes `Builder-Result`, `Report` and `Review`, so the ticket reads as in flight again.
Tickets from before the helper may lack `Dispatches`, `Ticket-Hash` and `Bead`.

When a builder or reviewer returns (`todo.py record <dag>`; `--file` or stdin):

- `Builder-Result: <COMPLETE|BUILD|FAILED> <sha or one-line reason> (<ISO time>)`: from the builder's closing `RESULT:` line.
- `Report: <absolute path>`: the report the builder wrote to `<worktree>/.agent-local/reviews/<id>-report.md`.
- `Review: <verdict> (<ISO time>)`: the reviewer's VERIFIED, DRIFT-DETECTED or EVIDENCE-INSUFFICIENT.

While landing (`todo.py land <dag> <id>`, then again with `--log <log>`):

- `Landing-Log: <absolute path>`: a failed candidate's archived log; the feature does not move.
- `Landed: <sha> on <feature branch>`: written once, when the feature fast-forwards to a tested candidate; a rebase writes no ticket field.
- `Report: <absolute path>`: repointed at its copy in `reports/` beside the DAG, as landing removes the worker.
- `Stage: COMPLETE`
- `Completed-At: <date>`

Completion is written last, so rerunning the command finishes an interrupted landing.

When the orchestrator decides a ticket failed or is blocked (`todo.py record <dag>` with the drive loop's `STAGE` forms):

- `Blocked-By: <reason>`: what prevents progress.
- `Unblock-Check: <command>`: exits 0 once unblocked.

`todo.py append <dag> <ticket-file> --reason <text>` writes:

- `Added-At: <ISO time>`: when it joined.
- `Added-Reason: <text>`: why it joined.

`todo.py cancel <dag> <id> --reason <text>` writes:

- `Stage: CANCELLED`
- `Cancelled-At: <ISO time>`: when it retired.
- `Cancelled-Reason: <text>`: why it retired.

## Body

Required sections, in this order:

1. `## Scope`: what changes, naming the files.
2. `## Acceptance Criteria → Tests`: the table below.
3. `## Verify`: one bash block that exits non-zero when any AC fails ([two in a gate](#integration-gates)).
   Give each command its expected duration as a comment (`# ~40 s`); outside a gate, run only the AC checks and the suites covering the ticket's files.
   `<Base>` stands for the ticket's `Base`.
4. `## Notes`: implementation anchors (APIs, existing functions, decisions with a one-line reason).
   The orchestrator may add to it by hand; no orchestrator field or `Ticket-Hash` input lives there.

Optional, only with content: `## Not Doing`, `## Docs to Update`, `## Assumptions`, `## Failure Protocol` (only to override the default).
Name the documentation updates that keep existing docs accurate, in Scope or Notes.

Establish the [authoring contract](CHANGE_QUALITY_PASS.md) in these sections before delegation.
Scope holds intent and delivery; Notes holds structure, consumers, and approved decisions; ACs/Verify hold the evidence obligations.

### The AC table

```markdown
## Acceptance Criteria → Tests

| AC | Check | Tier |
|---|---|---|
| AC-1 Given two added tests and one edited, when changed tests are listed, then exactly those three ids return | `gate/scripts/test_scope.py::test_changed_tests_python` | T1 |
| AC-2 (failure path) Given a feature slice with no changed test, then red-first fails "no new or changed test" | `gate/scripts/test_red_first.py::test_feature_without_tests_fails` | T2 |
| AC-3 Given the settings file after the change, then its first two hook entries are unchanged | `jq -c '.hooks.PreToolUse[0:2]' ~/.claude/settings.json \| diff - "$TMPDIR/before.json"` | T1 |
```

- **AC**: Given/When/Then, one behaviour, binary; Then is the assertion.
- **Check**: one test id (`path::test_name`, run with the project's runner) or one shell command. One test per row; never `-k "a or b"`, which passes when any one name exists. Escape a literal `|` as `\|`.
- **Tier**: `T1 | T2 | T3`, from the PRD risk surface: the highest tier of the paths the AC touches.
- Include as many rows as the behavior needs, with at least one observable outcome.
  Cover meaningful failure and recovery behavior when the change introduces it.
- Select checks that fit the change.
  A text search proves wording exists, not that an instruction works; a claim about behavior needs a behavior check.

## Checks

A check is load-bearing only if it can fail.

- Run it before the change: it must fail for the expected reason (test not found, file missing, string absent), not a missing tool.
  The exception is a preservation check (something must stay unchanged), which passes before and after.
- Never let missing input pass: assert globs match before reading, use `jq -e`/`jq -er`, make `awk` fail on an absent line, guard `${TMPDIR:?}`.
- Under `set -e`, a bare `! cmd` line never fails the script; write `if cmd; then exit 1; fi`.
- Match transcripts and logs structurally (jq on tool calls), not with a grep that also matches the prompt or loaded skill text.

## Defaults

These apply to every ticket unless its body overrides them.

- **Test evidence**: record each AC's checks and results; retain red and green evidence when test-first needs it.
- **Mutation**: a targeted mutation when test sensitivity is in doubt (`tdd/MUTATION.md`).
- **Test pattern**: `/tdd` Phase 0 picks it from tier and AC (`tdd/SCOPING.md`).
- **Failure protocol**: a stalled builder ends with a `BUILD` or `FAILED` result line; its report names the failure, any blocker and the next action.
  The orchestrator records it and sets `FAILED` or `BLOCKED` when one applies.
  Keep pre-existing and other work; never auto-revert files.
- **Style**: plain English, one sentence per line in prose, no em dashes, no plan labels (ticket or decision ids) in committed code, comments, test names or commit messages.

## Integration gates

A ticket with `Type: integration-gate` changes no code and verifies the integration it names.
Its `## Verify` holds two bash blocks: `### Evidence`, which alone decides the verdict, and `### Cleanup`.
When to create a gate and how to plan its checks: [ticket guidance](../spec/references/ticket-template.md#integration-gates).
Optional sections:

- `## Silent Failure Detection`: a relevant check for a plausible silent failure.
- `## Proof`: required artifacts and results when the gate needs them.

Review the evidence independently when feasible; otherwise record an inline review and its limits in the gate's `## Notes`.
The orchestrator passes `GATE <id>: PASS` or `GATE <id>: FAIL` to `todo.py record <dag>`.
The gate's dependencies must already be COMPLETE.
PASS writes `Review: PASS`, `Stage: COMPLETE` and `Completed-At`.
FAIL writes `Review: FAIL`, leaves the gate `NEW` and halts the drive.
A later PASS replaces FAIL; changing away from PASS refuses.
A ticket fixing a failed gate joins that gate's `Depends-On`.

## Spikes

A spike is a ticket with `Type: spike`: time-boxed, read-only, ending in a note.
Every `Files` entry is `VERIFY`; `append` and `dispatch` refuse a written path or no `Time-Box`.
`dispatch` cuts no worktree and prints the `spike-templates.md` brief; the agent reads in the feature worktree and writes only `<plan>/reports/<id>-note.md` and its result file.
`record` takes `RESULT: <id> COMPLETE <one-line answer>` when that note exists, and completes the ticket there, with no review.
`land`, a review brief and a verdict refuse a spike.
`status` warns once a spike is past its `Time-Box`, and stops nothing.

## Feature gates

A feature gate is a runtime on/off switch, not an integration gate.

A ticket that adds or keeps a runtime flag records one `## Notes` line per item below:

- the two states, and who or what flips it
- what the off state does in every layer that acts on the feature, not only the UI (a hidden button over a worker that still writes rows is not off, see `../reviews/arch-violations/09-evolution.md`)
- the check that exercises each state
- the condition and owner for removing the flag

A ticket with no runtime flag records `No runtime flag: <why not>` instead.
Absence is the default answer; an unstated flag is the finding.

Keep the ticket short; link the PRD or chat, never paste them.
Load-bearing questions the subagent must answer or halt on live in `## Notes`.
Reversible assumptions go there as `[ASSUMPTION: ...]`, not as user questions.
