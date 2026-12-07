# review-operations

Operational workflow for `pr-review`: pre-flight gates, deterministic checks, standards gathering, traceability execution, GitHub posting.

## Contents

- Pre-flight checks
- Local mode
- Re-review rounds
- Diff sizing gate
- Plan-present pre-flight
- Standards gathering
- Deterministic checks
- Platform context
- PR summary
- Traceability execution
- Pre-post validation
- Posting review comments
- No-issue path
- Attribution rule

---

## Pre-Flight Checks

Gather PR context first:

```bash
gh pr view <PR> --json title,body,state,isDraft,author,baseRefName,headRefName,comments
gh pr diff <PR>
```

On a stacked PR the reviewed diff is the PR's own base to head.
`gh pr diff <PR>` already is that diff; a worktree `git diff origin/main...HEAD` is the whole stack below it, so every lower layer shows up as if this PR wrote it.
Check `baseRefName` and diff from or to that head (`git diff <lower head>..HEAD`).
A finding on a lower layer belongs on that PR, not this one.

Skip review if:

- PR closed or merged
- PR a draft, unless the user named it
- PR trivial (dependency bump, generated update, single typo)
- Round 3 done and the user has not said the approach was reworked: report the open findings and the step-back request instead (SKILL.md → Converge)

An earlier review summary on the PR makes this run the next round, not a fresh review (Re-review rounds).

Red or pending CI is no reason to skip.

A PR description too weak to explain intent, edge cases and integration points: request clarification before continuing.

Tracked-but-ignored check (`source: tool-flagged`, severity HIGH for any hit).
Planning dirs (`.agent-local/plan/`, `.agent-local/tickets/`, `.agent-local/handoff/`) and gitignored paths never belong in a PR diff:

```bash
gh pr view <PR> --json files -q '.files[].path' \
  | rg '^\.agent-local/(plan|tickets|handoff)/'
gh pr view <PR> --json files -q '.files[].path' \
  | git check-ignore --no-index --stdin
```

Local diff: feed the changed paths (`git diff --name-only <base>...`) into the same two commands.

---

## Local Mode

Reviews committed and uncommitted work on the current branch before push.
No `gh` calls, no posting.

```bash
git fetch -q origin
base=${BASE:-$(git merge-base HEAD "origin/$(git remote show origin | sed -n 's/.*HEAD branch: //p')")}
git log --oneline "$base"..HEAD   # intent, in place of a PR body
git diff "$base"                  # committed + staged + unstaged
git ls-files --others --exclude-standard   # untracked files are part of the change
```

- Commit messages stand in for the PR body; if they don't explain intent, ask before reviewing.
- PR skip rules (closed, draft) don't apply; the round cap does.
- Run the tracked-but-ignored check on `git diff --name-only "$base"` plus the untracked list.
- Plan lookup uses only the local plan step.

Quiet reporting: write the assembled transcript (findings, gates, ledger) to `.agent-local/reviews/<slug>-r<round>.md` and validate it there (`python3 ~/dotfiles/skills/reviews/validate.py --transcript <file> --skill pr-review --local --repo <root>`, plus `--prior <previous round's transcript>` from round 2).
Chat stays lean: findings with evidence, FIX/COMMENT disposition, test or gate results, the one-line validator boolean.
Chat never reprints the fenced blocks; the transcript is the artifact a later posting step validates again.

Independent re-check before disposition: when the harness can spawn a subagent with a different chat model (or at minimum a fresh context with no access to this transcript), hand it only the diff and the `REVIEW-FINDINGS` blocks; it re-derives each lens checklist verdict and verifies every proof target itself.
It returns one line per finding: `CONFIRM` or `OVERRULE <one-line reason>`.
An `OVERRULE` finding drops to `DISMISSED` with the reason recorded, unless new evidence is produced.
The subagent must not see this session's conclusions: it is the unanchored second opinion `validate.py` cannot be (the validator checks shape, the re-check checks substance).
Model order: local first (`seaglass-alpha-free`), one attempt per model, then the next model once if that attempt fails.
Never serially retry the cloud-first chain.
Skip only when the harness has no subagent mechanism or those attempts are exhausted; record `"recheck": "skipped"` on each finding, which caps ledger confidence at MEDIUM.
- Validate with `--local`, end at `REVIEW-GATE: phase-1 → report`, print findings in chat.
- If the user then opens a PR, rerun in PR mode; never post the local transcript.

---

## Re-review Rounds

Rules: SKILL.md → Converge.
This section is the mechanics.

**Recover the round.** Two records, take the higher: a review summary on the PR opening with `... - round N/3 at <sha>`, and the ledger of the highest `.agent-local/reviews/<slug>-r<N>.md` (`round`, `reviewed_sha`); a round whose findings were all fixed locally posts nothing, so only the transcript has it.
This run is round N+1 and diffs from that sha.
No record: round 1, but review threads already on the PR still count as raised.
Round 4 does not exist: report the open findings and the step-back request instead.

