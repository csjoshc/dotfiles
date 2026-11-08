# Ticket contract

The one definition of a `.agent-local/tickets/NNN-slug.md` file.
spec writes it, a `/todo` drive's orchestrator updates it, and `/tdd` and `/todo` read it.
No other file restates this schema; link here instead.

## Contents

- Frontmatter
- Fields the orchestrator writes
- Body
- Checks
- Defaults
- Integration gates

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
`Stage` is `NEW` at write, `BUILD` at dispatch, `COMPLETE` after verified ACs, or `FAILED` / `BLOCKED`.
After `NEW`, the drive's orchestrator sets every `Stage` value, and builders report a result line instead of editing the ticket ([Fields the orchestrator writes](#fields-the-orchestrator-writes)).
`Files[].action` is `CREATE | MODIFY | VERIFY | DELETE`; add a `description` only when the path doesn't say enough.
Use file count as a review signal, not an automatic split or approval gate.
Keep tests and required consumer migrations with the behavior they validate.

Optional: `Risk` (`low | medium | high`, required for helper dispatch), `Blocks`, `Type` (`integration-gate` for gates), `Gate` (the gate that validates this ticket), `Validates` (on a gate: the tickets it proves), `Read-First`, `Assumptions-Validated` (PRD assumption ids), `Regression-Baseline` (commands that must stay green), `Lands`.
`Lands` is `alone | with-plan`: `alone` merges as its own PR off the default branch once its checks pass; `with-plan`, the default, merges with the rest of the plan.
A `BLOCKED` ticket also needs `Blocked-By` (what it waits for) and `Unblock-Check` (one command that exits 0 once unblocked).

Paths are repo-relative, or absolute for other repos.
A `MODIFY`, `VERIFY` or `Read-First` path must exist now or be created by a ticket this one depends on, directly or transitively.

## Fields the orchestrator writes

The orchestrator is the agent that runs a `/todo` drive and dispatches one builder subagent per ticket, or the session running `/todo manual`, which does the same bookkeeping while the user runs each stage.
It is the only writer of these fields; builders and reviewers read tickets and never edit them.

`todo.py` writes every field below; the orchestrator passes it results and never edits them by hand.
The checks behind each write live in `todo/scripts/todo.py`, and a refusal names the boundary to resolve.

At dispatch (`todo.py dispatch <dag> <id>...`):

- `Stage: BUILD`
- `Worktree: <absolute path>`: the worktree the builder works in.
- `Branch: <name>`: the branch checked out there.
- `Base: <full sha>`: the feature-branch commit the builder starts from.
- `Dispatched-At: <ISO time>`
- `Dispatches: <n>`: incremented on every dispatch, including resumes.
- `Ticket-Hash: <sha256>`: the work definition's `Files`, `Depends-On`, Scope, Acceptance Criteria → Tests and Verify.
  Notes and orchestrator fields do not change this hash; a changed hash makes the next dispatch a re-scope.

A re-dispatch removes `Builder-Result`, `Report` and `Review`, so the ticket reads as in flight again.
Tickets created before the helper may lack `Dispatches` and `Ticket-Hash`; absence is not a malformed ticket.

When a builder or reviewer returns (`todo.py record <dag>`, with the message on stdin):

- `Builder-Result: <COMPLETE|BUILD|FAILED> <sha or one-line reason> (<ISO time>)`: from the `RESULT:` line that ends the builder's final message.
- `Report: <absolute path>`: the report the builder wrote to `<worktree>/.agent-local/reviews/<id>-report.md`.
- `Review: <verdict> (<ISO time>)`: the independent reviewer's VERIFIED, DRIFT-DETECTED or EVIDENCE-INSUFFICIENT.

While landing (`todo.py land <dag> <id>`, then again with `--log <log>`):

- `Landing-Log: <absolute path>`: the archived log of a failed candidate; the feature does not move.
- `Landed: <sha> on <feature branch>`: written once, right after the feature fast-forwards to a tested candidate; a rebase writes no ticket field.
- `Report: <absolute path>`: repointed at the plan folder's copy, because landing removes the worker.
- `Stage: COMPLETE`
- `Completed-At: <date>`

Completion is written last, so an interrupted landing is finished by rerunning the same command.

When the orchestrator decides a ticket failed or is blocked (`todo.py record <dag> 'STAGE <id>: FAILED <reason>'` or `'STAGE <id>: BLOCKED <blocked-by> UNBLOCK-CHECK <command>'`):

- `Blocked-By: <reason>`: the condition preventing progress.
- `Unblock-Check: <command>`: the check that establishes when the block is resolved.

## Body

Required sections, in this order:

1. `## Scope`: what changes, naming the files.
2. `## Acceptance Criteria → Tests`: the table below.
3. `## Verify`: one bash block that exits non-zero when any AC fails.
   Give each command its expected duration as a comment (`# ~40 s`); outside an integration gate, run only the AC checks and the suites covering the ticket's files.
4. `## Notes`: implementation anchors (APIs, existing functions, decisions with a one-line reason).

Optional, only when they have content: `## Not Doing`, `## Docs to Update`, `## Assumptions`, `## Failure Protocol` (only to override the default).
Name documentation updates when existing documentation would become inaccurate; record them in Scope or Notes, or use `## Docs to Update` when a separate list helps.

