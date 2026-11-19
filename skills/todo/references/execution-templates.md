# Execution Templates

Subagent briefs. Pointers, not pasted ticket bodies.
`todo.py dispatch` and `todo.py brief` fill these templates from the DAG and ticket fields.
Each generated brief binds skill references to the helper's skill tree, including references inside linked instructions such as the build steps used by a resume brief.
Send the generated text unchanged through either harness runner; do not write a second brief.

## Contents

- build-ticket — one ticket, one subagent
- build-ticket-resume — pick up Stage: BUILD
- evidence-review - check each ticket's evidence before it lands
- slice-gate-review — independent gate review

## build-ticket

```
You are implementing one ticket in your own git worktree. The ticket file is
the source of truth, and it is read only to you.

**Ticket:** <absolute path to .agent-local/tickets/<NNN-slug>.md>
**PRD (if present):** <absolute path>
**DAG (if present):** <absolute path to .agent-local/plan/task-sequence.md>
**Exploration notes (if present):** <absolute path outside the repo>
**Worktree:** <absolute path; every edit, shell command and git command runs here>
**Branch:** <your ticket branch, checked out in Worktree>
**Base:** <full sha of the feature-branch tip your work starts from>
**Baseline log:** <absolute path to the base's covering-suite log; its failures are not yours>
**Report:** <absolute path of .agent-local/reviews/<id>-report.md inside Worktree>

If a skill tool is unavailable, read `~/dotfiles/skills/tdd/SKILL.md` and
`~/dotfiles/skills/verify/SKILL.md` and follow them at the named steps below.

1. Read the ticket, its Read-First files (repo paths are relative to Worktree),
   any pointers, and the change-quality pass,
   `~/dotfiles/skills/shared/CHANGE_QUALITY_PASS.md`.
   Carry its authoring contract from the ticket into implementation and the report.
2. Create and edit files only inside Worktree: nothing else in the primary
   checkout and nothing in a sibling worktree. Never edit a ticket or plan
   file: the orchestrator is their only writer, and it records Worktree,
   Branch, Base and Report on the ticket
   (`~/dotfiles/skills/shared/TICKET_CONTRACT.md#fields-the-orchestrator-writes`).
   Run git only in Worktree and commit only to Branch: never `git -C` another
   path, and never checkout, switch, reset, rebase, stash, merge, cherry-pick,
   push, delete a branch, or add or remove a worktree.
   If the change must write a `VERIFY` path or a file outside the ticket's Files, stop and report it:
   parallel builds rely on disjoint written paths.
3. Invoke tdd. Phase 0 writes `<Worktree>/.agent-local/tickets/tdd/toq-<id>.yaml`
   with Base as its diff_base; do not skip it. No user confirms the TOQ, so
   proceed with it. Then red-green against the ticket ACs; for a text-only AC,
   red is its check failing before the edit. Keep the first red output.
   If the ticket changes frontend UI, invoke `/ui` for visual implementation
   and browser review within ticket scope; keep `/tdd` as owner of AC order.
4. When ACs are green, run the project's lint and type checks
   (`pre-commit run -a` where the project uses pre-commit; stage new files
   first, since `-a` skips untracked files), the ticket's Verify commands with
   <Base> replaced by Base, and the suites covering the files you changed
   since Base (in ~/dotfiles: `test-impact run`).
   Run pre-commit and each suite through
   `~/dotfiles/skills/shared/scripts/longrun.sh` with
   `--dir <Worktree>/.agent-local/logs`, so each log starts with the `state=`
   of the tree it tested; wait on each per
   `~/dotfiles/skills/shared/LONG_RUNNING_CHECKS.md` and never end your turn
   while one runs. Never run the project's full suite; it runs at most once
   per PR, outside the tickets. If Verify runs the full suite, run the covering
   suites instead and name that deviation in your report.
   Compare failing test ids with Baseline log: an id it lists is pre-existing,
   so report it separately; every other failure is yours.
   In Cursor, read logs through the shell; its Read tool refuses `*.log` when
   `.cursorignore` lists it.
5. Review the final diff (`git diff <Base>` plus untracked files) against the
   contract, then invoke verify. Do not claim done until it passes.
6. Commit the change on Branch as one commit with a conventional-commit
   subject built from the ticket title (`feat: <ticket title>`, or `fix:`,
   `docs:`, `test:`, `chore:`). No ticket or planning id (this plan's ticket
   ids, `ADR-` or `AP-` numbers) in subject or body: those stay local, and
   `todo.py` refuses a commit that names one. No agent trailers (co-author or
   "generated with" lines). Fix what the commit hooks flag in your own files.
7. Write the report to Report: the concise account of the change (not the
   ticket repeated or a file inventory), per-AC evidence (command + result),
   the red output, each log's path with its first line (`state=...`),
   surprises, and remaining risks or questions.
