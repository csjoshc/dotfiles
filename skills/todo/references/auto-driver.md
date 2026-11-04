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
| `phase-0-done` / `prd-done-no-dag` / `dag-done-no-audits` | Continue challenge |
| `audit findings` | Fix or **HALT** with the finding |
| `dag-done` | Invoke spec |
| `lite-ready` / `ready-for-build` / `partial-build` | Build waves |
| `slice-gate-pending` | Gate review; use independent review when feasible and record inline review otherwise. With the plan's last gate, first apply the aggregate PR size/scope checkpoint in Build waves step 7, then start the aggregate review (`pr-create` Phase 0.3, read-only) alongside the gate; its findings block per that phase's follow-up rule |
| `build-unscoped` | Resume the in-flight ticket in a subagent; run `tdd` Phase 0 before continuing |
| `mid-build-resume` | Resume the in-flight ticket in a subagent |
| `all-complete` | Apply the aggregate PR size/scope checkpoint in Build waves step 7 unless the last gate already did, then take the requested endpoint: print the delivery handoff, then stop (`build`) or continue into `pr-create` (`through PR`, `through merge-ready`) |

ticket-review is optional. Do not wait on a critic report.

## Build waves

1. Confirm the source worktree is clean before the first source change. Ignore
   `.agent-local/plan/`, `.agent-local/tickets/`, and other local planning artifacts. If unrelated
   source changes exist, stop and ask. If the plan has a `Lands: alone` ticket
   or a PR endpoint, ask once whether its branches may be pushed and opened as
   PRs as their gates pass; the answer holds for the whole drive. Keep driving
   meanwhile; until a yes, push nothing.
2. **Next wave.** From the DAG, take tickets whose `Depends-On` are COMPLETE.
   Lite mode: one ticket at a time unless `Depends-On` is explicit.
   Ask mode: answer this wave's gate questions and record them before any
   subagent starts ([ask-mode.md](ask-mode.md)).
3. **Parallel-safety.** Group only tickets with disjoint `Files:` and low risk.
   When tickets overlap only through a test file, make them disjoint per the
   [ticket template](../../spec/references/ticket-template.md) test-file rule,
   moving existing tests there and rerunning their suite before the snapshot;
   the move is part of the before-state, not a commit.
   `Risk: medium` or higher, mutation hubs, and integration gates run solo.
   Capture a before-wave source snapshot and ownership map as specified in
   `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`; retain it for retries and resume.
4. **Spawn.** Pick the runner (see Runner selection below). Either way, each
   ticket gets one subagent whose brief is the build template plus the
   ticket's absolute path. Pointers only. For frontend UI scope, the brief
   tells the subagent to invoke `ui`. As the wave starts, post its ticket ids,
   an ETA as a clock time (from `longrun.sh` history, else the tickets' Verify
   duration comments), and what will wake you.
   - *Harness runner:* write one throwaway run covering this wave and its
     review; the run's phases are the wave, a parallel wave's suite run
     (step 5), then the reviewer.
   - *Fallback:* one `Agent` call per ticket, same turn, background. If the
     harness's subagents have no skill tool (Devin CLI `run_subagent`), the
     brief inlines the `tdd` and `verify` SKILL.md paths as read-first files
     instead of asking the subagent to invoke them.
5. **Review.** Capture the after-wave snapshot and pass both snapshots,
   ownership, and reports to the reviewer in `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`.
   Include uncommitted and untracked source; earlier tickets' work is part of
   the before-state, not new drift. After a parallel wave, first run the union
   of its tickets' covering suites once through `longrun.sh`, so its `state=`
   matches the after-wave tree, and pass that log too; builders still run
   their own checks for red and green. The reviewer reuses that log, or a solo
   wave's builder logs, per its step 2; the parent never re-runs a suite on
   the same `state=`. In a harness run the reviewer is the final phase; its
   verdict is the run's result.
6. **Land.** ALL VERIFIED → for each ticket, unless the user said not to commit
   (big mode changes this step and steps 1 and 7: [big-mode.md](big-mode.md)):
   - `Lands: alone` (`~/dotfiles/skills/shared/TICKET_CONTRACT.md`): commit it
     on the feature branch, cherry-pick that commit onto its own branch off
     `origin/<default>` in a new worktree, and rerun its Verify there. If
     step 1 allowed it, open its PR with `pr-create`. A cherry-pick conflict
     or a Verify failure there is a halt.
   - Otherwise: a checkpoint commit on the feature branch.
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
   Re-detect state.

## Runner selection

Some harnesses expose a tool that runs a model-written script of phased,
parallel subagents (Claude Code `Workflow`, oh-my-pi `workflowz`; others will
follow). Use it when present; otherwise use the fallback. The skill owns the
pipeline, the harness owns execution. Nothing below depends on one vendor.

- The run is a throwaway compiled view of the current wave: ready tickets,
  `Files:` grouping, then the phases after the wave in Build waves step 4. Regenerate it on every drive.
  Never write it under `.agent-local/plan/` or `.agent-local/tickets/`; the tickets are the only
  durable state and the only resume point.
- Phase prompts are the briefs in execution-templates.md with the ticket path
  as the argument. No ticket bodies inside the script. Where the runner types
  its subagents by role, name a write-capable role for build agents; a
  read-only role gets the reviewer only.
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
- BUILD subagent still `Stage: BUILD` after one retry
- Evidence reviewer: DRIFT-DETECTED or EVIDENCE-INSUFFICIENT
- User stop condition or ticket cap
- ≥3 consecutive tool failures without progress
- Operator interrupt

## Halt output

```markdown
# /todo halted

**Reason:** <pipeline-complete | needs-input | build-blocker | drift-detected |
evidence-insufficient | user-condition-met | ticket-cap-hit | error-budget |
operator-interrupt>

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
- Flip `Stage:` in the parent; only the BUILD subagent writes COMPLETE
- Skip evidence review
- Bypass challenge sign-off when challenge is in use
- Commit `.agent-local/plan/` or `.agent-local/tickets/`
- Persist a harness run script as a planning artifact, or treat it as state
