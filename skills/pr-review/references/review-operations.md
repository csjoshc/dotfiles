# review-operations

Operational workflow for the `pr-review` skill: pre-flight gates, deterministic
checks, standards gathering, traceability execution, and GitHub posting.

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

Skip review if:

- PR is closed or merged
- PR is a draft, unless the user named this PR
- PR is trivial (dependency bump, generated update, single typo)
- Round 3 is done and the user has not said the approach was reworked: report the
  open findings and the step-back request instead (SKILL.md → Converge)

An earlier review summary on the PR makes this run the next round, not a fresh
review (Re-review rounds).

Red or pending CI is not a reason to skip.

If the PR description is too weak to explain intent, edge cases, and
integration points, request clarification before continuing.

Tracked-but-ignored check (`source: tool-flagged`, severity HIGH for any hit).
Planning dirs (`.agent-local/plan/`, `.agent-local/tickets/`, `.agent-local/handoff/`) and gitignored paths
must never appear in a PR diff:

```bash
gh pr view <PR> --json files -q '.files[].path' \
  | rg '^\.(plan|tickets|handoff)/'
gh pr view <PR> --json files -q '.files[].path' \
  | git check-ignore --no-index --stdin
```

For a local diff, feed the changed paths (`git diff --name-only <base>...`)
into the same two commands.

---

## Local Mode

Reviews committed and uncommitted work on the current branch before it is pushed.
No `gh` calls, no posting.

```bash
git fetch -q origin
base=${BASE:-$(git merge-base HEAD "origin/$(git remote show origin | sed -n 's/.*HEAD branch: //p')")}
git log --oneline "$base"..HEAD   # intent, in place of a PR body
git diff "$base"                  # committed + staged + unstaged
git ls-files --others --exclude-standard   # untracked files are part of the change
```

- Commit messages stand in for the PR body. If they don't explain intent, ask before reviewing.
- The PR skip rules (closed, draft) don't apply; the round cap does.
- Run the tracked-but-ignored check on `git diff --name-only "$base"` plus the untracked list.
- Plan lookup uses only the local plan step.

Quiet reporting: write the assembled transcript (findings, gates, ledger) to
`.agent-local/reviews/<slug>-r<round>.md`, validate it there
(`python3 ~/dotfiles/skills/reviews/validate.py --transcript <file> --skill pr-review --local --repo <root>`,
plus `--prior <previous round's transcript>` from round 2),
and keep chat lean: the findings with evidence, the FIX/COMMENT disposition,
test or gate results, and the one-line validator boolean. Chat never reprints
the fenced blocks; the transcript is the artifact, and it is what a later
posting step would validate again.

Independent re-check before disposition: when the harness can spawn a
subagent with a different chat model (or at minimum a fresh context and no
access to this transcript), hand it only the diff and the `REVIEW-FINDINGS`
blocks and ask it to re-derive each lens checklist verdict and verify every
proof target itself. It returns one line per finding: `CONFIRM` or
`OVERRULE <one-line reason>`. An `OVERRULE` finding drops to `DISMISSED`
with the reason recorded, unless new evidence is produced for it. What the
subagent gets must not include this session's conclusions; its job is to be
the unanchored second opinion that `validate.py` cannot be - the validator
checks shape, the re-check checks substance. Skip it only when the harness
has no subagent mechanism, and record `recheck: skipped` per finding; a
skipped re-check caps ledger confidence at MEDIUM.
- Validate with `--local`, end at `REVIEW-GATE: phase-1 → report`, and print findings in chat.
- If the user then opens a PR, rerun in PR mode rather than posting the local transcript.

---

## Re-review Rounds

Rules are in SKILL.md → Converge; this section is the mechanics.

**Recover the round.** Two records, take the higher round: a review summary on
the PR opening with `... - round N/3 at <sha>`, and the ledger of the highest
`.agent-local/reviews/<slug>-r<N>.md` (`round`, `reviewed_sha`); a round whose
findings were all fixed locally posts nothing, so only the transcript has it.
This run is round N+1 and diffs from that sha. No record means round 1, but review
threads already on the PR still count as raised. Round 4 does not exist: report
the open findings and the step-back request instead.