```bash
gh pr view <PR> --json comments,reviews \
  -q '[.comments[].body, .reviews[].body] | map(select(test("round [0-9]/3 at")))'
```

**Compute the delta.** Fetch first; `reviewed_sha` is the head the previous round reviewed.
No base merge since: the delta is `git diff <reviewed_sha> HEAD`.
After a base merge that plain diff also carries the base's own changes, so compare the PR's diff then and now, file by file.
A file that left the PR's diff is a conflict resolution that took the base's side; check it did not drop the PR's intent:

```bash
# bash or zsh (process substitution)
git fetch -q origin
old_mb=$(git merge-base <reviewed_sha> origin/<base>); new_mb=$(git merge-base HEAD origin/<base>)
pr_diff() { git diff -U0 "$1" "$2" -- "$3" | sed '/^@@/d; /^index /d'; }  # no context or offsets
{ git diff --name-only "$old_mb" <reviewed_sha>; git diff --name-only "$new_mb" HEAD; } | sort -u |
while IFS= read -r f; do
  cmp -s <(pr_diff "$old_mb" <reviewed_sha> "$f") <(pr_diff "$new_mb" HEAD "$f") || printf '%s\n' "$f"
done
```

Review each listed file by comparing `git diff $old_mb <reviewed_sha> -- <file>` with `git diff $new_mb HEAD -- <file>`.
Local mode diffs the working tree (`git diff <reviewed_sha>`) and adds untracked files.
`reviewed_sha` gone (rebase or force-push): use `git range-diff <old_base>..<reviewed_sha> <base>..HEAD`, review only the changed patches, say so in the summary.

**Hand off to the round subagent.** Give it, and nothing else from this session: the PR intent (body or commit messages), the delta, the repo standards, and the prior findings as a table of `id`, `file`, `line`, `category`, `status` and one-line evidence, with posted threads' resolutions.
Ask for findings on the delta and its direct consumers only, none repeating a prior row.
Its blocking findings get the independent re-check; non-blocking ones do not.
A round subagent that cannot spawn the re-check records `"recheck": "skipped"` on them, capping confidence at MEDIUM.

**Record the round.** The ledger's `round` and `reviewed_sha` feed the next round.
`reviewed_sha` is `HEAD` when the round starts, before its own fixes; commit the fixes before the next round, or its delta also carries everything still uncommitted.
From round 2, validate with `--prior <previous transcript>`: it rejects a round that is not the previous round plus one, or that reviewed the same head.
A new series starts at round 1 without `--prior`.

---

## Diff Sizing Gate

Apply the review-budget and diff-coverage guidance in the [change-quality pass](../../shared/CHANGE_QUALITY_PASS.md) before deep review.
Standalone local reviews too; reuse a current preflight from `pr-create` rather than repeating it.

---

## Plan-Present Pre-Flight

Before launching lenses, find out whether a linked plan/PRD artifact exists.
It drives the ledger's `plan_present` field and the Architectural-Drift lens.

Look in this order; stop on first match:

1. **PR body**: a link matching `*/PRD.md`, `*.agent-local/tickets/*`, `*PLAN.md`, or text containing `ARCHITECTURE-DECISIONS` / `challenge`.
2. **Linked tickets**: a linked issue whose body has an `ARCHITECTURE-DECISIONS` fenced block.
3. **Local plan**: `.agent-local/tickets/PRD.md`, `.agent-local/plan/**/PRD.md`, `.agent-local/plan/**/task-sequence.md` or `.agent-local/plan/**/ledger.md` (a plan folder may hold only its decision ledger) in the reviewer's local checkout.
   Planning dirs are never committed, so never look for them on the PR branch; a planning file in the PR diff is itself a finding (pre-flight).

```bash
gh pr view <PR> --json body,closingIssues
gh pr view <PR> --json files | jq -r '.files[].path' | rg -i 'prd|plan|ticket'
```

Plan found:

- Fetch its `ARCHITECTURE-DECISIONS` block (if present).
- Give it to all lenses as context, Architectural-Drift especially.
- Set `plan_present: true` in the ledger.

No plan:

- Set `plan_present: false` in the ledger.
- Cap ledger `confidence` at MEDIUM; the validator rejects `HIGH` with `plan_present: false`.
- Add one line to the final summary: *"No plan artifact was linked. Architectural-drift findings omitted; rerun with a linked PRD for a full architectural review."*
- The Architectural-Drift lens emits findings only on code evidence that needs no plan (an obviously broken layer import); otherwise it skips and logs a dismissal.

---

## Standards Gathering

1. Load `review-standards.md`.
2. Load repo-local standards files at root and under directories containing modified files:
   - `CLAUDE.md`
   - `.cursorrules`
   - `AGENTS.md`
   - `copilot-instructions.md`
3. Merge into one standards context for the standards lens.

