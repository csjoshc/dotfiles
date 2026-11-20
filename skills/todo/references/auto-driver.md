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
| `in-flight` | Await the harness result; a builder confirmed gone resumes with `dispatch --gone`, no retry used |
| `returned-build` | Apply the one-retry rule, then use the generated resume brief |
| `returned-failed` | Halt and decide whether the builder may resume |
| `review-failed` / `gate-failed` | Halt with the review evidence; a failed review requires the user's decision |
| `failed` / `blocked` / `unknown` | Halt with the reason or missing fact; a blocked ticket needs its Unblock-Check satisfied |
| `awaiting-review` | Review it (Build waves step 5); re-dispatch it only when a failed review halts and the user approves, or when step 6 ejects it |
| `verified` | Run `land.sh` (Build waves step 6) |
| `landing-pending` | Rerun `land.sh`: it recovers the owned candidate and tests it only if evidence is missing |
| `landing-failed` | Run `todo.py land <dag> <id>` to finish retaining evidence and disposing of the failed scratch; after the wave, rebase externally and use `dispatch --gone` |
| `landing` | Run `todo.py land <dag> <id>` to finish report archival and guarded cleanup after the fast-forward; never pick or test it again |
| `all-complete` | Apply the aggregate PR size/scope checkpoint in Build waves step 7 unless the last gate already did, then take the requested endpoint: print the delivery handoff, then stop (`build`) or continue into `pr-create` (`through PR`, `through merge-ready`) |
| `complete` / `cancelled` | No ticket action; when every ticket and gate is complete or cancelled, use the all-complete endpoint |

ticket-review is optional. Do not wait on a critic report.

## Build waves

`todo.py` does every ticket-field write and worker Git operation; its `Next:` lines and refusals say what to do.
The steps below are the orchestrator's part, the judgment and the runs the helper never does.

1. Confirm the source worktree is clean before the first source change. Ignore
   `.agent-local/plan/`, `.agent-local/tickets/`, and other local planning artifacts. If unrelated
   source changes exist, stop and ask. The whole plan lands on one feature
   branch; if the drive starts on the default branch, cut that branch in a
   worktree first. A PR endpoint pushes that branch and opens its PR as its
   gates pass, without asking; every other branch stays local.
   This workflow requires local commits.
   If the user forbids commits, stop and clarify before proceeding.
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
3. **Parallel by default.** Put every ready ticket with pairwise disjoint written paths (`Files:` entries other than `VERIFY`) in one wave;
   only `Risk: high`, mutation hubs, and integration gates run solo.
   When tickets overlap only through a test file, split it per the [ticket template](../../spec/references/ticket-template.md) test-file rule, rerun its suite, and commit the split on the feature branch so the wave's worktrees start from it.
   Run `python3 ~/dotfiles/skills/todo/scripts/todo.py dispatch <dag> <id>...` for the wave.
   It refuses the whole wave if any ticket may not start, and prints one brief per ticket
   (`--out <dir>`, on `brief` too: one file each).
   Add `--gone` only after the harness reports the builder returned or gone.
4. **Spawn.** Pick the runner (see Runner selection below). Either way, each
   ticket gets one subagent with the brief printed by `dispatch`, unchanged.
   Pointers only. For frontend UI scope, the brief tells the
   subagent to invoke `ui`. As the wave starts, post its ticket ids, an ETA
   as a clock time (from `longrun.sh` history, else the tickets' Verify
   duration comments), and what will wake you. When a builder returns,
   record its final message with `python3 ~/dotfiles/skills/todo/scripts/todo.py record <dag> --file <result file>`
   (the file its brief names; stdin works too)
   at once, so the ticket tells a builder that finished from one that died.
   If it refuses a COMPLETE, record the BUILD line it prints instead.
   Keep builder, reviewer, gate and orchestrator messages separate.
   - *Harness runner:* write one throwaway run covering this wave's
     builders; record their results as soon as it returns, then review
     (step 5).
   - *Fallback:* one `Agent` call per ticket, same turn, background.
     The generated brief already includes read-first skill paths for harnesses without a skill tool.
     Those paths resolve to the helper's own skills checkout, including when testing a branch.
