# PR Body Template (Phase 4)

Keep the description proportional to the change.
Use domain terms from `GLOSSARY.md` when available.

```markdown
## Why
<Problem and consequence.>

## What changed
<Behavioral delta; mention meaningful exclusions when useful.>

## Validation
<Checks and outcomes or rollup metrics; disclose failures, gaps and overrides.>
<Detailed evidence link when evidence is separate.>

## Risk
<Consequential blast radius and rollback; omit when immaterial.>
```

Name the checks and outcomes, including relevant before and after results.
A rollup must not imply that skipped or failing checks passed.
Keep detailed commands, outputs, regression results and applicable UI proof inline or in a reviewer-accessible linked PR comment, CI run or artifact.
Identify the tested commit and update the evidence when it no longer applies to the diff.
Check links and access before relying on them; local files alone are not reviewer-accessible.
Do not publish secrets, private overlays or work-only logs.
Ticket and planning ids (`T-n`, `IG-n`, `ADR-n`, `AP-n` and the like) are local bookkeeping: none in the PR title, body or comments, or in commit messages; refer to other work by PR number only.
For a plan that may be interrupted, add a `Resume` line naming the last landed and next ready tickets by title, with a reviewer-accessible link to the validation log or a log excerpt inline.
Capture feasible evidence before opening the PR; identify missing evidence as a warning and do not present a future CI link as proof.
If a PR comment is the evidence location, create the PR as a draft, attach and link the comment, then verify access before marking it ready for review.

Use a small visual only when it clarifies the change.
Include a reviewer test plan or intentional exclusions when they add useful context.
For production-bound changes include the pre-launch checklist and rollback plan from [PRODUCTION_CHECKLIST.md](PRODUCTION_CHECKLIST.md), with consequential risk and rollback visible in the body.
Retain the evidence and review obligations in the [shared contract](../shared/CHANGE_QUALITY_PASS.md).