Repo-local standards override generic skill guidance.

---

## Deterministic Checks

Before LLM critique, when available:

- Build or typecheck if the repo supports it
- Relevant unit tests for touched areas
- Lint/static checks already in project scripts
- `layer-boundary-critic` if imports changed
- Any claim-verification artifact the repo uses

Never invent commands the repo does not use; prefer project-native ones.

---

## Platform Context

PR touches platform-specific code (custom type systems, platform-specific server APIs, in-house test harnesses): load the matching platform-context skill or MCP server if installed (a `<platform>-pr-context` skill) before review.
Use it to validate API semantics, type signatures and platform conventions; generic knowledge does not cover platform behavior.

---

## PR Summary

Before launching lenses, a compact summary:

- What changed and why
- Files modified, with add/modify/delete status
- Risk areas: auth, data layer, API surface, UI, config
- Linked tickets or acceptance criteria if available

---

## Traceability Execution

The spec-traceability lens builds a matrix like:

| AC   | Hunk(s)                  | Evidence              | Status      |
| ---- | ------------------------ | --------------------- | ----------- |
| AC-1 | `src/ui/Toast.tsx:42-58` | Screenshot in PR body | MAPPED      |
| AC-2 | —                        | none                  | MISSING     |
| —    | `src/utils/dateFmt.ts`   | no AC reference       | SCOPE CREEP |

Check for:

- Hunks with no AC
- ACs with no hunk
- Layer BLOCK findings
- Unverified claims
- Out-of-scope file edits

---

## Pre-Post Validation

Before any `gh api` call, run the independent re-check (Local Mode) on the findings that survived validation, assemble the review output (findings, ledger, gate lines) into one draft file, and run:

```bash
python3 ~/dotfiles/skills/reviews/validate.py --transcript <draft>.md --skill pr-review --repo <repo-root>
```

Local mode adds `--local`, which drops the `report → post` gate requirement.

Exit code `0` is required.
On failure:

- `required_blocks_present`: add the missing `REVIEW-FINDINGS` or `REVIEW-LEDGER` block.
- `gate_lines_present`: emit the missing `REVIEW-GATE` line.
- `structural_findings_have_proof`: add a `proof:` field (reproducible command, failing test, or CI link) or downgrade severity.
  Triggered by `severity: CRITICAL` (any category), or `category: Layer` with `severity: HIGH` or `CRITICAL`.
  (`category: Architectural Drift` has its own stricter rule, `architectural_drift_has_plan_reference`.)
- `findings_shape` / `ledger_shape`: fix the JSON body or field per [SCHEMAS.md](../../reviews/SCHEMAS.md).
- `ledger_counts_match_findings`: recompute the ledger counts mechanically from the findings block(s).

Only after the validator prints `All checks passed` may posting proceed.
Emit:

```
REVIEW-GATE: report → post. Criteria: [validator exit 0: met]. Proceeding: yes.
```

---

## Posting Review Comments

Each unresolved issue selected for posting gets an inline PR comment, with no agent or model signature.
Anchor each comment to the nearest in-diff line; carry off-diff detail in the summary comment.
Do not spend a posting attempt probing an out-of-diff anchor (GitHub 422s it).

Inline comment example:

```bash
gh api repos/{owner}/{repo}/pulls/{pr_number}/comments \
  --method POST \
  -f body="[issue description + checklist]" \
  -f commit_id="$(gh pr view <PR> --json headRefOid -q .headRefOid)" \
  -f path="file.py" \
  -F line=42 \
  -f side="RIGHT"
```

Every comment follows Conventional Comments: a label and a decoration first, as in `issue (blocking):`, `suggestion (non-blocking):`, `question:` or `nitpick (non-blocking):`.
Then the action the author takes, in one of these shapes:

- `change <X> to <Y>`
- `add a test for <case>`
- `bug: when <X>, it does <Y>`

Never post "I don't think this is the right approach" or "this will cause an issue with X".
No nameable action: it is a `question:`, not a finding.

GitHub suggestion blocks only for small, self-contained fixes; describe larger remediations without one.

After inline comments, post one summary comment.
First line: the counts and round from SKILL.md → Output rules (`2 blocking, 1 non-blocking - round 1/3 at 4d06a86`); the next round reads it back.
Then readiness, failing CI checks, non-blocking findings past the cap as a count, and deferred debt or follow-ups.

---

## No-Issue Path

No issues found and posting authorized:

```bash
gh pr comment <PR> --body "0 blocking - nothing to fix - round <N>/3 at <sha7>

Checked for bugs, standards compliance, error handling, tests, and scope integrity."
```

Findings fixed locally: report their verification and whether the fixes are on the remote revision; never call that revision issue-free until it contains them.
Every finding fixed in unpushed commits: nothing to post; validate with `--local`, post nothing, and push.

---

## Attribution Rule

Posted comments and summaries carry no agent or model signature or footer.
