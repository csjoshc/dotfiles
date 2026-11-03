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
| `slice-gate-pending` | Gate review; use independent review when feasible and record inline review otherwise |
| `build-unscoped` | Resume the in-flight ticket in a subagent; run `tdd` Phase 0 before continuing |
| `mid-build-resume` | Resume the in-flight ticket in a subagent |
| `all-complete` | Apply the aggregate PR size/scope checkpoint in Build waves step 7, then take the requested endpoint: print the delivery handoff, then stop (`build`) or continue into `pr-create` (`through PR`, `through merge-ready`) |

ticket-review is optional. Do not wait on a critic report.

## Build waves

1. Confirm the source worktree is clean before the first source change. Ignore
   `.agent-local/plan/`, `.agent-local/tickets/`, and other local planning artifacts. If unrelated
   source changes exist, stop and ask.
2. **Next wave.** From the DAG, take tickets whose `Depends-On` are COMPLETE.
   Lite mode: one ticket at a time unless `Depends-On` is explicit.
   Ask mode: answer this wave's gate questions and record them before any
   subagent starts.
3. **Parallel-safety.** Group only tickets with disjoint `Files:` and low risk.
   `Risk: medium` or higher, mutation hubs, and integration gates run solo.
   Capture a before-wave source snapshot and ownership map as specified in
   `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`; retain it for retries and resume.
4. **Spawn.** Pick the runner (see Runner selection below). Either way, each
   ticket gets one subagent whose brief is the build template plus the
   ticket's absolute path. Pointers only. For frontend UI scope, the brief
   tells the subagent to invoke `ui`.
   - *Harness runner:* write one throwaway run covering this wave and its
     review; the run's phases are the wave then the reviewer.
   - *Fallback:* one `Agent` call per ticket, same turn, background. If the
     harness's subagents have no skill tool (Devin CLI `run_subagent`), the
     brief inlines the `tdd` and `verify` SKILL.md paths as read-first files
     instead of asking the subagent to invoke them.
5. **Review.** Capture the after-wave snapshot and pass both snapshots,
   ownership, and reports to the reviewer in `~/dotfiles/skills/shared/EVIDENCE_REVIEWER.md`.
   Include uncommitted and untracked source; earlier tickets' work is part of
   the before-state, not new drift. The reviewer reads builders' check logs per
   `~/dotfiles/skills/shared/LONG_RUNNING_CHECKS.md`. In a harness run the reviewer is the
   final phase; its verdict is the run's result.
6. **Gate.** ALL VERIFIED → optional ticket-scoped checkpoint commit (never
   add `.agent-local/plan/` or `.agent-local/tickets/`; never push). ANY drift or missing evidence → **HALT**.
7. **Loop.** At slice boundaries and before final completion, apply the
   [change-quality pass](../../shared/QUALITY_RUBRIC.md#change-quality-pass)
   review budget to the aggregate proposed PR, not only the latest ticket.
   Recommend coherent splits without creating branches or publishing them.
   Re-detect state.

## Runner selection

Some harnesses expose a tool that runs a model-written script of phased,
parallel subagents (Claude Code `Workflow`, oh-my-pi `workflowz`; others will
follow). Use it when present; otherwise use the fallback. The skill owns the
pipeline, the harness owns execution. Nothing below depends on one vendor.

- The run is a throwaway compiled view of the current wave: ready tickets,
  `Files:` grouping, then the reviewer phase. Regenerate it on every drive.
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

- Push without per-repo authorization, or merge, approve or enable auto-merge without the user's word in this turn
- Invent a feature when `fresh` has no description
- Auto-accept drift or missing evidence
- Recurse `/todo auto` from a subagent
- Flip `Stage:` in the parent; only the BUILD subagent writes COMPLETE
- Skip evidence review
- Bypass challenge sign-off when challenge is in use
- Commit `.agent-local/plan/` or `.agent-local/tickets/`
- Persist a harness run script as a planning artifact, or treat it as state