```bash
gh pr view <PR> --json comments,reviews \
  -q '[.comments[].body, .reviews[].body] | map(select(test("round [0-9]/3 at")))'
```

**Compute the delta.** Fetch first; `reviewed_sha` is the head the previous round
reviewed. Without a base merge since, the delta is `git diff <reviewed_sha> HEAD`.
After a base merge that plain diff also carries the base's own changes, so compare
the PR's diff then and now instead, file by file. A file that left the PR's diff
is a conflict resolution that took the base's side; check it did not drop the
PR's intent:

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

Review each listed file by comparing `git diff $old_mb <reviewed_sha> -- <file>`
with `git diff $new_mb HEAD -- <file>`.
Local mode diffs the working tree (`git diff <reviewed_sha>`) and adds untracked files.
If `reviewed_sha` is gone (a rebase or force-push), use
`git range-diff <old_base>..<reviewed_sha> <base>..HEAD` and review only the
changed patches; say so in the summary.

**Hand off to the round subagent.** Give it, and nothing else from this session:
the PR intent (body or commit messages), the delta, the repo standards, and the
prior findings as a table of `id`, `file`, `line`, `category`, `status` and the
one-line evidence, with posted threads' resolutions. Ask for findings on the
delta and its direct consumers only, none repeating a prior row. Its blocking
findings get the independent re-check; non-blocking ones do not. A round
subagent that cannot spawn the re-check records `recheck: skipped` on them,
which caps confidence at MEDIUM.

**Record the round.** The ledger's `round` and `reviewed_sha` feed the next round.
`reviewed_sha` is `HEAD` when the round starts, before its own fixes; commit the
fixes before the next round, or its delta also carries everything still
uncommitted. From round 2, validate with `--prior <previous transcript>`: it
rejects a round that is not the previous round plus one, or that reviewed the
same head. A new series starts at round 1 without `--prior`.

---

## Diff Sizing Gate

