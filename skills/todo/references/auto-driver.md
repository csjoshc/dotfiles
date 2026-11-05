# Drive loop

Bare `/todo` and `/todo auto` use this loop. `/todo auto <N>` caps tickets;
`/todo auto until <condition>` stops on a loose state match.

## Contents

- State → action
- Build waves
- Runner selection
- Halt conditions
- Halt output
- Forbidden actions

## State → action

| Detected state | Action |
|---|---|
| `fresh` | If the user named work: write thin DAG + tickets (or skip tickets for a small change) and continue. Small scoped frontend UI → `ui`. If no feature description: **HALT** and ask. |
| `planning` / `prd-done-no-dag` | Continue challenge |
| `audit findings` | Fix or **HALT** with the finding |
| `dag-done` | Invoke spec |
| `ready` | Select a safe wave, then use the printed dispatch commands |
| `waiting` | Wait for dependencies; do not dispatch |
| `gate-pending` | Generate the gate brief with `python3 ~/dotfiles/skills/todo/scripts/todo.py brief <dag> gate <id>`; use independent review when feasible and record inline review otherwise. Pass the returned GATE line to `python3 ~/dotfiles/skills/todo/scripts/todo.py record <dag> '<line>'`. With the plan's last gate, first apply the aggregate PR size/scope checkpoint in Build waves step 7, then start the aggregate review (`pr-create` Phase 0.3, read-only) alongside the gate; its findings block per that phase's follow-up rule |
| `in-flight` | Await the harness result; use dispatch --gone only after the builder is confirmed gone |
| `returned-build` | Apply the one-retry rule, then use the generated resume brief |
| `returned-failed` | Halt and decide whether the builder may resume |
| `review-failed` / `gate-failed` | Halt with the review evidence; a failed review requires the user's decision |
| `failed` / `blocked` / `unknown` | Halt with the reason or missing fact; a blocked ticket needs its Unblock-Check satisfied |
| `awaiting-review` | Review it (Build waves step 5); re-dispatch it only when a failed review halts and the user approves, or when step 6 ejects it |
| `verified` | Run the printed land command to prepare its candidate |
| `landing-pending` | Run `todo.py land <dag> <id>` to recover the owned candidate; run the wave-covering tests externally if evidence is missing, then pass the finished log with `land --log <log>` |
| `landing-failed` | Run `todo.py land <dag> <id>` to finish retaining evidence and disposing of the failed scratch; after the wave, rebase externally and use `dispatch --gone` |
| `landing` | Run `todo.py land <dag> <id>` to finish report archival and guarded cleanup after the fast-forward; never pick or test it again |
| `all-complete` | Apply the aggregate PR size/scope checkpoint in Build waves step 7 unless the last gate already did, then take the requested endpoint: print the delivery handoff, then stop (`build`) or continue into `pr-create` (`through PR`, `through merge-ready`) |
| `complete` | No ticket action; when every ticket and gate is complete, use the all-complete endpoint |

ticket-review is optional. Do not wait on a critic report.

## Build waves

