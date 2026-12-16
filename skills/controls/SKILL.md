---
name: controls
description: "Runs the architecture and test controls that govern a change: routes each path to its home rule, measures the blast radius, and produces the evidence a PR owes. Use when placing code, planning a refactor, or preparing a PR."
---

# Controls

The repo states its architecture and test rules in prose spread across `standards/`, `tdd/`, `shared/` and the hook scripts.
Nothing invokes them at the moment they matter, so each change either re-derives them or skips them.
This skill is that invocation: four modes, each ending on a checkable artifact, plus a method for reshaping the machinery itself (below).

It does not restate a rule.
The home files stay authoritative, as `STANDARDS.md` requires.

## Modes

| Mode | When | Ends with |
|---|---|---|
| `advise` | before or during investigation, in any Git checkout | a read-only advisory from the installed or vendored coupling tool |
| `plan` | before the first edit | a control table for this change in the transcript |
| `check` | after edits, before a PR | one row per command with its real output and pass condition |
| `report` | in the PR body | the evidence paragraph, then `verify` |

## Route first

Classify the paths the change touches, then read only the homes that govern them.

| Signal | Read | Control it carries |
|---|---|---|
| Where logic belongs, or a module's shape | `standards/LAYERS.md`, `standards/MODULARITY.md`, `standards/FACETS.md` | one owner per behaviour; callers and tests cross the same seam; depth over interface width |
| Cost of running the tests, fixtures, tiers | `tdd/TEST_CRAFT.md`, `suite-budget.toml` | tier by cost; a ratchet ties to a measured base |
| A gate, hook or pre-push check | `tdd/CI_CD.md`, `shared/HOOK_PRINCIPLES.md`, `onboard/WORKFLOW_GATES.md` | a rule that must always hold is a hook, not prose |
| Folder or tree shape | `lib/tools/coupling.py`, `cleanup/TREE.md` | CCD and NCCD, loops, fan-out, leaf placement |
| Which tests a path reaches | `tests/scope.py`, `lib/tools/impact.py` | blast radius is measured, not assumed |
| State across processes or restarts | `standards/STATE.md` | named owner, reconcile path, no borrowed focus |
| What the change owes a reviewer | `shared/CHANGE_QUALITY_PASS.md` | intent, structure, evidence, delivery |

When two homes disagree, the home file wins and the other is fixed.
`STANDARDS.md` names the home for each surface.

## advise

Resolve the installed `coupling.py` path from the repository that contains this skill, or resolve an existing `coupling` launcher to its target. Then, from the root of the target Git checkout, run:

```
python3 -B /absolute/path/to/coupling.py --advisory
```

Use `--advisory --json` for structured output. The target repository need not contain `lib/tools`, a budget file, Dotfiles standards, or hooks. The command reads tracked files and reports only relationships its readers resolve; coverage is partial, and no findings does not mean the checkout is clean. It starts no tests, services, or hooks and does not run `check` for you. Use `check` separately when verifying a change in this Dotfiles repository.

A vendored copy committed in the target repository (one stdlib-only file, run as `python3 -B tools/coupling.py --advisory`) resolves the tool the same way when no source checkout is on hand.
That route is proven on a foreign fixture repo with a scratch HOME and no hooks, and [ADOPTION.md](ADOPTION.md) records its setup, dependencies and update ownership.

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
| `python3 -B lib/tools/coupling.py --packages --budget suite-budget.toml` | exit 0: no prod, dev or shipped-internal cycle, no NCCD above its `[nccd_packages]` ceiling, no undeclared or stale prod declaration |
| `python3 -B lib/tools/impact.py stale` | empty, or the listed units (`--full` for names; grouped by input by default) are the ones this change expects; then `python3 -B lib/tools/impact.py run` |
| `pre-commit run suite-budget --hook-stage pre-push --all-files --verbose` | the disabled-test count and work measurements meet the configured limits |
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
| Read-only cycle advisory with file and line evidence | `python3 -B lib/tools/coupling.py --advisory` (JSON: `--advisory --json`) | investigation; partial reader coverage is always stated |
| Disabled tests and work limits | `suite-budget` hook, `suite-budget.toml` | push |
| Fast-tier time | `python3 -B skills/tdd/scripts/tdd.py --budget suite-budget.toml --runner tests/run.sh fast` (manual run, not a push hook) | local check |
| Lint, types, shellcheck, edit ratchet | pre-commit hooks | commit |
| Stale test units, missing `origin/main` | `lib/tools/push_gate.py` | push |
| Board UI smoke for `av/web/src/` | `lib/tools/managed_merge.py` | merge |
| Seam choice, layer, facet, depth | nothing; this skill's plan mode and review | authoring |
| Blast radius size | nothing; this skill's check mode | authoring |
| Ceiling honesty, non-claims | nothing; review | review |

