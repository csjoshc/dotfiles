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
| NCCD under the ceiling, target shape 1.0 | `suite-budget.toml`, `standards/MODULARITY.md` | `lib/tools/coupling.py --against` | hook |
| No new loop between folders, or between files of one folder | `lib/tools/coupling.py` docstring | `lib/tools/coupling.py --staged` | hook |
| No link that leaves a folder reading more than three others | `lib/tools/coupling.py` docstring | `lib/tools/edit_check.py` | hook (report) |

## Tests and gates

| Control | Home | Script or gate | Enforced |
|---|---|---|---|
| A test is tiered by its cost, not its subject | `tdd/TEST_CRAFT.md` | none | judgment |
| Blast radius is measured before the run | `tests/scope.py`, `lib/tools/impact.py` | `tests/scope.py --paths` | measure |
| A unit reruns when its inputs change, and only then | `tests/test-impact.toml` | `lib/tools/push_gate.py` | hook |
| Fast tier stays under its seconds ceiling | `suite-budget.toml` | `tdd --budget suite-budget.toml --runner tests/run.sh fast` (manual run) | measure |
| The commented-out count may only fall | `suite-budget.toml` | `tdd --budget suite-budget.toml budget` | hook |
| A folder PR adds at most 2 s to its slowest suite | `suite-budget.toml`, `AGENTS.md` | `tdd --budget suite-budget.toml --runner tests/run.sh strict` before merge | measure |
| Board UI smoke for a change under `av/web/src/` | `tests/test-impact.toml` | `lib/tools/managed_merge.py` | hook |
| A known failure carries a reason and a `review_by` date | `lib/tools/known-failures.toml` | `lib/tools/push_gate.py` | hook |
| Work budgets beside seconds | `suite-budget.toml` | `tdd --budget suite-budget.toml budget` hook | hook |
| Preflight refuses before units | `[preflight]` in `tests/test-impact.toml` | `lib/tools/impact.py` | hook |
| Docker-down excusal, probe-bound, dated | `lib/tools/known-failures.toml` | `lib/tools/push_gate.py` | hook |
| A rule that must always hold is a hook | `shared/HOOK_PRINCIPLES.md` | none | judgment |

## Measures

| Number | Script | What it answers |
|---|---|---|
| CCD, NCCD | `python3 -B lib/tools/coupling.py` | how far the folder graph is from a tree |
| Loops, fan-out, first cross-folder read | `lib/tools/edit_check.py`, `coupling.py --staged` | what a diff adds to the graph |
| Readers per path | `python3 -B tests/scope.py --paths` | how many test files and functions a change reaches |
| Stale units | `test-impact stale` | which units this checkout's change reruns, grouped by input with counts; `--full` names each |
| Work report | `test-impact work` | units/covered/cold/stale/smeared JSON for a tree |
| Suite seconds and cases | `tdd --budget suite-budget.toml --runner tests/run.sh fast`, `tdd --budget suite-budget.toml budget` | what the loop costs |
| Hubs, leaves, depth hotspots | `cleanup` (`tree`, `arch`) | where to place work so its body is small |

## Tools, scripts and skills by property

The same enforcement by tool: what it automates, its languages, and whether it blocks or only
advises. `Scope` is the honest column: a tool is language-specific unless stated, and gaps it
exposes (no agnostic complexity) are the buy-versus-build list.

`tests/repo/control_map_test.py` fails until every pre-commit hook id in `.pre-commit-config.yaml`
and every script in `lib/tools/` has a row here, so this table cannot quietly rot. Skills are
listed where they carry a clean-code procedure; they are procedures an agent follows, never
hooks - the test does not cover them.

