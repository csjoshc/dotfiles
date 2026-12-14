# review-operations

Operational workflow for `pr-review`: pre-flight, local mode, rounds, validation and posting.

## Contents

- Pre-flight checks
- Local mode
- Re-review rounds
- Diff sizing gate
- Plan-present pre-flight
- Standards gathering
- Deterministic checks
- Posting review comments
- Pre-post validation

---

## Pre-Flight Checks

```bash
gh pr view <PR> --json title,body,state,isDraft,author,baseRefName,headRefName,comments
gh pr diff <PR>
```

On a stacked PR the reviewed diff is the PR's own base to head; `gh pr diff <PR>` is
that diff, while `git diff origin/main...HEAD` is the whole stack. Put a lower-layer
finding on that PR.

Skip a closed or merged PR; a draft unless the user named it; or a trivial one
(dependency bump, generated update, single typo). Round 3 done and the approach not
reworked: report the open findings and the step-back request (SKILL.md → Converge).
An earlier review summary makes this the next round. Red or pending CI is no reason to
skip. A description too weak to explain intent, edge cases and integration points gets
a clarification request first.

Tracked-but-ignored check (`source: tool-flagged`, severity HIGH on any hit). Planning
dirs and gitignored paths never belong in a PR diff:

```bash
gh pr view <PR> --json files -q '.files[].path' | rg '^\.agent-local/(plan|tickets|handoff)/'
gh pr view <PR> --json files -q '.files[].path' | git check-ignore --no-index --stdin
```

Local diff: feed `git diff --name-only <base>...` into the same two commands.

---

## Local Mode

Reviews committed and uncommitted work before push, with no `gh` calls and no posting.

```bash
git fetch -q origin
base=${BASE:-$(git merge-base HEAD "origin/$(git remote show origin | sed -n 's/.*HEAD branch: //p')")}
git log --oneline "$base"..HEAD   # intent, in place of a PR body
git diff "$base"                  # committed + staged + unstaged
git ls-files --others --exclude-standard   # untracked files are part of the change
```

- Commit messages stand in for the PR body; if they do not explain intent, ask first.
  PR skip rules do not apply; the round cap does.
- Run the tracked-but-ignored check on `git diff --name-only "$base"` plus untracked files;
  plan lookup uses only the local plan step.

Write the transcript to `.agent-local/reviews/<slug>-r<round>.md` and validate it
there. Chat stays lean: findings with evidence, disposition, results and the validator
boolean; it never reprints the fenced blocks.

Independent re-check before disposition: give a subagent on a different chat model (at
minimum fresh context with no access to this transcript) only the diff and the
`REVIEW-FINDINGS` blocks. It re-derives each verdict and verifies every proof target,
returning `CONFIRM` or `OVERRULE <reason>` per finding; an `OVERRULE` drops to DISMISSED
with the reason recorded. The subagent must not see this session's conclusions: the
validator checks shape, the re-check checks substance. Model order: local first, one
attempt per model, then the next model once if that attempt fails; never serially retry
the cloud-first chain. Skip only when the harness has no subagent mechanism or those
attempts are exhausted; record `"recheck": "skipped"`, capping confidence at MEDIUM.

If the user then opens a PR or asks for posting, rerun in PR mode; never post the local transcript.

---

## Re-review Rounds

Rules: SKILL.md → Converge. This section is the mechanics.

**Recover the round.** Take the higher of a PR summary opening with
`... - round N/3 at <sha>` and the ledger of the highest
`.agent-local/reviews/<slug>-r<N>.md`. This run is round N+1 and diffs from that sha.
No record: round 1, but threads already on the PR still count as raised. Round 4 does
not exist; report the open findings and the step-back request.

```bash
gh pr view <PR> --json comments,reviews \
  -q '[.comments[].body, .reviews[].body] | map(select(test("round [0-9]/3 at")))'
```

**Compute the delta.** Fetch first; with no base merge it is `git diff <reviewed_sha>
HEAD`. After a base merge that diff also carries the base's changes, so compare the PR's
diff then and now: a file that left it is a resolution that took the base's side.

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

Review each listed file by comparing the two diffs. Local mode diffs the working tree
(`git diff <reviewed_sha>`) and adds untracked files. `reviewed_sha` gone (rebase or
force-push): use `git range-diff <old_base>..<reviewed_sha> <base>..HEAD`, review only
the changed patches, and say so.

**Hand off.** Give the round subagent only the intent (PR body or commit messages), the
delta, the repo standards, and the prior findings as a table of `id`, `file`, `line`,
`category`, `status` and one-line evidence, with posted threads' resolutions. Ask for
findings on the delta and its direct consumers only, none repeating a prior row. Its
blocking findings get the independent re-check; non-blocking ones do not. A subagent
that cannot spawn it records `"recheck": "skipped"`.

