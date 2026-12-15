---
name: pr-review
description: "Reviews PRs or local changes with adversarial, independently re-checked findings; read-only unless fixes, a push or posting are asked for. Use when reviewing a PR, asking for an adversarial review, or checking changes before pushing."
---

# pr-review

Apply the specialist checklists to every finding; an independent subagent (another model when available) rechecks each verdict and can overturn it.
Skipping that check caps confidence at MEDIUM.

Remote PR review is read-only by default: report in chat and post nothing.
Local mode reviews the branch and uncommitted changes in chat.
Use `cleanup` for codebase audits and `ticket-review` for tickets or specs.

---

## Invocation

```bash
/pr-review <owner/repo> <pr-number>
/pr-review --local [<base>]
```

On the PR branch, detect repo and PR with `gh pr view`.
Local mode never posts and defaults to the merge base with the remote default branch.
Fixing, pushing and posting are separate opt-ins the user grants in the request (`fix it`, `push it`, `post it`); none implies the others.
Without them, nothing is edited, pushed or posted; draft the feedback for the user to post.
`pr-create` self-review grants none of them.
Review in the current session; open a diff pane only when the user asks for one
([references/diff-pane.md](references/diff-pane.md)).

---

## Workflow

The fixed phase order is [reviews/RUNBOOK.md](../reviews/RUNBOOK.md); the commands
are in [references/review-operations.md](references/review-operations.md).

1. Fetch context, including the tracked-but-ignored check; gather standards and
   run the deterministic checks.
2. Launch the specialist lenses; validate and deduplicate.
3. Re-check each verdict independently, preserve proof, and apply dispositions.
4. Validate the transcript; post only when posting was asked for, otherwise report in chat.


---

## Output Contracts

Every session emits, in order: one or more `REVIEW-FINDINGS` blocks, then
`REVIEW-GATE: phase-1 → report`, then `REVIEW-LEDGER` (schemas in
[SCHEMAS.md](../reviews/SCHEMAS.md)).
`REVIEW-GATE: report → post` follows only when posting was asked for.

The blocks belong in the validated transcript (`.agent-local/reviews/<slug>-r<round>.md`,
one per round), not in chat. Local chat stays lean: findings, evidence,
disposition, validator boolean.

