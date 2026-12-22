# Lens panel

Each lens is a read-only subagent that reads the plan files and attacks them from one framing.
Lenses disagree on purpose; the main agent resolves the disagreement and tells the user only about trade-offs that change scope, cost or a decision they made.

Subagents run in parallel, one round, per `../../shared/SUBAGENTS.md`.
They get paths, not a summary: `.agent-local/plan/PRD.md`, `task-sequence.md`, `ledger.md`, and the repo.
They write nothing.
Wait for every verdict before synthesis. A launch receipt proves only dispatch.

## Lenses

| Lens | Asks | Default |
|---|---|---|
| minimal | What is the smallest end-to-end slice? What is built for a future that has no named requirement? Which component, abstraction or ticket can go? | yes |
| boundaries | Are modules decoupled and cohesive? Do boundaries follow domain language and real change pressure (a second consumer, a different rate of change), or are they speculative? Does any layer reach across another? Can each slice land as a leaf, reaching production only through one declared seam, and what is the blast radius where it cannot? Does each piece follow its facet's rule in `../../standards/FACETS.md`? | yes |
| failure | How does each slice fail in production? What is irreversible, what leaks data, what crosses a trust boundary? What signal says keep, roll back or revise? | yes |
| seams | Is every AC verifiable through a named public seam, ideally one per feature? Is the order such that each slice runs on real code? Could `tdd` start from these ACs without discovering the seam mid-build? | yes |
| anti-patterns | Which entries in `../../shared/ANTI_PATTERNS.md` does the plan hit? | greenfield or over 10 tasks |

Add a lens only when the work calls for one (for example `data-migration`, `security`).
Do not add one for symmetry.

## Prompt

```
You are the <lens> reviewer of a plan. Frame: <the lens row's questions>.
Read: .agent-local/plan/PRD.md, task-sequence.md, ledger.md, and the repo for facts.
Decisions in ledger.md under Decided were made by the user; challenge them only with new evidence.
Return one page, in this order:
- Verdict: ship | change | rework, one line.
- Blocking: each item is what is wrong, the plan text that shows it, the change you propose.
  Blocking means the plan fails a demanded requirement or risks irreversible harm.
- Preferences: at most 3, one line each. Anything not tied to a demanded requirement goes here.
- Would cut: tasks or components you would drop, with the reason.
Do not restate the plan. Do not praise. Do not suggest work outside the stated goal.
```

## Synthesis

1. Collect all reports. Merge duplicate findings: two or more lenses raising the same item is the strongest signal. Drop every Preference not tied to a demanded requirement, unless it names a failure mode the plan leaves open.
2. Apply a Blocking item that no other lens contradicts and that does not overturn a Decided entry.
3. When lenses conflict, resolve by `../../standards/FACETS.md#conflicting-advice`.
   If it still ties, the smaller scope wins until a second real consumer exists, unless the failure lens flags irreversible harm, data loss or a security boundary.
   A tie whose smaller scope leaves a known failure mode open is not resolved here; it goes to step 4.
4. Escalate to the user, as a forced choice with your recommendation, only when the outcome changes scope, cost, or a Decided entry, or leaves a known failure mode open.
5. Record every finding in the ledger's Panel section as accepted, rejected (reason) or escalated, never as Deferred and never by overturning a Decided entry.
6. One round. Re-run a lens only if synthesis changed the architecture it reviewed.

An agent told to find problems finds problems.
The blocking-versus-preference split and the step 1 drop are what keep the panel from adding noise.

## Comprehension pass

The panel answers whether the plan is right.
This pass answers whether a builder who was not here can build from it.
Run it once per plan, after synthesis and before the checkpoint: one subagent, no lens frame, no repo, no transcript.

```
You did not see how this plan was made.
Read only the two drafts you are given, the PRD and the task-sequence, and nothing else.
For each slice, in at most two sentences: what it delivers, the seam it lands on, and the check that says it worked.
Then list everything you had to guess because the text does not say it, and every sentence you could not restate without inventing a term.
Label each restatement “Slice” and end with “Guesses”, even when none. Do not review the plan. Do not suggest improvements.
```

A guess that would change what an implementer builds is blocking: the draft is under-written, so fix its text.
The pass never adds a requirement.
A guess about convention (naming, tooling the repo already has) is a preference and is dropped.
A restatement with no such guess passes; record it in the ledger as `Panel: comprehension, pass`.
Re-run only on the text changed after a blocking guess.
The transcript is the wrong input: it tells the reader what the draft should have said.