| Tool | Automates / enforces | Scope | Force |
|---|---|---|---|
| `git` (plumbing: `merge-base`, `merge-file`, `merge-tree`, `cat-file --batch`) | diff, merge and history primitives every gate below builds on | any repo | hook (through scripts) |
| `pre-commit` | runs the hook table below at commit, push and merge stages | any | hook |
| `gitleaks` (hook `gitleaks`) | secrets never enter a commit | any | hook |
| `ruff` (hook `ruff`) | python lint; its C901 scores feed the complexity ratchet | python | hook |
| `mypy` (hook `mypy`) | types, unannotated bodies included | python | hook |
| `shellcheck` (hook `shellcheck`) | shell lint at the warning tier | shell (not zsh) | hook |
| `selene` (hook `selene`) | Lua lint against `selene.toml` | lua | hook |
| `lib/tools/coupling.py` (hooks `coupling`, `coupling-against`) | NCCD against its ceiling, new loops, fan-out, first cross-folder read; `--advisory` explains cycles with file/line evidence and states partial reader coverage; packet freshness is checked by `coupling-bundle` before coupling runs | path reads in py/sh/lua/ps/js/ts/toml/yaml/json - agnostic by design; vendored single-file use in a foreign repo is documented in `ADOPTION.md` and proven by `tests/tools/adoption_proof_test.py` | hook + measure; advisory |
| `lib/tools/edit_check.py` (hooks `edit-check`, `edit-check-shell`, `edit-check-moved`, `edit-check-bundle`) | per-edit report: loops a diff adds, stricter lint on changed lines, stale moved-path references; the packet is bundled from the authored modules in `lib/tools/edit_check_pkg/` by `lib/tools/coupling_bundle.py` (hook `edit-check-bundle` runs `coupling_bundle.py --src lib/tools/edit_check_pkg --packet lib/tools/edit_check.py --check` with the other bundle checks, so a module edit without regeneration fails before coupling judges anything) | coupling's readers | hook (report) |
| `lib/tools/import_closure.py` (hook `import-closure`) | no test tree reaches more of the package than at its base | python imports | hook |
| `lib/tools/complexity_ratchet.py` + `lib/tools/js_complexity.py` (hook `complexity-ratchet`) | no function above complexity 10, no module growth past its line ceiling | python via Ruff C901; JS by hand lexer (known gap: no parser-backed scorer) | hook |
| `lib/tools/contention.py` (hook `contention`) | a new shared interface or loosened cap needs a split plan; caps only fall | hub-budget TOML | hook |
| `lib/tools/push_gate.py` (hook `push-gate`) | no push with a stale test-impact unit or an over-ceiling hub; probe-bound Docker-down excusal | any (record-driven) | hook |
| `lib/tools/unified.py` | the one hunk header/body definition read by impact, edit_check and the av diff renderer | git diff text | hook (inside tools) |
| `lib/tools/impact.py` (hook `test-impact-catch-up`) | blast radius: atime read tracing, staleness precision (no listing/stamp smearing; container launchers judge by file inputs + inside units), prove/scramble, reader counts, executed-line records, archive/restore, work report, preflight; the packet is bundled from `lib/tools/impact_src/` chapters by `lib/tools/coupling_bundle.py` (hook `impact-bundle` runs `coupling_bundle.py --src lib/tools/impact_src --packet lib/tools/impact.py --check` first, so a chapter edit without regeneration fails before impact judges anything) | reads: any language; executed lines: Python via coverage combine+json in the clone venv; JS/TS via Vitest coverage-final JSON; missing data keeps whole-file invalidation | hook + measure |
| `lib/tools/hub_budget.py` | derived hub counts; drops stored classified counts so branches stop colliding | hub-budget TOML | measure |
| `lib/tools/managed_merge.py` | rechecks a merge candidate's evidence and submits the checked head; board-UI smoke gate | any | hook (at merge) |
| `lib/tools/merge_queue.py` | validates a PR batch on one integration tree and resolves derived-budget conflicts by their own semantics; never merges | git + `gh` | procedure (plan only) |
| `lib/tools/merge_base.py` | the main-side parent a merge-of-main ratchet is judged against | git | hook (inside the ratchets, lazy-imported) |
| `lib/tools/ancestor_audit.py` | merged-ancestor audit: merged PRs whose commit is off the default branch | any | measure |
| `lib/tools/gate_lock.py` | host-wide run slots for longruns and container suites, so gates do not oversubscribe the host | any | measure (inside `longrun.sh`) |
| `lib/tools/longrun_retention.py` | reports log bundles past retention instead of growing the store unbounded | any | measure |
| `lib/tools/apply_prepush_guard.py` | keeps a hand-written pre-push hook ahead of the generated one at install time | git hooks | hook (install time) |
| `utils/tools/terminal_bindings.py` (hook `terminal-bindings`) | every shortcut behaviour has a record or a named gap in every terminal target | terminal configs | hook |
| `utils/tools/syntax_check.py` (hook `syntax-check`) | shipped configs parse (lua/ps/zsh/bash/js/json/toml/plist/yaml), so Windows/WSL breakage shows on the Mac | per-language parsers, optional ones skip | hook |
| `skills/skillsmith/scripts/skill_audit.py` (hook `skill-audit`) | the skills tree's own lint: frontmatter, refs, line budget | skills markdown | hook |
| `skills/tdd/scripts/tdd.py` (hook `suite-budget`) | commented-out test count and suite time ceilings may only fall | any | hook + measure |
| `tests/scope.py` | blast radius before the run: files and test functions a path reaches | any (record-driven) | measure |
| `coverage` + `pytest`/`xdist` (dev deps) | test execution and executed-line collection feeding impact records | python | measure |
| `vitest` + `@vitest/coverage-v8` (dev deps) | JS component tests and their coverage data | js/jsx | measure |
| `playwright` (dev dep) | browser end-to-end journeys against a real Chrome | any browser | measure |
| `gh` CLI | PR listing and merge mechanics the queue and managed merge drive | GitHub | procedure |
| `dt` (hook `dt`) | post-merge/post-rewrite drift notice, fail-open | this repo's setup | hook (notice only) |
| skill `controls` | routes each change to the controls above and collects their evidence | any | judgment |
| skill `cleanup` | dependency graph, hubs and hotspots; where new code belongs so its body is small | any | judgment + measure |
| skill `tdd` | test tiers, budgets and the red-green loop | any | judgment |
| skill `verify` | completion claims checked against machine evidence | any | judgment |
| skill `pr-review` | adversarial review against the coded standards catalog | any | judgment |
| skill `spec` | seams and acceptance agreed before code, so testability is designed in | any | judgment |