5. **Review.** Give the reviewer in `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`
   the brief from `python3 ~/dotfiles/skills/todo/scripts/todo.py brief <dag> review <id>...`;
   it checks each ticket on its own worktree's diff from its base.
   Record the reviewer's final message, whole, the same way; `record` refuses one that fails `reviews/validate.py --skill evidence-review`.
   A failed review halts for the user's decision; recording VERIFIED does not land anything.
   Each builder's own logs are its evidence, since no other ticket's edits are in its worktree;
   the parent never re-runs a suite on the same `state=`.
6. **Land.** ALL VERIFIED → take tickets one at a time in DAG order.
   The feature moves only to a tested passing combination; failures never need a feature revert.
   `~/dotfiles/skills/todo/scripts/land.sh <dag> <id> -- <check command...>` lands a ticket in these steps:
   - `todo.py land <dag> <id>` prints a scratch worktree holding the candidate.
   - The check, the union of the wave's covering suites, runs there through `longrun.sh`
     with `--dir` set to the primary plan's `reports/`, so logs outlive both worktrees; a live check is waited on, never restarted.
   - `todo.py reap <dag> <id>` ends the processes a returned builder left there (land's `live process under` names them).
   - `todo.py land <dag> <id> --log <log>` takes the finished log:
     a pass fast-forwards the feature and completes the ticket; a failure ejects it and leaves the feature unchanged.
     There is no failed-test override; interpret the failure against the baseline.
   - After an interruption, rerun it; completed steps are not repeated.
   Once each ticket of the wave has landed or been ejected, rebase each ejected branch externally onto the feature tip,
   then run `todo.py dispatch <dag> <id> --gone`, which prints the resume brief with its landing failure.
   Every ticket's commit lands on the one feature branch and nowhere else; a
   ticket that must ship before the plan is its own plan.
7. **Loop.** At each wave boundary, fetch; if `origin/<default>` moved, rebase
   the feature branch onto it in its worktree, then rerun the project's lint
   and the suites covering the files the rebase changed.
   At slice boundaries and before final completion, apply the
   [change-quality pass](../../shared/CHANGE_QUALITY_PASS.md)
   review budget to the aggregate proposed PR, not only the latest ticket:
   report its size, and recommend coherent splits as advice, creating no
   branches for them; the plan still lands as one PR unless the user splits it.
   When a ticket fails or blocks, record the orchestrator's decision with
   `python3 ~/dotfiles/skills/todo/scripts/todo.py record <dag> '<line>'`,
   using `STAGE <id>: FAILED <reason>` or
   `STAGE <id>: BLOCKED <blocked-by> UNBLOCK-CHECK <command>`.
   The helper records the decision; it does not choose whether to halt or retry.
   Re-detect state.

## Runner selection

Some harnesses expose a tool that runs a model-written script of phased,
parallel subagents (Claude Code `Workflow`, OMP `workflowz`). Use it when
present; otherwise use the fallback. The skill owns the
pipeline, the harness owns execution. Nothing below depends on one vendor.

Neither path uses harness worktree isolation for builders. In a 2026-11-04
trial (https://github.com/csjoshc/dotfiles/issues/138), Cursor's
`best-of-n-runner` ran in the primary checkout on main, and Claude Code's
`isolation: worktree` can only base a subagent worktree on the default branch
or the session's HEAD. Builders work in the worktrees Build waves step 3 cuts.

- The run is a throwaway compiled view of the current wave: its ready tickets
  and their `Files:` grouping. Regenerate it on every drive.
  The tickets are the only durable state and the only resume point.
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

A decision question has this shape and nothing else:

```text
Decide: <the decision, 10 to 20 words>
<The problem, 2 to 3 sentences.>
Seen today: <evidence found, or "hypothetical, not seen">
- <Option, a short plain sentence> (recommended)
- <Option, a short plain sentence>
```

Search the repo and this run before recommending, so `Seen today:` is a finding.

## Forbidden

Code refuses each of these; this list only names where.

- Merge, approve or enable auto-merge without the user's word: `hooks/merge-gate.py`
- Land a ticket whose review is not VERIFIED: `todo.py land`
- Run two builders in one worktree: `todo.py dispatch` collision refusal
- Commit `.agent-local/plan/` or `.agent-local/tickets/`: `todo.py dispatch` refuses a primary that does not ignore `.agent-local`