**Record.** `reviewed_sha` is `HEAD` when the round starts, before its own fixes; commit
the fixes before the next round, or its delta carries everything still uncommitted. From
round 2, validate with `--prior`: it rejects a round that is not the previous plus one, or
that reviewed the same head.

---

## Diff Sizing Gate

Apply the review-budget and diff-coverage guidance in the
[change-quality pass](../../shared/CHANGE_QUALITY_PASS.md) before deep review. Standalone
local reviews too; reuse a current preflight from `pr-create`.

---

## Plan-Present Pre-Flight

Find whether a linked plan/PRD exists before launching lenses; it drives
`plan_present` and the Architectural-Drift lens. Stop on the first match:

1. **PR body**: a link matching `*/PRD.md`, `*.agent-local/tickets/*`, `*PLAN.md`, or
   text containing `ARCHITECTURE-DECISIONS` / `challenge`.
2. **Linked tickets**: an issue with an `ARCHITECTURE-DECISIONS` block.
3. **Local plan**: `.agent-local/tickets/PRD.md`, or a `PRD.md`, `task-sequence.md` or
   `ledger.md` under `.agent-local/plan/`. Planning dirs are never committed; one in the
   PR diff is itself a finding.

```bash
gh pr view <PR> --json body,closingIssues
gh pr view <PR> --json files | jq -r '.files[].path' | rg -i 'prd|plan|ticket'
```

Plan found: give its `ARCHITECTURE-DECISIONS` block to all lenses and set
`plan_present: true`. No plan: set it false, cap confidence at MEDIUM, say drift was
omitted, and let that lens report only code evidence needing no plan.

---

## Standards Gathering

Load `review-standards.md`, then repo-local standards at the root and under directories
containing modified files (`CLAUDE.md`, `.cursorrules`, `AGENTS.md`,
`copilot-instructions.md`). Merge them into one context; repo-local standards override
the skill's generic guidance.

---

## Deterministic Checks

Before model critique, when the repo supports them: build or typecheck, relevant unit
tests, project lint/static checks, `layer-boundary-critic` if imports changed, and any
claim-verification artifact the repo uses. Never invent commands. For platform-specific
code, load the matching `<platform>-pr-context` skill if installed.

---

## Posting Review Comments

Posting happens only when the user asked for it; a read-only review drafts feedback in chat instead.
Each unresolved finding selected for posting gets an inline comment anchored to the
nearest in-diff line; carry off-diff detail in the summary. Do not spend a posting
attempt probing an out-of-diff anchor (GitHub 422s it).

```bash
gh api repos/{owner}/{repo}/pulls/{pr_number}/comments \
  --method POST \
  -f body="[issue description + checklist]" \
  -f commit_id="$(gh pr view <PR> --json headRefOid -q .headRefOid)" \
  -f path="file.py" \
  -F line=42 \
  -f side="RIGHT"
```

Follow Conventional Comments: a label first (`issue (blocking):`,
`suggestion (non-blocking):`, `question:`, `nitpick (non-blocking):`), then the action:
`change <X> to <Y>`, `add a test for <case>`, or `bug: when <X>, it does <Y>`. Never
post "I don't think this is the right approach" or "this will cause an issue with X";
with no nameable action it is a `question:`. Suggestion blocks only for small fixes.

After inline comments, post one summary. First line: the counts and round from SKILL.md
→ Output rules (`2 blocking, 1 non-blocking - round 1/3 at 4d06a86`); the next round
reads it back. Then readiness, failing CI checks, findings past the posting cap as a
count, and deferred debt or follow-ups.

No issues found and posting authorized:

```bash
gh pr comment <PR> --body "0 blocking - nothing to fix - round <N>/3 at <sha7>

Checked for bugs, standards compliance, error handling, tests, and scope integrity."
```

Findings fixed locally: report their verification and whether the fixes are on the
remote; never call that revision issue-free until it contains them. With every fix in
unpushed commits, validate with `--local`, post nothing, and push.

---

## Pre-Post Validation

Before any `gh api` call, run the independent re-check, assemble the output into one
draft, and run the one recipe:

```bash
python3 ~/dotfiles/skills/reviews/validate.py --transcript <draft>.md \
  --skill pr-review --repo <repo-root>
```

Add `--local` whenever nothing will be posted (drops the `report → post` gate) and
`--prior <previous transcript>` from round 2. Exit 0 is required. On failure:

- `required_blocks_present` / `gate_lines_present`: add the missing block or gate line.
- `structural_findings_have_proof`: add `proof:` or downgrade severity (CRITICAL, or
  Layer with HIGH/CRITICAL; Architectural Drift has its own plan-reference rule).
- `findings_shape` / `ledger_shape`: fix the JSON per [SCHEMAS.md](../../reviews/SCHEMAS.md).
- `ledger_counts_match_findings`: recompute the counts.

Only after `All checks passed` does posting proceed. Emit
`REVIEW-GATE: report → post. Criteria: [validator exit 0: met]. Proceeding: yes.`

