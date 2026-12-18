# Control map

One row per control: where it lives and what enforces it.
Read it through `SKILL.md`, which decides which rows apply to a change.

`Enforced` is one of:

- **hook**: a pre-commit, pre-push or merge hook fails the change without it.
- **measure**: a script prints the number, and only the ceiling part fails.
- **judgment**: nothing fails; authoring and review are the only enforcement.

## Contents

- [Architecture and design](#architecture-and-design)
- [Tests and gates](#tests-and-gates)
- [Blast radius and suite gates](#blast-radius-and-suite-gates)
- [Measures](#measures)
- [Tools, scripts and skills by property](#tools-scripts-and-skills-by-property)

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
| NCCD under the ceiling, target shape 1.0 | `suite-budget.toml`, `standards/MODULARITY.md` | `lib/tools/package_gate.py` | hook |
| No new loop between folders, or between files of one folder | `lib/tools/coupling.py` docstring | `lib/tools/coupling.py --staged` | hook |
| No link that leaves a folder reading more than three others | `lib/tools/coupling.py` docstring | `lib/tools/edit_check.py` | hook (report) |

## Tests and gates

| Control | Home | Script or gate | Enforced |
|---|---|---|---|
| A test is tiered by its cost, not its subject | `tdd/TEST_CRAFT.md` | none | judgment |
| Blast radius is measured before the run | `tests/scope.py`, `lib/tools/impact.py` | `tests/scope.py --paths` | measure |
| A unit reruns when its inputs change, and only then | `tests/test-impact.toml` | `lib/tools/push_gate.py` | hook |
| Fast tier stays under its seconds ceiling | `suite-budget.toml` | `python3 -B skills/tdd/scripts/tdd.py --budget suite-budget.toml --runner tests/run.sh fast` (manual run) | measure |
| The commented-out count may only fall | `suite-budget.toml` | `suite-budget` hook | hook |
| A folder PR adds at most 2 s to its slowest suite | `suite-budget.toml`, `AGENTS.md` | owner-requested strict run under the time ceiling | measure |
| Board UI smoke for a change under `av/web/src/` | `tests/test-impact.toml` | `lib/tools/managed_merge.py` | hook |
| A known failure carries a reason and a `review_by` date | `lib/tools/known-failures.toml` | `lib/tools/push_gate.py` | hook |
| Work budgets beside seconds | `suite-budget.toml` | `suite-budget` hook | hook |
| Preflight refuses before units | `[preflight]` in `tests/test-impact.toml` | `lib/tools/impact.py` | hook |
| Docker-down excusal, probe-bound, dated | `lib/tools/known-failures.toml` | `lib/tools/push_gate.py` | hook |
| A rule that must always hold is a hook | `shared/HOOK_PRINCIPLES.md` | none | judgment |

## Blast radius and suite gates

Teaching stays in `tdd/TEST_CRAFT.md` (Suite gates), `cleanup/TREE.md` and the review
standards; this table owns each rule's class.

| Control | Home | Script or gate | Enforced |
|---|---|---|---|
| State CCD and NCCD before and after with the folder count, measured, never estimated | `tdd/TEST_CRAFT.md`; `cleanup/TREE.md` | `coupling.py --against <base>` (folder measure) and `--packages` (package measure) | measure |
| Classify every file over fifty readers and narrow it or record the disposition; a lazy import counts only when re-measured readers fall | `tdd/TEST_CRAFT.md`; `cleanup/TREE.md` step 4; `cleanup/SKILL.md` | `test-impact readers` before and after | measure |
| Narrowing splits a support module, de-batches shared-process units, or narrows a runner to the named file | `tdd/TEST_CRAFT.md`; `cleanup/TREE.md` | none | judgment |
| No metric-only moves: the knowledge must move, not the path string | `cleanup/TREE.md` step 4; `review-standards.md` HY-003 | none | judgment |
| Preserve whole-tree scope where the check asserts a whole-tree invariant | `tdd/TEST_CRAFT.md`; `cleanup/TREE.md` | none | judgment |
| Prove the failing direction, and test the entry point the gate runs on | `tdd/TEST_CRAFT.md` Suite gates | the gate under change on a tree that must be refused | judgment |
| Honest non-claims: a claimed fall carries its before and after numbers | `review-standards.md` HY-004; `tdd/TEST_CRAFT.md` | none | judgment |
| A unit reads the module and artifacts it asserts, not a listing or shared conftest | `tdd/TEST_CRAFT.md`; `tests/test-impact.toml` | `test-impact inputs` | hook |
| Count what the runner collects; take a registry's coverage from its listing, with a floor | `tdd/TEST_CRAFT.md` Suite gates | the runner's collection and `--list`; `suite-budget` hook | hook |
| Separate a measurement correction from a policy rise | `tdd/TEST_CRAFT.md`; `review-standards.md` | base comparison in `coupling.py --against`, package ceilings in `--packages --budget`, and the tdd budget | judgment |
| Keep a gate's own tests in the cheap tier | `tdd/TEST_CRAFT.md`; `tdd/SKILL.md` | none | judgment |
| Changed-line ratchets: signatures at five arguments, and no repo-rooted enumeration without `scan-ok: <reason>` | `pyproject.toml`; `lib/tools/edit_check.py` | `edit_check.py --staged` | hook |
| `dir/` and `:names` sensitivity: a listing reruns its unit only when the record depended on it | `tdd/TEST_CRAFT.md` Suite gates | `push_gate.py` over `impact.py` `changed()` | hook |
| Hub and directory-reader ceilings at push over each unit's newest record, classified before any cap | `hub-budget.toml` | `push_gate.py` over `impact.reader_counts` and `dir_reader_counts` | hook |
| Git-steering env scrub for impact's git calls and traced units | `lib/caller_env.txt` | `impact.py` `cleaned_env()`; `lib/host_env.sh`; root `conftest.py` | hook |
| No renewal of known failures in the change that fixes them; an expired entry excuses nothing, an unused one warns | `lib/tools/known-failures.toml` | `push_gate.py` | hook |

## Measures

Use the [check commands](SKILL.md#check) for coupling, readers, stale units and the suite budget.
The push hook supplies the work report the budget requires.
Only a timed run measures suite duration.
Use `cleanup tree` and `arch` to investigate hubs and hotspots.

## Tools, scripts and skills by property

The same enforcement by tool; scope is language-specific unless stated.
`tests/repo/control_map_test.py` fails until every hook id and `lib/tools/` script has a row here.
Skills are procedures, never hooks.

| Tool | Automates / enforces | Scope | Force |
|---|---|---|---|
| `git` (`merge-base`, `merge-file`, `merge-tree`, `cat-file --batch`) | diff, merge and history primitives | any repo | hook (via scripts) |
| `pre-commit` | the hook table at commit, push and merge | any | hook |
| `gitleaks` (hook `gitleaks`) | no secret enters a commit | any | hook |
| `ruff` (hook `ruff`) | python lint; C901 feeds complexity | python | hook |
| `mypy` (hook `mypy`) | types, unannotated bodies | python | hook |
| `shellcheck` (hook `shellcheck`) | shell lint, warning tier | shell | hook |
| `selene` (hook `selene`) | Lua lint | lua | hook |
| `lib/tools/coupling.py` (hooks `coupling`, `coupling-bundle`) | NCCD, loops, fan-out, first cross-folder read; `--advisory` cites file and line; packet freshness | path reads in py/sh/lua/ps/js/ts/toml/yaml/json; vendored single-file use: `ADOPTION.md`, `tests/tools/adoption_proof_test.py` | hook + measure |
| `lib/tools/edit_check.py` (hooks `edit-check`, `edit-check-shell`, `edit-check-moved`, `edit-check-bundle`) | changed-line lint, new loops, stale references; bundled by `coupling_bundle.py` | coupling's readers | hook (report) |
| `lib/tools/import_closure.py` (hook `import-closure`) | no test tree wider than its base | python imports | hook |
| `lib/tools/complexity_ratchet.py` + `lib/tools/js_complexity.py` (hook `complexity-ratchet`) | no function over complexity 10, no module past its line ceiling | python C901; JS by hand lexer | hook |
| `lib/tools/contention.py` (hook `contention`) | a new shared interface or loosened cap needs a split plan | hub-budget TOML | hook |
| `lib/tools/package_gate.py` (hook `coupling-against`) | package ceilings and cycles | pushed and merged trees, including handoffs | hook |
| `lib/tools/push_gate.py` (hook `push-gate`) | no stale unit or over-ceiling hub; Docker-down excusal | any (records) | hook |
| `lib/tools/wip_guard.py` | skips the wrapped pre-push hook for a `wip/` handoff ref; merging is still judged in full | pre-push hook `suite-budget` | hook (wrapper) |
| `lib/tools/unified.py` | one hunk header/body definition | git diff text | inside tools |
| `lib/tools/impact.py` (hooks `test-impact-catch-up`, `impact-bundle`) | blast radius, whole-file reads and directory listings, prove, reader counts, preflight, bundled by `coupling_bundle.py` | any language | hook + measure |
| `lib/tools/hub_budget.py` | derived hub counts, no stored classified counts | hub-budget TOML | measure |
| `lib/tools/managed_merge.py` | rechecks a merge candidate and submits the checked head | any | hook (merge) |
| `lib/tools/merge_queue.py` | validates a PR batch on one tree without merging remotely | git + gh | procedure |
| `lib/tools/impact_packet.py` | refreshes both impact copies and checks proposed merges against their chapters | `coupling_bundle.py` | procedure |
| `lib/tools/mutation.py` | mutant verdicts (killed/survived/invalid/timeout/inconclusive) always with denominators; readers from test-impact records, baseline-gated so a failing-unmutated command proves nothing | any language (records) | measure |
| `lib/tools/merge_base.py` | main-side parent for merge-of-main ratchets | git | inside ratchets |
| `lib/tools/ancestor_audit.py` | merged PRs whose commit is off the default branch | any | measure |
| `lib/tools/tidy.py` | removes worktrees and branches whose work already reached origin's default branch; todo cleanup loads its guards so both refuse the same removals | git state | procedure |
| `lib/tools/gate_lock.py` | host-wide run slots | any | measure |
| `lib/tools/longrun_retention.py` | reports log bundles past retention | any | measure |
| `lib/tools/apply_prepush_guard.py` | keeps a hand-written pre-push hook ahead | git hooks | hook (install) |
| `utils/tools/terminal_bindings.py` (hook `terminal-bindings`) | each shortcut behaviour has a record or gap per target | terminal configs | hook |
| `obsidian/syntax_check.py` (hook `syntax-check`) | shipped configs parse | per-language parsers | hook |
| `skills/skillsmith/scripts/skill_audit.py` (hook `skill-audit`) | skills lint: frontmatter, refs, line and context budgets | skills markdown | hook |
| `skills/tdd/scripts/tdd.py` (hook `suite-budget`) | commented-out count and time ceilings only fall | any | hook + measure |
| `tests/scope.py` | blast radius before the run | any (records) | measure |
| `coverage` + `pytest`/`xdist` | test execution and optional coverage reports | python | measure |
| `vitest` + `@vitest/coverage-v8` | JS component tests and optional coverage reports | js/jsx | measure |
| `playwright` | browser journeys in real Chrome | any browser | measure |
| `gh` CLI | PR listing and merge mechanics | GitHub | procedure |
| `dt` (hook `dt`) | post-merge drift notice, fail-open | this repo | hook (notice) |
| skill `controls` | routes a change to its controls and evidence | any | judgment |
| skill `cleanup` | graph, hubs, hotspots, placement | any | judgment + measure |
| skill `tdd` | tiers, budgets, red-green | any | judgment |
| skill `verify` | claims checked against machine evidence | any | judgment |
| skill `pr-review` | adversarial review against the standard catalog | any | judgment |
| skill `spec` | seams and acceptance before code | any | judgment |
