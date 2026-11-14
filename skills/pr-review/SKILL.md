---
name: pr-review
description: "Reviews PRs or local changes with adversarial, independently re-checked findings, fixes in-scope issues and reports the rest. Use when reviewing a PR, asking for an adversarial review, or checking changes before pushing."
---

# pr-review

Reviews pull requests, or local changes before they are pushed, with
specialist review lenses and criteria-based checklists. Every reported issue
must pass an explicit binary checklist.

Findings are adversarial by construction: an independent subagent, on a
different model where the harness has one, re-derives each verdict and can
overrule it. A skipped re-check caps ledger confidence at MEDIUM.

PR mode posts GitHub review comments. Local mode reviews the branch diff plus
uncommitted work and reports in chat; nothing leaves the machine. For codebase
audits not tied to a change, use `cleanup`.

## Contents

- When to use
- Invocation
- Workflow summary
- Output contracts
- Mandatory companions
- Fix-first disposition
- Scope boundary
- Output rules

---

## When to Use

- Reviewing an open pull request
- Reviewing your own branch or working tree before pushing (local mode)
- Preparing code review feedback before posting
- Auditing a PR diff for bugs, standards, tests, error handling, or scope drift
- Posting inline PR comments and a summary review

Do not use for:

- Full codebase audits unrelated to a PR → use `cleanup`
- Editing ticket/spec markdown → use `ticket-review`

---

## Invocation

```bash
/pr-review <owner/repo> <pr-number>
```

If already on the PR branch, detect repo and PR automatically via `gh pr view`.

```bash
/pr-review --local [<base>]
```

Local mode: no PR, no posting. Use it when the user asks to review before
pushing, or when the current branch has no PR. Base defaults to the merge-base
with the remote default branch. Context commands are in
`references/review-operations.md` → Local mode.

### Diff pane

Review in the current session by default.
Open a diff pane only when the user explicitly requests one:

```bash
~/dotfiles/skills/shared/scripts/side-diff.sh <base>...<head>
```

For a PR that isn't checked out, run `git fetch origin <base> pull/<N>/head` and pass `origin/<base>...FETCH_HEAD`.
It picks Rex, WezTerm, tmux or iTerm2 from the environment and uses delta with navigation enabled.
With no terminal it can split, it prints the command for the user to run and exits 1.
Delta is required; install it through the repository's package setup if missing.
Done when it prints `side-pane: <where>`.
On exit 1, report the diagnostic and any fallback command printed.

---

## Workflow Summary

1. Run pre-flight checks and fetch the PR context (local mode: the git diff).
2. Gather standards from `references/review-standards.md` and repo-local policy files.
3. Run deterministic checks before LLM critique when available; long ones follow
   [LONG_RUNNING_CHECKS.md](../shared/LONG_RUNNING_CHECKS.md).
4. Launch specialist review lenses from `references/review-lenses.md`.
5. Validate, deduplicate, and sort findings into `REVIEW-FINDINGS` blocks.
6. Independent re-check: a harness subagent with a different chat model (at
   minimum fresh context with no view of this transcript) re-derives each
   verdict and verifies proof targets; `OVERRULE` findings drop to
   `DISMISSED` with the reason, a skipped re-check caps confidence at MEDIUM
   (workflow in `references/review-operations.md`).
7. Preserve and verify original proof before fixes; disposition and fix findings.
   When blocking findings were fixed, re-review only the delta, in at most three
   rounds (see Converge).
8. Assemble the final findings, dispositions, gates and ledger; validate the
   transcript with `reviews/validate.py --repo <root>` (`--local` in local mode).
   Exit 0 is required before reporting or posting.
9. PR mode: post the remaining unresolved comments and a summary using
   `references/review-operations.md`. Local mode: print unresolved findings in chat
   as `file:line` with the suggested fix, and post nothing.

Do not expand the full lens definitions or posting templates here. Load the
companions below.

---

## Output Contracts

Every `/pr-review` session emits, in order:

1. One or more `REVIEW-FINDINGS` fenced blocks (schema in
   [`~/dotfiles/skills/reviews/SCHEMAS.md`](../reviews/SCHEMAS.md)).
