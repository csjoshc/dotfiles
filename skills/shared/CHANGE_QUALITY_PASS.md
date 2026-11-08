# Change-quality pass

The authoring and review contract for a source change: what the author establishes and the reviewer challenges, at the checkpoints where scope drifts.
Every builder, reviewer and orchestrator reads it; the code-health rubric in [QUALITY_RUBRIC.md](QUALITY_RUBRIC.md) is for audits and review lenses.

Use this pass for source changes, not read-only research.
Correctness and completeness come first, readability second, diff size third.
Prefer the smallest coherent change, not fewer lines.
The same contract applies to agent-to-human and human-to-human review.
The author owns the actual diff, not merely the prompt or original plan.

| Obligation | Author establishes | Reviewer challenges |
|---|---|---|
| **Intent** | Actual outcome and preserved invariants | Does the diff deliver that outcome without unrelated changes? |
| **Structure** | Ownership, affected contracts/consumers, and why significant new pieces are needed | Does the structure earn its cost, and were boundary decisions approved? |
| **Evidence** | Independent expected results and checks for plausible failures in affected consumers | Would a credible wrong implementation fail, and what remains unverified? |
| **Delivery** | Safe, complete state at this merge point | Does correctness depend on an unfinished follow-up? |
| **Review cost** | Focused diff, concise explanation, and useful reading order | Can this be assessed without reconstructing excessive context? |

**Decision boundary:** obtain approval before introducing a dependency, persistence mechanism, shared mutable state, public contract, or responsibility transfer between modules.
Reuse prior approval in the task or plan; do not ask again.
A private helper within an existing responsibility needs no separate approval unless it changes one of those boundaries.
An abstraction's name or size does not determine its significance.

- **Before editing:** establish the contract above, expected implementation/support files, and planned evidence.
  Use existing ticket fields or a short chat brief, not a separate contract document.
  When introducing names, apply [naming guidance](../spec/references/artifact-hygiene.md) to source, documentation, and local artifacts.
  Small changes need neither tickets nor a cleanup audit.
  Record pre-existing edits so they are not mistaken for this task's work.
  Check existing package functions and same-role code before adding custom code; change the narrowest correct owner.
  Apply [one owner per behavior](../standards/MODULARITY.md#core-principles) when multiple entry points perform the same action.
- **At the first working slice:** compare actual scope with that intent.
  Preserve behavior and local conventions, including decorators, auth, logging, tracing, validation, and error handling, unless the task changes them.
  Pause for an unapproved boundary decision or material scope expansion; an extra declared support file is not itself expansion.
- **Before completion:** inspect every changed hunk for a connection to the requested behavior, its tests, or a required migration.
  Keep supporting tests and required consumer updates together; leave no permanent fallback or incomplete migration to shrink the diff.
  Remove only this task's incidental renames, formatting, duplication, pass-through wrappers, or speculative scaffolding.
  Preserve pre-existing user edits and comments that explain reasons or invariants.
  Report unrelated defects instead of fixing them.
  Update the original brief to explain the actual delta and evidence, not a file inventory or repetition of the prompt.

These are scope checks, not repeated full audits.
Reuse a recorded pass only while its diff and intended scope remain unchanged; after further edits, recheck the affected hunks.
Report evidence-backed concerns with `file:line`, the violated intent or existing pattern, and protecting tests, not taste.
Separate missing preparation, substantive defects, and explicitly disclosed design questions.
Explain the concrete review burden without imputing intent; a prepared question is legitimate review work.
An explanation, checklist, or generated diagram does not independently prove correctness or human understanding.

**Evidence selection, regression scope and retirement:** apply the [testing strategy](../standards/ARCHITECTURE.md#testing-strategy).

**Mental map:** use a small before/after flow or system view when ownership, dependencies, or sequencing changes; omit it for a straightforward local edit.
For a stack, show the overall sequence and what is complete at the current step without making the reviewer read future implementation.
Update durable architecture documentation when its described ownership or contracts become inaccurate.

**Shared lists:** a list more than one branch may extend (a registry, a file list, a link table) has one entry per line, sorted, with the closing bracket on its own line, so two additions conflict only when they sort next to each other.
Prefer finding entries from disk, or one file per entry, over a hand-kept list; never pack many entries on one line.

**Diff coverage:** use the merge-base with the intended PR target, or the preceding branch for a stack.
`git diff <base>` covers the final tracked content across committed, staged, and unstaged work; also inspect `git diff --cached` before committing and `git ls-files --others --exclude-standard` for untracked files.
For ticket attribution, compare with the ticket/wave starting state, not just `HEAD` or the entire branch.
Inspect file contents for untracked additions; neither an empty unstaged diff nor a clean working tree proves the PR is small.

**Review budget:** report files and added/deleted lines, separating production code, tests, and generated/lockfile changes.
Around 400 changed handwritten lines, or above a project-defined budget, propose a coherent split before requesting final human review.
If keeping the change together is clearer, obtain an explicit exception from the intended reviewer or user; this accepts review burden, not correctness.
Unexpected file spread is also a warning even below the line budget.
An unaccepted exception blocks a review-ready claim, not an accurately qualified implementation/test result; this instruction does not install a CI limit.
Use LOC and complexity deltas as signals, not targets; never omit tests, duplicate logic, or split cohesive code to satisfy them.
Whitespace-ignoring and structural diffs aid review but do not prove semantic equivalence.
Follow required formatting checks while avoiding unrelated autofixes; flag unavoidable formatter churn.
Keep generated or lockfile changes with their inputs when needed for a valid build, and verify regeneration or dependency intent rather than telling reviewers to skip them.
Split independent concerns, not implementation from its tests; preparatory refactors must be necessary and independently verifiable.
Suggest branch splitting without rewriting history or publishing anything unless authorized.
