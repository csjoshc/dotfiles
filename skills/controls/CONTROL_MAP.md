# Control map

One row per control this repo states, with where the statement lives and what enforces it.
Read it through `SKILL.md`, which decides which rows apply to a change.

`Enforced` is one of:

- **hook**: a pre-commit, pre-push or merge hook fails the change without it.
- **measure**: a script prints the number, and only the ceiling part fails.
- **judgment**: nothing fails; authoring and review are the only enforcement.

## Architecture and design

| Control | Home | Script or gate | Enforced |
|---|---|---|---|
| One owner per behaviour | `standards/MODULARITY.md` | none | judgment |
| Callers and tests cross the same seam | `standards/MODULARITY.md` | none | judgment |
| Depth over interface width | `standards/MODULARITY.md` | none | judgment |
| Layer ownership, dependency direction inside a layer | `standards/LAYERS.md` | none | judgment |
| Facet routing when rules conflict | `standards/FACETS.md` | none | judgment |
| State has a named owner and a reconcile path | `standards/STATE.md` | none | judgment |
| Trust boundaries keep their checks | `standards/SECURITY.md` | `skills/hooks/safety-check.sh` (SessionStart guard-liveness warning, always exits 0) | judgment |
| Shipped code reads no test tree | `standards/MODULARITY.md` | `lib/tools/coupling.py` counts the read | measure |
| NCCD under the ceiling, target shape 1.0 | `tests/suite-budget.toml`, `standards/MODULARITY.md` | `lib/tools/coupling.py --against` | hook |
| No new loop between folders, or between files of one folder | `lib/tools/coupling.py` docstring | `lib/tools/coupling.py --staged` | hook |
| No link that leaves a folder reading more than three others | `lib/tools/coupling.py` docstring | `lib/tools/edit_check.py` | hook (report) |

## Tests and gates

| Control | Home | Script or gate | Enforced |
|---|---|---|---|
| A test is tiered by its cost, not its subject | `tdd/TEST_CRAFT.md` | none | judgment |
| Blast radius is measured before the run | `tests/scope.py`, `lib/tools/impact.py` | `tests/scope.py --paths` | measure |
| A unit reruns when its inputs change, and only then | `tests/test-impact.toml` | `lib/tools/push_gate.py` | hook |
| Fast tier stays under its seconds ceiling | `tests/suite-budget.toml` | `tdd --budget tests/suite-budget.toml --runner tests/run.sh fast` (manual run) | measure |
| The commented-out count may only fall | `tests/suite-budget.toml` | `tdd --budget tests/suite-budget.toml budget` | hook |
| A folder PR adds at most 2 s to its slowest suite | `tests/suite-budget.toml`, `AGENTS.md` | `tdd --budget tests/suite-budget.toml --runner tests/run.sh strict` before merge | measure |
| Board UI smoke for a change under `av/web/src/` | `tests/test-impact.toml` | `lib/tools/managed_merge.py` | hook |
| A known failure carries a reason and a `review_by` date | `lib/tools/known-failures.toml` | `lib/tools/push_gate.py` | hook |
| A rule that must always hold is a hook | `shared/HOOK_PRINCIPLES.md` | none | judgment |

## Measures

| Number | Script | What it answers |
|---|---|---|
| CCD, NCCD | `python3 -B lib/tools/coupling.py` | how far the folder graph is from a tree |
| Loops, fan-out, first cross-folder read | `lib/tools/edit_check.py`, `coupling.py --staged` | what a diff adds to the graph |
| Readers per path | `python3 -B tests/scope.py --paths` | how many test files and functions a change reaches |
| Stale units | `test-impact stale` | which units this checkout's change reruns |
| Suite seconds and cases | `tdd --budget tests/suite-budget.toml --runner tests/run.sh fast`, `tdd --budget tests/suite-budget.toml budget` | what the loop costs |
| Hubs, leaves, depth hotspots | `cleanup` (`tree`, `arch`) | where to place work so its body is small |