Apply the review-budget and diff-coverage guidance in the [change-quality pass](../../shared/QUALITY_RUBRIC.md#change-quality-pass) before deep review.
This also applies to standalone local reviews; reuse a current preflight from `pr-create` instead of repeating it.

---

## Plan-Present Pre-Flight

Before launching lenses, determine whether a linked plan/PRD artifact
exists. This drives the ledger's `plan_present` field and the
Architectural-Drift lens's behavior.

Look in this order; stop on first match:

1. **PR body** — any link matching `*/PRD.md`, `*.agent-local/tickets/*`, `*PLAN.md`,
   or text containing `ARCHITECTURE-DECISIONS` / `challenge`.
2. **Linked tickets** — any linked issue whose body contains an
   `ARCHITECTURE-DECISIONS` fenced block.
3. **Local plan** — `.agent-local/tickets/PRD.md`, `.agent-local/plan/**/PRD.md`,
   `.agent-local/plan/**/task-sequence.md` or `.agent-local/plan/**/ledger.md` (a plan folder
   may hold only its decision ledger) in the reviewer's local checkout. Planning
   dirs are never committed, so do not look for them on the PR branch; a
   planning file in the PR diff is itself a finding (see pre-flight).

```bash
gh pr view <PR> --json body,closingIssues
gh pr view <PR> --json files | jq -r '.files[].path' | rg -i 'prd|plan|ticket'
```

If a plan is found:

- Fetch its `ARCHITECTURE-DECISIONS` block (if present).
- Provide it as context to all lenses — Architectural-Drift lens
  especially.
- Set `plan_present: true` in the ledger.

If no plan is found:

- Set `plan_present: false` in the ledger.
- Cap ledger `confidence` at MEDIUM. The validator rejects `HIGH` with
  `plan_present: false`.
- Add a one-line note to the final summary: *"No plan artifact was
  linked. Architectural-drift findings omitted; rerun with a linked PRD
  for a full architectural review."*
- Architectural-Drift lens emits findings only when it can cite code
  evidence that no plan is needed (e.g., an obviously broken layer
  import); otherwise it skips and logs a dismissal.

---

## Standards Gathering

1. Load `review-standards.md`.
2. Load repo-local standards files at root and under directories containing
   modified files:
   - `CLAUDE.md`
   - `.cursorrules`
   - `AGENTS.md`
   - `copilot-instructions.md`
3. Merge them into one standards context for the standards lens.

Repo-local standards override generic skill guidance.

---

## Deterministic Checks

Run deterministic checks before LLM critique when available:

- Build or typecheck if the repo supports it
- Relevant unit tests for touched areas
- Lint/static checks already present in project scripts
- `layer-boundary-critic` if imports changed
- Any claim-verification artifact if the repo uses one

Do not invent commands the repo does not use. Prefer project-native commands.

---

## Platform Context

If the PR touches platform-specific code (custom type systems,
platform-specific server APIs, in-house test harnesses), load the matching
platform-context skill or MCP server if one is installed (e.g. a
`<platform>-pr-context` skill) before review. Use it to validate API
semantics, type signatures, and platform conventions. Do not rely on generic
knowledge for platform behavior.

---

## PR Summary

Before launching lenses, produce a compact summary:

- What changed and why
- Files modified with add/modify/delete status
- Risk areas: auth, data layer, API surface, UI, config
- Linked tickets or acceptance criteria if available

---

## Traceability Execution

The spec-traceability lens should build a matrix like:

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

Before any `gh api` call, run the independent re-check (Local Mode section)
on the findings that survived validation, then assemble the review output
(findings, ledger, gate lines) into a single draft file and run:

```bash
python3 ~/dotfiles/skills/reviews/validate.py --transcript <draft>.md --skill pr-review --repo <repo-root>
```

Local mode adds `--local`, which drops the `report → post` gate requirement.

Exit code `0` is required. If the validator fails:

- `required_blocks_present` — add the missing `REVIEW-FINDINGS` or
  `REVIEW-LEDGER` block.
- `gate_lines_present` — emit the missing `REVIEW-GATE` line.
- `structural_findings_have_proof` — add a `proof:` field (reproducible
  command, failing test, or CI link) or downgrade severity. Triggered
  by any of: `severity: CRITICAL` (any category), `category: Layer`
  with `severity: HIGH` or `CRITICAL`. (`category: Architectural Drift`
  has its own stricter rule in `architectural_drift_has_plan_reference`.)
- `findings_shape` / `ledger_shape` - fix the JSON body or field using [SCHEMAS.md](../../reviews/SCHEMAS.md).
- `ledger_counts_match_findings` — recompute the ledger counts mechanically
  from the findings block(s).

Only after the validator prints `All checks passed` may the posting step
proceed. Emit:

```
REVIEW-GATE: report → post. Criteria: [validator exit 0: met]. Proceeding: yes.
```

---

## Posting Review Comments

For each unresolved issue selected for posting, post an inline PR comment, with no agent or model signature.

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

Every comment follows Conventional Comments: start with a label and a decoration, for example
`issue (blocking):`, `suggestion (non-blocking):`, `question:` or `nitpick (non-blocking):`.
Then state the action the author takes, in one of these shapes:

- `change <X> to <Y>`
- `add a test for <case>`
- `bug: when <X>, it does <Y>`

Never post a comment like "I don't think this is the right approach" or "this will cause an
issue with X". If you cannot name the action, it is a `question:`, not a finding.

Use GitHub suggestion blocks only for small, self-contained fixes. For larger
fixes, describe the remediation without a suggestion block.

After inline comments, post one summary comment. Its first line is the counts and
round from SKILL.md → Output rules (`2 blocking, 1 non-blocking - round 1/3 at
4d06a86`); the next round reads it back. Then readiness, failing CI checks,
non-blocking findings past the cap as a count, and deferred debt or follow-ups.

---

## No-Issue Path

If no issues were found and posting is authorized, post:

```bash
gh pr comment <PR> --body "0 blocking - nothing to fix - round <N>/3 at <sha7>

Checked for bugs, standards compliance, error handling, tests, and scope integrity."
```

If findings were fixed locally, report their verification and whether those fixes
are present on the remote revision; do not describe that revision as issue-free
until it contains the fixes.
When every finding is fixed in commits not yet pushed, nothing is left to post:
validate with `--local`, post nothing, and stage the push for the user.

---

## Attribution Rule

Posted comments and summaries carry no agent or model signature or footer.
