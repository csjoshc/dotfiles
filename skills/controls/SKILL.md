---
name: controls
description: "Runs the architecture and test controls that govern a change: routes each path to its home rule, measures the blast radius, and produces the evidence a PR owes. Use when placing code, planning a refactor, or preparing a PR."
---

# Controls

The repo states its architecture and test rules in prose spread across `standards/`, `tdd/`, `shared/` and the hook scripts.
Nothing invokes them at the moment they matter, so each change either re-derives them or skips them.
This skill is that invocation: three modes, each ending on a checkable artifact.

It does not restate a rule.
The home files stay authoritative, as `STANDARDS.md` requires.

## Modes

| Mode | When | Ends with |
|---|---|---|
| `plan` | before the first edit | a control table for this change in the transcript |
| `check` | after edits, before a PR | one row per command with its real output and pass condition |
| `report` | in the PR body | the evidence paragraph, then `verify` |

## Route first

Classify the paths the change touches, then read only the homes that govern them.

| Signal | Read | Control it carries |
|---|---|---|
| Where logic belongs, or a module's shape | `standards/LAYERS.md`, `standards/MODULARITY.md`, `standards/FACETS.md` | one owner per behaviour; callers and tests cross the same seam; depth over interface width |
| Cost of running the tests, fixtures, tiers | `tdd/TEST_CRAFT.md`, `tests/suite-budget.toml` | tier by cost; a ratchet ties to a measured base |
| A gate, hook or pre-push check | `tdd/CI_CD.md`, `shared/HOOK_PRINCIPLES.md`, `onboard/WORKFLOW_GATES.md` | a rule that must always hold is a hook, not prose |
| Folder or tree shape | `lib/tools/coupling.py`, `cleanup/TREE.md` | CCD and NCCD, loops, fan-out, leaf placement |
| Which tests a path reaches | `tests/scope.py`, `lib/tools/impact.py` | blast radius is measured, not assumed |
| State across processes or restarts | `standards/STATE.md` | named owner, reconcile path, no borrowed focus |
| What the change owes a reviewer | `shared/CHANGE_QUALITY_PASS.md` | intent, structure, evidence, delivery |

When two homes disagree, the home file wins and the other is fixed.
`STANDARDS.md` names the home for each surface.

## plan

1. List the paths the change will edit and the paths it will read.
   Done when both lists exist and untracked files are included.
2. Route each path with the table above.
   Done when every path has one cited home.
3. Fill one row per control:

   | Control | Applies because | Evidence it will need |
   |---|---|---|

   Done when no evidence cell is empty and no control appears twice.
4. Measure the blast radius before writing code:

   ```
   python3 -B tests/scope.py --paths <paths>
   ```

   Done when the reader count, in files and test functions, is quoted and is either accepted or the seam is reconsidered first.
5. Write the non-claims: each rule this change does not satisfy, with why.
   Done when the list exists even if empty.

A change that cannot cite a home for its shape stops here and asks.

## check

Run from the repo root.
Record the command's output, never a summary of it.

| Command | Pass condition |
|---|---|
| `python3 -B lib/tools/coupling.py --against origin/main --budget tests/suite-budget.toml` | exit 0: no new loop, no NCCD above the ceiling, and each new link carries a `link-ok:` reason |
| `test-impact stale` | empty, or the listed units are the ones this change expects; then `test-impact run` |
| `tdd --budget tests/suite-budget.toml budget` | the commented-out count did not grow |
| `pre-commit run --files <paths>` | every hook passes |
| `python3 -B tests/scope.py --paths <paths>` | the reader set matches the one named in plan |

Done when every row has real output beside it.
A row with no output is a gap, not a pass.

## report

Write the evidence paragraph: CCD and NCCD before and after with the folder count, the reader count with the command that produced it, the units that ran, and the non-claims from plan.
Then call the Skill tool with `verify`; it owns the claim-to-evidence table and accepts no paragraph in place of a run.

## What is enforced, and what is not

The distinction is the reason this skill exists.

| Control | Enforced by | Moment |
|---|---|---|
| New loop, NCCD rise, fan-out, first cross-folder interface read | `lib/tools/coupling.py`, pre-commit and pre-push | edit and push |
| Commented-out test growth | `tdd --budget tests/suite-budget.toml budget`, `tests/suite-budget.toml` | push |
| Fast-tier time | `tdd --budget tests/suite-budget.toml --runner tests/run.sh fast` (manual run, not a push hook) | local check |
| Lint, types, shellcheck, edit ratchet | pre-commit hooks | commit |
| Stale test units, missing `origin/main` | `lib/tools/push_gate.py` | push |
| Board UI smoke for `av/web/src/` | `lib/tools/managed_merge.py` | merge |
| Seam choice, layer, facet, depth | nothing; this skill's plan mode and review | authoring |
| Blast radius size | nothing; this skill's check mode | authoring |
| Ceiling honesty, non-claims | nothing; review | review |

The bottom three are judgment, and no hook can take them.
This skill moves that judgment to the edit, where it is cheap, instead of review, where it is not.

## Refusals

- Never raises a ceiling in `tests/suite-budget.toml`; a rise is a policy change that must say why.
- Never reads a reader count as a test result; the count sizes the run and does not replace it.
- Never claims a soft control was satisfied because a hook passed.

Companion: [CONTROL_MAP.md](CONTROL_MAP.md) lists each control with its home, script and gate.
