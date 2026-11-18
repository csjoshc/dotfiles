# Phase 0 Mechanical Checks

Every Phase 0 finding is non-negotiable; a later subjective judgment cannot dismiss it.
Schema for the emitted block: [`~/dotfiles/skills/reviews/SCHEMAS.md`](../reviews/SCHEMAS.md).

| Check                      | Python                                 | TypeScript/JS                               |
| -------------------------- | -------------------------------------- | ------------------------------------------- |
| Unused imports/vars        | `ruff check --select F401,F841`        | `npx eslint --rule 'no-unused-vars: error'` |
| Unused exports             | `vulture --min-confidence 80`          | `npx ts-prune`, `npx knip`                  |
| File size                  | `wc -l` vs 300/500 thresholds          | same                                        |
| Cyclomatic complexity      | `ruff check --select C901` (this repo) else `radon cc -n C` (>10 = refactor) | `npx complexity-report`                     |
| Duplication                | `jscpd .` (>5% = consolidate)          | same                                        |
| Import cycles              | `python3 -B skills/hooks/coupling.py <folder>` (this repo) else `pycycle` / `importlinter` | `npx madge --circular` |
| **Dependency topology**    | the `tree` pass ([TREE.md](TREE.md)): hubs, leaves, loops, hotspots — promote its HIGH rows here | same |
| **Test blast radius**      | `python3 -B tests/scope.py --paths <paths>`; `test-impact radius` (this repo) else the repo's impact map — a hub nothing reads is HIGH | same |
| **Layer boundaries**       | delegate to `LAYER_BOUNDARY_CRITIC.md` | same                                        |
| **Dead code / redundancy** | delegate to `REDUNDANCY_WATCHER.md`    | same                                        |
| Dead branches              | `# pragma: no cover` without reason    | `istanbul ignore` without reason            |
| Commented-out blocks       | `grep -En '^\s*(#\|//)[^!]'`           | same                                        |
| **Scope-leak vocabulary**  | `git grep -nE '(ADR-[A-Z0-9-]+\|T-[0-9]{3,}\|FR-[0-9]+\|NFR-[0-9]+\|RISK-[0-9]+\|IG-[0-9]+G[0-9]*\|[0-9]+G[0-9]+\|Slice [0-9]+\|Constitution P[0-9]+\|AP-[0-9]+)' -- '*.py'` (extend to docstrings) | `git grep -nE '<same>' -- '*.ts' '*.tsx' '*.js' '*.mjs' '*.sh'` |
| **Cycle-coupled paths**    | `git grep -nE '"[^"]*(proof\|evidence)/[^"]*[0-9]G[0-9]+' -- '*.py'` | `git grep -nE '"[^"]*(proof\|evidence)/[^"]*[0-9]G[0-9]+' -- '*.ts' '*.tsx' '*.sh'` |
| **Runtime-coupled names**  | filename grep: `find . -name '*-vendora.*' -o -name '*-vendorb.*' -o -name '*-openai.*'` (exclude `tests/` and explicit runtime-tagged fixtures) | same |
| **Tracked-but-ignored**    | `git ls-files -ci --exclude-standard` plus `git ls-files .agent-local/plan .agent-local/tickets .agent-local/handoff`; every path either prints is HIGH, ignore rule or not | same |
| **Inline lookup tables**   | `grep -cE '^\s*(case\|match)\b\|=> *["'\'']' <file> | awk '$1>3{...}'` — branches > 3 should externalize per `DA-003` | same |