8. End your final message, at most 8 lines of summary, with exactly one of
   these as its last line:
   RESULT: <id> COMPLETE <full commit sha>
   RESULT: <id> BUILD <one-line reason>
   RESULT: <id> FAILED <one-line reason>
   Use COMPLETE only when verify passed and the commit is on Branch.
   Do not start another ticket.
   Also write that final message to `<result-file>`.

If tdd or verify fails, end with the BUILD or FAILED line and name the blocker.

Stop and report an unresolved consequential decision that exceeds the
ticket's authorization; reuse approved decisions and project rules.
```

## build-ticket-resume

```
You are resuming a ticket whose Stage is BUILD, in the worktree its builder
used. The ticket is read only to you.

**Ticket:** <absolute path>
**Worktree:** <the ticket's recorded Worktree>
**Branch:** <the ticket's recorded Branch>
**Base:** <the ticket's recorded Base>
**Baseline log:** <absolute path>
**Landing failure (if landing ejected it):** <absolute path to the failing log>
**Report:** <absolute path of .agent-local/reviews/<id>-report.md inside Worktree>
**PRD / DAG (if present):** <absolute paths>
**Re-scope:** <yes when the ticket work definition changed, otherwise no>

1. Read the build-ticket brief in
   `~/dotfiles/skills/todo/references/execution-templates.md`; its step 2
   binds you from the start. Then read the ticket and the TOQ at
   `<Worktree>/.agent-local/tickets/tdd/toq-<id>.yaml`. If no TOQ, run tdd
   Phase 0 first.
2. In Worktree, check `git diff <Base>` and untracked files against the
   ticket ACs: which are green, which are still red. A Landing failure's
   failing tests are red too: your commit fails them together with the
   tickets now in Base. Fix them within the ticket's written paths, and add that
   log's suites to the runs in build-ticket step 4.
3. If Re-scope is yes or the TOQ's diff_base is not Base, re-scope.
   The orchestrator's field writes are not a scope change.
4. Resume tdd at the first un-green AC, applying the shared change-quality pass.
5. Then follow build-ticket steps 4-8, ending with its result line. If Branch
   already has a commit past Base, fold any new change into it with
   `git commit --amend`, so the ticket stays one commit whose message
   follows step 6. Also write your final message to `<result-file>`.

Do not re-derive scope or rewrite already-passing code.
```

## evidence-review

```
You are the evidence reviewer for the tickets below. Every ticket, worktree
and file is read only to you.

Per ticket:

**Ticket:** <absolute path>
**Worktree:** <the ticket's recorded Worktree>
**Base:** <the ticket's recorded Base>
**Commit:** <the sha in the ticket's Builder-Result>
**Report:** <the ticket's recorded Report>
**Result line:** <the builder's RESULT: line, verbatim>
**Baseline log:** <absolute path>

1. Read `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md` and apply it to each
   ticket. The fields above are the inputs its Invocation contract lists; the
   builder's logs are under `<Worktree>/.agent-local/logs`.
2. Run only the read-only commands it allows. Never edit a ticket or plan
   file: the orchestrator acts on your verdict lines.
3. Reply in its output contract. Each PASS row's Evidence quotes the log's
   `state=` line or an exit status; `todo.py record` refuses the review
   otherwise. End with one verdict line per ticket, all together:
   # VERDICT <id>: VERIFIED | DRIFT-DETECTED | EVIDENCE-INSUFFICIENT
   Also write the reply to `<result-file>`, the one file you may write.
```

## slice-gate-review

```
You are reviewing slice <slice-id>. Non-gate tickets are COMPLETE.
The gate ticket is NEW. Every ticket is read only to you.

**Gate ticket:** <absolute path>
**Slice tickets:** <absolute paths>
**Feature worktree:** <absolute path> at <tip sha>
**PRD parity / demo policy:** <absolute path of PRD.md in the DAG's folder> (if present)

1. Collect the evidence named by the gate, including any required artifacts.
   Run every gate check, log read and `state=` comparison in Feature worktree; the integrated code is checked out only there.
   Read each gate's log and exit code per `~/dotfiles/skills/shared/LONG_RUNNING_CHECKS.md`.
   A log counts only when its `state=` equals what `longrun.sh state` prints in Feature worktree; re-run a missing or stale one.
2. Independent review (subagent or fresh session; inline only if needed,
   mark run: inline):
   - Every gate AC has named evidence, including any required artifact.
   - The checks exercise real services or inputs when the gate requires them.
   - Relevant failure paths have observable assertions.
3. Look past the ACs: inspect the real artifacts (the integrated code, what
   each script reads and writes, the checks' output) for anything no gate AC covers.
4. Report PASS or FAIL with the evidence for each gate AC; on FAIL, name the missing evidence.
   List step 3's findings apart, under `Beyond the ACs`; they do not change the verdict.
   A Verify `Cleanup` block never decides the verdict: run what you may, list the rest.
   Then end your final message with exactly one of these as its last line:
   GATE <gate-id>: PASS
   GATE <gate-id>: FAIL
   The orchestrator sets Stage from your report.
   Do not start the next slice.
   Also write that message to `<result-file>`.
```