1. Confirm the source worktree is clean before the first source change. Ignore
   `.agent-local/plan/`, `.agent-local/tickets/`, and other local planning artifacts. If unrelated
   source changes exist, stop and ask. If the plan has a `Lands: alone` ticket
   or a PR endpoint, ask once whether its branches may be pushed and opened as
   PRs as their gates pass; the answer holds for the whole drive. Keep driving
   meanwhile; until a yes, push nothing.
   Before the first wave, and again after any rebase onto a moved default
   branch (step 7), run the suites covering every ticket's `Files:` once on
   the feature branch tip through `longrun.sh`. Keep that baseline log: every
   builder and reviewer gets it as the list of known failures.
   Record `Feature-Worktree`, `Feature-Branch` and `Baseline-Log` in the primary DAG once at drive creation
   ([header format](state-detection.md#drive-header)); then use `todo.py status <dag>` for current ticket state.
2. **Next wave.** From the DAG, take tickets whose `Depends-On` are COMPLETE.
   Lite mode: one ticket at a time unless `Depends-On` is explicit.
   Ask mode: answer this wave's gate questions and record them before any
   subagent starts ([ask-mode.md](ask-mode.md)).
3. **Parallel-safety.** Group only tickets with disjoint `Files:` and low risk.
   When tickets overlap only through a test file, make them disjoint per the
   [ticket template](../../spec/references/ticket-template.md) test-file rule,
   moving existing tests there, rerunning their suite, and committing the move
   on the feature branch so the wave's worktrees start from it.
   `Risk: medium` or higher, mutation hubs, and integration gates run solo.
   When commits are allowed (the default), run
   `python3 ~/dotfiles/skills/todo/scripts/todo.py dispatch <dag> <id>...`.
   It preflights the whole selection, cuts each worker from the feature tip,
   writes the dispatch fields and prints the existing build or resume template.
   Repeating an in-flight dispatch only reprints its brief.
   Add `--gone` only after the harness reports the builder returned or gone.
   A missing owned worker can be recovered from its surviving branch and archived evidence;
   a refusal names the fact to resolve, never a request to hand-edit fields.
   If the user said not to commit, nothing runs in parallel and no worktree is
   cut: build one ticket at a time in the feature worktree, where its builder
   commits nothing, and capture a before-wave source snapshot as specified in
   `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`; retain it for retries and resume.
   Every dispatched ticket has a `Worktree`, because state detection reads its
   TOQ from there, so a ticket built this way still gets the dispatch fields,
   with the feature worktree as its `Worktree` and `Branch: none`, so a
   resumed builder commits nothing.
4. **Spawn.** Pick the runner (see Runner selection below). Either way, each
   ticket gets one subagent with the brief printed by `dispatch`, unchanged.
   For the no-commit exception, fill the existing build template with its recorded inputs.
   Pointers only. For frontend UI scope, the brief tells the
   subagent to invoke `ui`. As the wave starts, post its ticket ids, an ETA
   as a clock time (from `longrun.sh` history, else the tickets' Verify
   duration comments), and what will wake you. When a builder returns,
   pass its final message on stdin to `python3 ~/dotfiles/skills/todo/scripts/todo.py record <dag>`
   at once, so the ticket tells a builder that finished from one that died.
   Only trailing RESULT lines count; a refused COMPLETE prints the BUILD line to record instead.
   Keep builder, reviewer, gate and orchestrator messages separate.
   No-commit mode retains the contract's manual result and report writes.
   - *Harness runner:* write one throwaway run covering this wave's
     builders; record their results as soon as it returns, then review
     (step 5).
   - *Fallback:* one `Agent` call per ticket, same turn, background.
     The generated brief already includes read-first skill paths for harnesses without a skill tool.
     Those paths resolve to the helper's own skills checkout, including when testing a branch.
5. **Review.** The reviewer in `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`
   checks each ticket on its own worktree's diff from its base; give it the
   [evidence-review](execution-templates.md#evidence-review) brief generated by
   `python3 ~/dotfiles/skills/todo/scripts/todo.py brief <dag> review <id>...`.
   The helper fills the recorded inputs for every selected ticket and refuses missing fields.
   Pass the reviewer's final message on stdin to
   `python3 ~/dotfiles/skills/todo/scripts/todo.py record <dag>`.
   It records the trailing verdicts only after an earlier recorded COMPLETE.
   A failed review still halts for the user's decision; recording VERIFIED does not land anything.
   Each builder's own logs are its evidence, since
   no other ticket's edits are in its worktree; the parent never re-runs a
   suite on the same `state=`.
   Only when the user said not to commit is there an after-wave snapshot:
   capture it and pass both snapshots and the report instead, including
   uncommitted and untracked source; earlier tickets' work is part of the
   before-state, not new drift.
6. **Land.** ALL VERIFIED → take tickets one at a time in DAG order.
   The feature moves only to a tested passing combination; failures never need a feature revert.
   - Run `python3 ~/dotfiles/skills/todo/scripts/todo.py land <dag> <id>`.
     It prepares or recovers one detached scratch candidate at the current feature tip.
     Only that scratch receives the reviewed pick; conflicts halt and an in-progress pick is aborted there.
   - In the printed scratch, run the union of the wave's covering suites externally through `longrun.sh`.
     Set `--dir` to the primary plan's `reports/` directory so logs outlive both disposable worktrees.
     Resume a live check by waiting on its own log, not by starting another run.
   - Pass the finished log to `python3 ~/dotfiles/skills/todo/scripts/todo.py land <dag> <id> --log <log>`.
     The helper requires current clean-tree evidence and the exact reviewed patch.
     Exit 0 permits ff-only promotion, immediate `Landed`, report archive/repoint, guarded cleanup and COMPLETE last.
     A nonzero exit archives failure evidence and the report, removes only safe owned scratch, and leaves the feature unchanged.
     There is no failed-test override; the agent still interprets the failure against baseline.
   - After interruption, run the same `land` command without a log.
     A retained candidate and archived passing evidence recover a fast-forward that preceded the `Landed` write.
     Completed mutations and tests are not repeated.
     Missing evidence, foreign paths, dirty source, nested worktrees, live processes or durable local state halt without deletion.
   Once each ticket of the wave has landed or been ejected, rebase each ejected branch externally onto the feature tip, then run
   `python3 ~/dotfiles/skills/todo/scripts/todo.py dispatch <dag> <id> --gone`.
   The helper checks the rebased patch against the recorded result before updating Base,
   preserves the failing log and prints the resume brief with Landing failure.
   Conflicting or ambiguous state halts instead of reviewing against the old Base.
   If the user said not to commit, there is nothing to land: set
   `Stage: COMPLETE` and `Completed-At` on the VERIFIED ticket, copy its
   report into the plan folder and repoint its `Report`, write no `Landed`,
   and commit nothing. Big mode changes this step and steps 1 and 7
   ([big-mode.md](big-mode.md)).
   - `Lands: alone` (`~/dotfiles/skills/shared/TICKET_CONTRACT.md`): also
     cherry-pick its landed commit onto its own branch off `origin/<default>`
     in a new worktree, and rerun its Verify there. If step 1 allowed it,
     open its PR with `pr-create`. A cherry-pick conflict or a Verify failure
     there is a halt.
   Never commit `.agent-local/plan/`, `.agent-local/tickets/` or other planning
   dirs. ANY drift or missing evidence → **HALT**.
7. **Loop.** At each wave boundary, fetch; if `origin/<default>` moved, rebase
   the feature branch onto it in its worktree, then rerun the project's lint
   and the suites covering the files the rebase changed. If the user said not
   to commit, skip that rebase and say so in the next wave's start post
   (step 4); do it once, with the same reruns, after the final commit and
   before the PR. Never `git stash`.
   At slice boundaries and before final completion, apply the
   [change-quality pass](../../shared/QUALITY_RUBRIC.md#change-quality-pass)
   review budget to the aggregate proposed PR, not only the latest ticket.
   Recommend further coherent splits without creating branches for them.
   When a ticket fails or blocks, record the orchestrator's decision with
   `python3 ~/dotfiles/skills/todo/scripts/todo.py record <dag> '<line>'`,
   using `STAGE <id>: FAILED <reason>` or
   `STAGE <id>: BLOCKED <blocked-by> UNBLOCK-CHECK <command>`.
   The helper records the decision; it does not choose whether to halt or retry.
   Re-detect state.

## Runner selection

Some harnesses expose a tool that runs a model-written script of phased,
parallel subagents (Claude Code `Workflow`, oh-my-pi `workflowz`; others will
follow). Use it when present; otherwise use the fallback. The skill owns the
pipeline, the harness owns execution. Nothing below depends on one vendor.

Neither path uses harness worktree isolation for builders. In a 2026-11-04
trial (https://github.com/csjoshc/dotfiles/issues/138), Cursor's
`best-of-n-runner` ran in the primary checkout on main, and Claude Code's
`isolation: worktree` can only base a subagent worktree on the default branch
or the session's HEAD. Builders work in the worktrees Build waves step 3 cuts.

- The run is a throwaway compiled view of the current wave: its ready tickets
  and their `Files:` grouping. Regenerate it on every drive.
  Never write it under `.agent-local/plan/` or `.agent-local/tickets/`; the tickets are the only
  durable state and the only resume point.
- Phase prompts are the briefs in execution-templates.md, filled in as Build
  waves step 4 says. No ticket bodies inside the script. Where the runner types
  its subagents by role, name a write-capable role for build agents.
- A subagent's account of its own tools or skill loads is a claim, not
  evidence; the reviewer checks the diff and test output, as always.
- One run covers one wave. Several waves need several runs so a single run
  stays inside the harness's size guideline and a halt lands between waves.
- The run ends early with a halt payload (reason, ticket ids) on any halt
  condition; the parent prints the Halt output. Runs do not ask the user.
- Scripts may be forbidden from reading the clock or random. Any timestamp
  the reviewer needs comes from an agent inside the run, not the script.
- If the runner's subagents cannot invoke skills (`tdd`, `verify`, `ui`),
  use the fallback for that harness and note it on the ticket.

## Halt conditions

- `fresh` with no feature description
- Unresolved consequential question, conflicting tickets, or undefined success
- A builder that returns without `RESULT: <id> COMPLETE` after one retry
- Evidence reviewer: DRIFT-DETECTED or EVIDENCE-INSUFFICIENT
- Gate review: FAIL
- User stop condition or ticket cap
- ≥3 consecutive tool failures without progress
- Operator interrupt

## Halt output

```markdown
# /todo halted

**Reason:** <pipeline-complete | needs-input | build-blocker | drift-detected |
evidence-insufficient | gate-failed | user-condition-met | ticket-cap-hit |
error-budget | operator-interrupt>

**Progress this run:**
- Tickets advanced: <count> (<ids>)
- Checkpoints: <count> (<SHAs>)
- Subagents: <count>

**State:** <detected>
**Next:** <question or action>
```

## Forbidden

- Push without the user's yes (the Build waves step 1 answer counts), or merge, approve or enable auto-merge without the user's word in this turn
- Invent a feature when `fresh` has no description
- Auto-accept drift or missing evidence
- Recurse `/todo auto` from a subagent
- Let a builder or reviewer edit a ticket or plan file
- Run two builders in one worktree
- Skip evidence review
- Bypass challenge sign-off when challenge is in use
- Commit `.agent-local/plan/` or `.agent-local/tickets/`
- Persist a harness run script as a planning artifact, or treat it as state