Establish the [authoring contract](QUALITY_RUBRIC.md#change-quality-pass) in these existing sections before delegation.
Scope holds intent and delivery; Notes holds structure, consumers, and approved decisions; ACs/Verify hold the evidence obligations.
No extra table columns or contract document are required.

### The AC table

```markdown
## Acceptance Criteria → Tests

| AC | Check | Tier |
|---|---|---|
| AC-1 Given two added tests and one edited, when changed tests are listed, then exactly those three ids return | `gate/scripts/test_scope.py::test_changed_tests_python` | T1 |
| AC-2 (failure path) Given a feature slice with no changed test, then red-first fails "no new or changed test" | `gate/scripts/test_red_first.py::test_feature_without_tests_fails` | T2 |
| AC-3 Given the settings file after the change, then its first two hook entries are unchanged | `jq -c '.hooks.PreToolUse[0:2]' ~/.claude/settings.json \| diff - "$TMPDIR/before.json"` | T1 |
```

- **AC**: Given/When/Then, one behaviour, binary. The Then clause states the expected result; that is the assertion.
- **Check**: either one test id (`path::test_name`, run with the project's runner) or one shell command. One test per row; never `-k "a or b"`, which passes when any one name exists. Escape a literal `|` as `\|`.
- **Tier**: `T1 | T2 | T3`, from the PRD risk surface; use the highest tier of the paths the AC touches.
- Include as many rows as the behavior needs, with at least one observable outcome.
  Cover meaningful failure and recovery behavior when the change introduces it.
- Select checks that fit the change.
  A text search proves wording exists, not that an instruction works; use a behavior check when the claim depends on behavior.

## Checks

A check is load-bearing only if it can fail.

- Run it before the change: it must fail for the expected reason (test not found, file missing, string absent), not because a tool is missing.
  The exception is a preservation check (something must stay unchanged), which passes before and after.
- Never let missing input pass: assert globs match files before reading them, use `jq -e`/`jq -er`, make `awk` fail when its line is absent, guard `${TMPDIR:?}`.
- Under `set -e`, a bare `! cmd` line never fails the script; write `if cmd; then exit 1; fi`.
- Match transcripts and logs structurally (jq on tool calls), not with a grep that also matches the prompt or loaded skill text.

## Defaults

These apply to every ticket unless its body overrides them.

- **Test evidence**: record the checks and results required to verify each AC; retain red and green evidence when test-first work requires it.
- **Mutation**: use a targeted mutation when needed to assess test sensitivity; see `tdd/MUTATION.md`.
- **Test pattern**: `/tdd` Phase 0 picks it from the tier and the AC (`tdd/SCOPING.md`).
- **Failure protocol**: when progress stops, the builder ends with a `BUILD` or `FAILED` result line, and its report names the failure, anything the ticket is blocked on, and the next action.
  The orchestrator records that result on the ticket and sets `FAILED` or `BLOCKED` when one applies.
  Preserve pre-existing and other work; do not automatically revert files.
- **Style**: plain English, one sentence per line in prose, no em dashes, no plan labels (ticket or decision ids) in committed code, comments or test names.

## Integration gates

A ticket with `Type: integration-gate` changes no code and verifies the integration it names.
Create a gate when separate integration evidence is needed; a slice does not need one by default.
Use real services or inputs when they are necessary to prove the behavior.
State the gate's checks and required evidence in its existing AC and Verify sections.
Plan a gate as targeted checks at the seams its tickets meet, plus one smoke run through the assembled path: one AC row per seam (two callers on one lock, a killed holder, the engine stopped), each with a check that can fail.
The project's full suite runs once per PR before `pr-create`; a gate repeats it only when the suite is itself the integration under test, since a gate whose only check is the full suite proves nothing that PR run would not.
Optional sections:

- `## Silent Failure Detection`: a relevant check for a plausible silent failure.
- `## Proof`: required artifacts and results when the gate needs them.

Review the evidence independently when feasible; otherwise record an inline review and its limits.
The orchestrator passes `GATE <id>: PASS` or `GATE <id>: FAIL` to `todo.py record <dag>`.
The gate's dependencies must already be COMPLETE.
PASS writes `Review: PASS`, `Stage: COMPLETE` and `Completed-At`.
FAIL writes `Review: FAIL`, leaves the gate `NEW` and halts the drive.
A later PASS replaces FAIL; changing away from PASS refuses.

## Feature gates

An integration gate proves tickets work together; a feature gate is a runtime on/off switch.
They are different things and this contract does not spend one word on both.

A ticket that adds or keeps a runtime flag records one `## Notes` line per item below:

- the two states, and who or what flips it
- what the off state does in every layer that acts on the feature, not only the UI (a hidden button over a worker that still writes rows is not off, see `../reviews/arch-violations/09-evolution.md`)
- the check that exercises each state
- the condition and owner for removing the flag

A ticket with no runtime flag records `No runtime flag: <why not>` there instead.
Absence is the default answer; an unstated flag is the finding.

Keep the ticket short. Do not paste the PRD or chat. Point at them.
Load-bearing questions the subagent must answer or halt on live in `## Notes`.
Reversible assumptions go there as `[ASSUMPTION: ...]`, not as user questions.