2. `REVIEW-GATE: phase-1 → report. Criteria: [...]. Proceeding: yes.`
3. `REVIEW-LEDGER` JSON summarizing counts and confidence, per [SCHEMAS.md](../reviews/SCHEMAS.md#review-ledger).
4. `REVIEW-GATE: report → post. Criteria: [validator exit 0: met]. Proceeding: yes.`
   Local mode omits this gate.

These blocks are the machine contract: they belong in the validated transcript
file, not in chat prose. In local mode the chat report stays lean - findings
with evidence, disposition, and the validator boolean; the transcript
(`.agent-local/reviews/<slug>-r<round>.md`, one per round) carries the blocks.
The blocks reappear readable only when something posts.

Validate before reporting: run `python3 ~/dotfiles/skills/reviews/validate.py --transcript <draft>`
(add `--local` in local mode, and `--prior <previous round's transcript>` from round 2);
exit 0 required before posting or reporting.

Transcript-carrying rules (unchanged): every finding carries `source`
(`tool-flagged` for pre-flight results) and `checklist_score: N/M`; structural
findings require a `proof:` field - a path in the reviewed repo, a failing
test, or a CI link, verified for on-disk existence by the validator when
`--repo` is passed. The proof rule fires on `severity: CRITICAL` (any
category), `category: Architectural Drift`, or `category: Layer` at
`HIGH`/`CRITICAL`. `category` is exactly one of Bug | Error Handling |
Standards | Test Gap | Scope | Layer | Redundancy | Modularity |
Architectural Drift. `line` is the new-file line number, not the diff-text
position.

Fixed phase sequence is documented in
[`~/dotfiles/skills/reviews/RUNBOOK.md`](../reviews/RUNBOOK.md).

---

## Review Lenses (supplemental)

Use alongside the specialist lenses in `references/review-lenses.md`. Apply only when relevant to the diff.

Operate as `Mode: Reviewer`: hunt **EO&D** (errors, omissions, discrepancies) from the diff and on-disk artifacts — not from author narrative or checkbox status. Same vocabulary as `shared/EVIDENCE_REVIEWER.md`.

<!-- pattern: common-rationalizations -->
### Common Rationalizations

| Rationalization | Reality |
|---|---|
| "The diff is small, low risk" | Small diffs hide load-bearing assumptions. Read what surrounds the change. |
| "Author said it was tested" | Verify the test exists and exercises the new path. Trust but check. |
| "Style is fine, ship it" | Convention drift compounds. Flag it now or refactor later. |
| "Performance is premature optimization" | If the diff adds an N+1 or sync I/O on a hot path, flag it. |

<!-- pattern: trusted-untrusted-boundary -->
### Trusted vs untrusted boundaries (security lens)

When reviewing diffs that handle external input (HTTP body, query strings, file uploads, third-party API responses, log lines), check that the code marks the trust boundary explicitly. Suspect any code that:

- Concatenates untrusted strings into SQL, shell, or path operations
- Logs untrusted data without escaping (log injection)
- Reflects untrusted data into HTML/templates without contextual escaping
- Trusts a field's "type" without runtime validation

Flag the boundary in the review with a fence marker:

```
┌─ UNTRUSTED INPUT — sanitize before use ─┐
req.body.user_id  →  used in `WHERE id = ${user_id}`
└─────────────────────────────────────────┘
```

---

## Mandatory Companions

| File                                                       | Role                                                                    | Load when        |
| ---------------------------------------------------------- | ----------------------------------------------------------------------- | ---------------- |
| [`references/review-lenses.md`](references/review-lenses.md)         | Specialist agents, checklists, validation, output format                | Every invocation |
| [`references/review-standards.md`](references/review-standards.md)   | Standards cited by the standards compliance lens                        | Every invocation |
| [`references/review-operations.md`](references/review-operations.md) | Pre-flight, commands, posting flow, platform-context handling, traceability execution | Every invocation |
| [`../reviews/SCHEMAS.md`](../reviews/SCHEMAS.md)                   | Fenced-block schemas + source-tag rules                                 | Every invocation |
| [`../reviews/RUNBOOK.md`](../reviews/RUNBOOK.md)                   | Fixed phase sequence shared with cleanup                                | Every invocation |
| [`../reviews/validate.py`](../reviews/validate.py)                 | Pre-post validator (stdlib-only)                                        | Before posting   |
| [`../reviews/arch-violations/`](../reviews/arch-violations/)       | Architectural-violation catalog (11 files; index in README.md)          | Lens 6 runs      |
| [`~/dotfiles/skills/shared/QUALITY_RUBRIC.md`](../shared/QUALITY_RUBRIC.md) | Supplementary rubric (M1–M12, Tiers A–I, anti-patterns)                 | Supplementary    |
| [`~/dotfiles/skills/shared/TEST_ANTI_PATTERNS.md`](../shared/TEST_ANTI_PATTERNS.md) | Supplementary test anti-pattern catalog                            | Supplementary    |
| [`~/dotfiles/skills/shared/SKILL_NOISE_TERMS.md`](../shared/SKILL_NOISE_TERMS.md) | Skill-internal terms that must not appear in committed artifacts — flag as `scope-leak` | When reviewing comments, CI YAML, Makefile, PR body |

---

## Fix-first disposition

Fix findings within the authorized task; report unresolved findings with evidence.

Give each validated finding a disposition before assembling the final ledger:

- **FIX:** fix an evidence-backed defect introduced or worsened by the change,
  including the behavior correction, tests and consumer updates required by its
  contract. Use `pr-fix` safety rules and record the finding and fix evidence
  in `REVIEW-FIXED`. Make ordinary implementation choices without asking.
- **ESCALATE:** report an unresolved consequential intent or boundary decision,
  unsafe or unavailable verification, or a failure that cannot be resolved with
  available evidence. An unfixed change defect remains open and blocking when
  its impact warrants it. COMMENT is the delivery mechanism for open findings,
  not a separate reason to stop fixing.
- **DEFER:** report pre-existing debt that the change neither worsens nor needs
  to address. Set `status: DEFERRED`; name a local follow-up when warranted.
  Do not defer defects introduced by the change or post debt as a PR comment.

Mode rules:

- **Writable branch:** apply FIX findings in an isolated worktree. Commit locally
  when authorized by the task; respect any explicit no-commit instruction.
  Push the fixes to the PR branch. Report fixes and unresolved findings.
- **PR branch not writable:** report unresolved in-scope findings and identify
  which would otherwise be fixed; keep deferred debt separate.

### Converge in at most three rounds

An agent reviewer and an agent fixer can keep each other busy indefinitely, and
late rounds mostly re-find old code. A round is one review pass plus the fixes it
triggers; review stops at readiness or after round 3, whichever comes first.

- **Round 1** reviews the whole change. Rounds 2 and 3 review only the delta since
  the previous round's `reviewed_sha`, plus direct consumers of symbols it changed.
- **Fresh eyes.** Rounds 2 and 3 run in a fresh-context subagent (a different model
  where the harness has one) that gets the change's intent, the delta and the prior
  findings table, never this session's reasoning or fix narrative. Without
  subagents, stop and hand those inputs to a new session.
- **No repeats.** A finding raised in an earlier round, in any status, or a thread
  the author resolved with a reason, is not raised again. A fix that failed is a
  new finding on the fix's own lines.
- **Old code stays out.** Rounds 2 and 3 report nothing on code unchanged since the
  previous round, except a CRITICAL defect, reported once per series. Older debt
  is `cleanup`'s.
- **Flag the class.** A finding names the defect class and lists every instance in
  the change in `instances`, so one fix covers them all.
- **Only blocking findings start a round.** Every validated finding sets `blocking`
  (the validator requires it). Fix cheap non-blocking findings in the same pass;
  never review again for them.
- **Cap.** The ledger records `round` and `reviewed_sha`; the validator rejects
  round 4, and with `--prior` a round that does not follow the previous one. If
  blocking findings remain after round 3, ESCALATE them and ask the author to step
  back and reconsider the approach instead of patching again.

Round mechanics (recovering the round, computing the delta, the subagent's
inputs) are in `references/review-operations.md` → Re-review rounds. A rerun
after round 3 reports the open findings and the step-back request; it starts a
new series at round 1 only when the user says the approach was reworked, and
earlier findings still count as raised. Rerunning checks after a fix is not a round.

Resolve merge conflicts in the feature worktree using both sides' intent; verify
the resolution, which the next round reviews as part of its delta. Escalate
conflicts only when intent or a consequential boundary remains unclear.
Stop early at an unresolved decision or external prerequisite, unsafe
verification, stalled progress, or budget exhaustion; a harness budget is a
ceiling, not a target. A goal the user asks the harness to keep may persist the
readiness objective; it grants no extra authority or rounds.
Report evidence, remaining work and the next action.
Reuse valid checks; do not run `cleanup` after a fix.

Local readiness requires no unresolved blocking findings or conflicts, required
local checks on the final revision, and an inspected final diff including required
migrations. PR merge readiness additionally requires the current remote revision,
applicable CI and human-review gates, and any required review-budget exception.
Report unrelated pre-existing failures separately. If local fixes are not yet
on the remote, report local readiness only. Never merge, approve, or enable auto-merge without
the user's explicit `merge #N` instruction in that turn.

## Verdict

Report whether unresolved findings block merging. Request changes only for a
blocking finding. Do not approve a PR unless the user says `merge #N` in that turn.

Review red or pending CI and report its state; required CI gates still apply to merge readiness.

## Scope Boundary

| In scope                           | Out of scope                             |
| ---------------------------------- | ---------------------------------------- |
| PR diff review                     | Full repo health audit                   |
| GitHub inline comments             | Ticket editing                           |
| Code-review findings with evidence | Generic “LGTM” approval without evidence |

---

## Output Rules

- Every finding must cite concrete evidence from changed code.
- Every finding must pass its lens checklist threshold.
- Findings are ordered by severity/category after deduplication.
- Post at most 3 non-blocking findings per round, highest severity first; count
  the rest in the summary.
- The summary opens with the open counts across all rounds, the new ones, and the
  round: `2 blocking (1 new), 1 non-blocking - round 2/3 at 4d06a86`; round 1 drops
  the `(N new)`. With nothing open it says `0 blocking - nothing to fix - round 1/3
  at 4d06a86`; the round marker always stays, since the next round reads it back.
- Posted comments carry no agent or model signature.

## Close the loop

After the ledger, if any finding was mechanical (a fixed pattern, banned
API, import shape, or file location a check could catch) or repeats a
standard review keeps enforcing by hand, add one line: `Suggest /retro to
turn these into a check or standard so they are not reviewed by hand
again.` The goal is to never write the same comment twice. Never run
`/retro` yourself.