The bottom three are judgment, and no hook can take them.
This skill moves that judgment to the edit, where it is cheap, instead of review, where it is not.

## Reshaping machinery

When a slice reshapes CI machinery or the architecture that governs it, follow this method.
It is a method, not a new gate: nothing below changes gate behaviour, and undelivered parts are labelled planned.

| Layer | Owns | Why it owns it |
|---|---|---|
| parse behavior | inferred edges and facts read from the sources themselves | a parse cannot drift from the code it reads; a hand-copied edge list can |
| declare contracts and authored wiring | constants, contracts, and the wiring a human meant | intent is authored once, beside what it declares, and reviewed as prose |
| generate the rest | derived tables and compendia | a generated output is recomputed from its sources, so it cannot go stale unnoticed |

In the reshaped form this method prescribes, the shape inside a layer is a pure core with a thin IO adapter and constant contracts.
Reader, graph and judged logic stay pure over data in and data out.
Git, disk and other IO sit in the adapter, and entry printing and orchestration stay separate from both.
Contracts and constants that callers cross do not move during a reshape.
Tests cross the same seam callers use, against the shipped configuration, never against build fragments directly.

For machinery reshaped under this section, generated compendia are outputs only and never committed inputs.
Checks recompute them from sources; a committed copy would become a stale snapshot that checks then trust.
The coupling packet is generated from its committed chapters and checked for freshness by the `coupling-bundle` hook before the coupling checks run.
Regenerate it in the same slice that changes its sources; the bundle check rejects stale packets.

Contention decides where declarations live.
A declaration belongs beside what it declares, so concurrent edits land in different files.
A central table that every folder edits, and a god file that every change touches, are the shapes to split first.
Per-folder declarations are the planned remedy for the future coupling and pack use, owned by the folder they describe; today's `component.json` is the dt manifest.

A reshape is verdict-preserving.
Characterization goldens and replay proof come first, before the structure moves.
Differential proof then runs the old and new forms on the same input in every mode and publishes the delta.
An empty delta, or one attributable only to files the slice added, is the pass condition.
A changed verdict is a named bugfix with its own test, never a rider on the reshape and never a re-blessed golden.

Staleness must be precise, never smeared.
A changed file invalidates units that read it, even when the edit falls outside previously executed lines.
A directory change matters when the unit depended on its listing.
A bare directory it exec'd through, a stamp file every unit starts on, or a container launcher whose inside units are fresh must not stale it.
Container launchers are judged by their own file inputs plus their inside units' verdicts, never by listing inputs.
When a change's stale set contains units whose only intersecting inputs are listings or stamps they never read as data, that is a defect in the recorder or the verdict, fixed with a fixture case - not accepted as noise.
Missing or unusable evidence requires a rerun.

What a reshape slice owes, and where it lands:

| Evidence | Lands in |
|---|---|
| characterization and replay, recorded before the move | local run, no gate command yet: recorded in the PR |
| differential delta, empty or slice-attributable only | local run, no gate command yet: recorded in the PR |
| `coupling.py --packages --budget` (and `--against` for the folder measure), `test-impact stale`, budget, `pre-commit` and `tests/scope.py` rows with real output | check |
| CCD and NCCD before and after, with the folder count and the reader count | report |
| any changed verdict, named as a bugfix with its own test | report |

Current levels for the undelivered parts (`hook`, `measure` and `judgment` are CONTROL_MAP terms; `planned` is this section's label for mechanisms not yet built):

| Mechanism | Level |
|---|---|
| seam, facet and placement choices in a reshape | judgment |
| the outputs only rule for generated compendia | judgment |
| characterization, replay and differential proof in a reshape | judgment |
| the pure-core form (reader/graph/judged pure, IO in the adapter) | planned |
| a committed generated bundle and its freshness check | check |
| future coupling/pack use of per-folder declarations and a generated wiring table | planned |

Any schema or pack work is a future, planned slice.
It is never documented as built, and no row above claims it as enforced.

## Refusals

- Never raises a ceiling in `suite-budget.toml`; a rise is a policy change that must say why.
- Never reads a reader count as a test result; the count sizes the run and does not replace it.
- Never claims a soft control was satisfied because a hook passed.

Companion: [CONTROL_MAP.md](CONTROL_MAP.md) lists each control with its home, script and gate.