Validate with the single recipe in
[references/review-operations.md](references/review-operations.md#pre-post-validation):
`--skill pr-review --repo <root>`, plus `--local` whenever nothing will be posted (a local diff or a read-only remote review) and
`--prior <previous round's transcript>` from round two. Exit 0 is required before
posting or reporting.

`line` is the new-file line number, not the diff-text position.

---

## Mandatory Companions

| File                                                       | Role                                                                    | Load when        |
| ---------------------------------------------------------- | ----------------------------------------------------------------------- | ---------------- |
| [`references/review-lenses.md`](references/review-lenses.md)         | Specialist agents, checklists, validation, output format                | Every invocation |
| [`references/review-standards.md`](references/review-standards.md)   | Standards cited by the standards compliance lens                        | Every invocation |
| [`references/review-operations.md`](references/review-operations.md) | Pre-flight, commands, local mode, re-review rounds, validation, posting | Every invocation |
| [`../reviews/SCHEMAS.md`](../reviews/SCHEMAS.md)                   | Fenced-block schemas + source-tag rules                                 | Every invocation |
| [`../reviews/RUNBOOK.md`](../reviews/RUNBOOK.md)                   | Fixed phase sequence shared with cleanup                                | Every invocation |
| [`../reviews/validate.py`](../reviews/validate.py)                 | Pre-post validator (stdlib-only)                                        | Before posting   |
| [`../reviews/arch-violations/`](../reviews/arch-violations/)       | Architectural-violation catalog (11 files; index in README.md)          | Lens 6 runs      |
| [`~/dotfiles/skills/shared/QUALITY_RUBRIC.md`](../shared/QUALITY_RUBRIC.md) | Supplementary rubric (M1–M12, Tiers A–I)                         | Supplementary    |
| [`~/dotfiles/skills/shared/TEST_ANTI_PATTERNS.md`](../shared/TEST_ANTI_PATTERNS.md) | Supplementary test anti-pattern catalog                    | Supplementary    |
| [`~/dotfiles/skills/shared/SKILL_NOISE_TERMS.md`](../shared/SKILL_NOISE_TERMS.md) | Skill-internal terms that must not appear in committed artifacts — flag as `scope-leak` | When reviewing comments, CI YAML, Makefile, PR body |

---

## Disposition

Fix only when fixing was asked for; otherwise report findings with evidence.

Give each validated finding a disposition before assembling the final ledger:

- **FIX:** fix an evidence-backed defect the change introduced or worsened, with the
  behavior correction, tests and consumer updates its contract requires. Use `pr-fix`
  safety rules; record it in `REVIEW-FIXED`. Make ordinary implementation choices without asking.
- **ESCALATE:** report an unresolved consequential intent or boundary decision, unsafe
  or unavailable verification, or a failure unresolvable with available evidence.
  Escalate when intent or a boundary remains unclear. An
  unfixed change defect stays open and blocking when its impact warrants it; COMMENT
  delivers an open finding, it is not a reason to stop fixing when asked.
- **DEFER:** report pre-existing debt the change neither worsens nor needs to address,
  as `status: DEFERRED`, with a local follow-up when warranted. Never defer a defect the
  change introduced, and never post debt as a PR comment.

Mode rules:

- **Writable branch, fixes asked for:** apply FIX findings in an isolated worktree; commit and push only when asked for. Report fixes and unresolved findings.
- **PR branch not writable:** report unresolved in-scope findings and which would
  otherwise be fixed; keep deferred debt separate.

### Converge in at most three rounds

A round is a review pass plus its fixes; review stops at readiness or round 3.

- **Round 1** reviews the whole change; rounds 2 and 3 review only the delta since
  the previous round's `reviewed_sha`, plus direct consumers of symbols it changed.
- **Fresh eyes.** Rounds 2 and 3 run in a fresh-context subagent (a different model
  where available) with the intent, delta and prior findings table, never this
  session's reasoning or fix narrative; without subagents, hand those inputs to a new session.
- **No repeats.** Never re-raise a finding from an earlier round in any status, or
  a thread the author resolved with a reason. A failed fix is a new finding on the fix.
- **Old code stays out.** Rounds 2 and 3 report nothing on code unchanged since the
  previous round, except a CRITICAL defect, once per series. Older debt is `cleanup`'s.
- **Flag the class.** A finding names its defect class and lists every instance in
  the change in `instances`, so one fix covers them all.
- **Only blocking findings start a round.** Every validated finding sets `blocking`;
  when asked, fix cheap non-blocking findings in the same pass and never review again for them.
- **Cap.** The ledger records `round` and `reviewed_sha`; the validator rejects round
  4 and, with `--prior`, a round that does not follow the previous one. Blocking
  findings remaining after round 3 are ESCALATEd with a request to rethink the approach.

Round mechanics (recovering the round, the delta, the subagent's inputs) are in
[references/review-operations.md](references/review-operations.md#re-review-rounds).
A rerun after round 3 reports the open findings and the step-back request; it starts
a new series at round 1 only when the user says the approach was reworked, and
earlier findings still count as raised. Rerunning checks after a fix is not a round.

Resolve merge conflicts in the feature worktree using both sides' intent; the next
round reviews the resolution.
Stop early at an unresolved decision or external prerequisite, unsafe verification,
stalled progress or budget exhaustion; a harness budget is a ceiling, not a target.
Report evidence, remaining work and the next action, reusing valid checks; do not run `cleanup` after a fix.

Local readiness: no unresolved blocking findings or conflicts, required checks green on the final revision, final diff (incl. migrations) inspected.
PR merge readiness also needs the current remote revision, applicable CI/human gates and any review-budget exception.
Report unrelated pre-existing failures separately; unpushed fixes mean local readiness only.
Never merge, approve or auto-merge without the user's `merge #N` in that turn.

## Verdict

Report whether unresolved findings block merging. Request changes only for a
blocking finding. Do not approve a PR unless the user says `merge #N` in that turn.
Review red or pending CI and report its state; required CI gates still apply to merge readiness.

## Output Rules

- Every finding cites concrete evidence from changed code and passes its lens threshold.
- Findings are ordered by severity/category after deduplication; post at most 3
  non-blocking findings per round, highest severity first, and count the rest in the summary.
- The summary opens with open counts across all rounds and the round:
  `2 blocking (1 new), 1 non-blocking - round 2/3 at 4d06a86`; round 1 drops the
  `(N new)`, and with nothing open it reads `0 blocking - nothing to fix - round 1/3
  at 4d06a86`. The round marker always stays, since the next round reads it back.
- Posted comments carry no agent or model signature.

## Close the loop

After the ledger, if a finding was mechanical or repeats a hand-enforced standard, add: `Suggest /retro to turn these into a check or standard so they are not reviewed by hand again.`
Never run `/retro` yourself.
