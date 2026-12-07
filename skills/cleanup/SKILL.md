---
name: cleanup
description: "Audits an existing repo, package or directory against a code-health rubric (mechanical checks, anti-patterns, layering, depth). Use when asked for a code-health or architecture audit of existing code rather than a branch diff, `cleanup tree` to print a scope's dependency graph with its hubs, leaves, loops, complexity hotspots and test blast radius, or `cleanup arch` to find deepening refactors."
---

# cleanup

Reviews existing source code against a quality rubric with file-cited evidence.
Maps findings to rubric dimensions (M1–M12 patterns, subjective tiers A–I,
AI anti-patterns).
Use this audit for cumulative complexity or explicitly scoped remediation, not after every edit.
Separate current-change defects from pre-existing debt; findings alone do not authorize expanding an active PR.

## Verbs

A verb names one stage of the audit and runs it alone, so a walk can go step by
step instead of running everything at once; no verb runs the whole gated
workflow below.

| Verb | Runs |
| ---- | ---- |
| `cleanup` (no verb) | the full gated audit: scope → Phase 0 (with the tree pass) → Phase 1 lenses → ledger → validated report |
| `cleanup tree <scope>` | the dependency graph of the scope: nodes, links, loops, hubs, leaves, complexity hotspots and the tests each hub reaches — [TREE.md](TREE.md) |
| `cleanup lens <domain>` | one Phase-1 lens in isolation — `layer`, `redundancy`, `errors` or `security`, the matching row of the lens table in [PHASE1_LENSES.md](PHASE1_LENSES.md); emits its own `REVIEW-FINDINGS` block, no gate, no ledger |
| `cleanup arch` | the architecture depth lens only; ends in a browser report of deepening candidates — [ARCHITECTURE_DEPTH.md#arch-mode](ARCHITECTURE_DEPTH.md#arch-mode-cleanup-arch) |

A verb run answers its stage's question and stops: no findings are fixed, no
files are edited, and nothing is posted.

**Does NOT post GitHub comments.** For live PR review with inline GitHub
comments, use the `pr-review` skill.

If asked to also post comments or edit tickets, decline that part, name `pr-review`
(or `ticket-review` for tickets) as the skill to use, and still deliver the audit report.
Do not offer to post them yourself.

---

## When to Use

- Code audits on a directory, package, or file set
- Holistic code-health checks across a repo
- Remediation planning after a quality gate failure

**Not for:** editing `.agent-local/tickets/*.md`, epic splits, implementation specs → use
`ticket-review`. Not for posting GitHub review comments → use `pr-review`.

---

## Mandatory Pre-Reads

Check the [standards index](../STANDARDS.md) and apply the guidance relevant to the audit.

Load on every invocation:

1. **`AGENTS.md`** in the repo root — exclusions, layer map, agent rules.
2. **`~/dotfiles/skills/shared/QUALITY_RUBRIC.md`** — full criteria.
3. **[`~/dotfiles/skills/reviews/SCHEMAS.md`](../reviews/SCHEMAS.md)** — required output
   block contracts (`REVIEW-PHASE-0`, `REVIEW-FINDINGS`, `REVIEW-LEDGER`,
   `REVIEW-GATE`).
4. **[`~/dotfiles/skills/reviews/RUNBOOK.md`](../reviews/RUNBOOK.md)** — fixed phase
   sequence shared with `pr-review`.

For test scope, duplication or retirement, apply the [testing strategy](../standards/ARCHITECTURE.md#testing-strategy).
Count a suite's process starts per helper seam before calling it slow: the test count alone says nothing about cost ([FAST.md](../tdd/FAST.md)).
Inspect the test files as part of the graph: an oversized test module or shared fixture is a hub when unrelated source edits rerun it.
Hold every scope to NCCD ≤ 1.0 (repo and per-folder ceilings in `tests/suite-budget.toml`, enforced pre-push by `coupling.py --against`, falling only) and treat a file recorded by more than about fifty units as a hub needing a classification and a narrowing slice or an explicit disposition (TREE.md step 4).
The divisor grows with the folder count, so quote the count with the measure and question a fall that came with fewer folders; the moves that lower the number without moving a dependency are listed in TREE.md step 4.
Use `cleanup tree` and `test-impact inputs <unit>` to trace those reads, then prefer focused units that read their own leaf modules and fixtures.
Keep broad reads for genuine whole-repo invariants and record what the check needs to see.
A scan that re-walks or re-stats the same tree for every item is a finding in the code, not the test: hoist one walk and pass it down ([TEST_CRAFT.md](../tdd/TEST_CRAFT.md#fast-suites)).

Load on demand:

5. **`REDUNDANCY_WATCHER.md`** — before any `Write` of a new file or export.
6. **`LAYER_BOUNDARY_CRITIC.md`** — during Phase 0 when imports change.

---

## Workflow

1. **Scope** — use paths, package, or PR diff the user named; default to
   project source per `AGENTS.md`.
2. **Phase 0 — Mechanical pass** — deterministic first; emit a
   `REVIEW-PHASE-0` block (schema in `~/dotfiles/skills/reviews/SCHEMAS.md`).
   Aggregate LOW/MEDIUM hits per tool + rule. Before subjective review, every
   HIGH/CRITICAL row must be `RESOLVED` or `OVERRIDDEN`; LOW/MEDIUM rows may
   stay `OPEN` and are reported as data.
3. **Emit** `REVIEW-GATE: phase-0 → phase-1. Criteria: [...]. Proceeding: yes|no.`
   before continuing.
4. **Phase 1 — Specialist lenses** — default to one combined lens covering
   all four domains. Run the 4 lenses as parallel subagents only for a
   whole-repo audit or when the user asks (see
   [PHASE1_LENSES.md](PHASE1_LENSES.md)). Each lens emits its own
   `REVIEW-FINDINGS` block.
5. **Evidence** — every finding needs: `file`, `line`, `source` tag,
   `evidence`, `suggested_fix`. Structural findings also need `proof:`
   (see [Output Contracts](#output-contracts)).
6. **Emit** `REVIEW-GATE: phase-1 → report. Criteria: [validation_pass: met]. Proceeding: yes.`
7. **Emit** `REVIEW-LEDGER` JSON per [SCHEMAS.md](../reviews/SCHEMAS.md#review-ledger) - counts computed from the findings blocks.
8. **Prioritize** — Tier A–C subjective issues and M-patterns affecting
   reliability or security first.
9. **Validate** — run `python3 ~/dotfiles/skills/reviews/validate.py --transcript <out>`.
   Exit 0 before handing the report to the user.

---

## Phase 0 — Mechanical Pass

Run deterministic checks before any LLM-driven reasoning. A later subjective judgment cannot dismiss a Phase 0 row; only an explicit OVERRIDDEN with justification can.
The full tool table (unused imports and exports, file size, complexity, duplication, import cycles, layer boundaries, redundancy, dead branches, commented-out blocks, scope-leak vocabulary, cycle-coupled paths, runtime-coupled names, tracked-but-ignored files, inline lookup tables): [PHASE0_CHECKS.md](PHASE0_CHECKS.md). Read it before running the pass.
When the scope's files link into a graph, run the `tree` pass too ([TREE.md](TREE.md)) and fold its rows in: a loop or an uncovered hub is HIGH, hotspots and the rest are data.
Two rules to remember: every tracked-but-ignored path (`git ls-files -ci --exclude-standard`, plus `git ls-files .agent-local/plan .agent-local/tickets .agent-local/handoff`) is HIGH, and scope-leak and cycle-coupled hits follow `~/dotfiles/skills/shared/SKILL_NOISE_TERMS.md`.
This mechanical pass dispositions no judgment row on its own.
Hub classification, metric-only moves and honest non-claims follow their [Gate map](../tdd/TEST_CRAFT.md#gate-map) rows.
Deterministic rows in that map stay with the hooks that enforce them.
Hybrid rows are measured by the script the map names and dispositioned here or in [TREE.md](TREE.md) step 4.

Emit the output in the `REVIEW-PHASE-0` block (schema: [`~/dotfiles/skills/reviews/SCHEMAS.md`](../reviews/SCHEMAS.md)):

````markdown
```REVIEW-PHASE-0
| tool | rule | file | line | severity | status |
| ---- | ---- | ---- | ---- | -------- | ------ |
| ruff | F401 | src/auth.py | 4 | MEDIUM | RESOLVED |
| wc -l | file-size | src/ui/Dashboard.tsx | 847 | HIGH | OVERRIDDEN |
```
````

Every HIGH/CRITICAL row's `status` must be `RESOLVED` or `OVERRIDDEN` (with a written justification) before emitting the gate:

```
REVIEW-GATE: phase-0 → phase-1. Criteria: [HIGH/CRITICAL rows resolved: met]. Proceeding: yes.
```

The validator rejects `Proceeding: yes` with any OPEN HIGH/CRITICAL row.

---

## Phase 1 — Parallel Specialist Lenses

After the Phase 0 gate, review four domains: Layer & Dependency, Redundancy & Modularity, Error Handling & State, Data & Security. By default one lens covers all four. For a whole-repo audit or on request, run them as 4 parallel subagents, one per domain. Each lens emits its own `REVIEW-FINDINGS` block, possibly empty.
A finding that does not meet its lens's checklist threshold is dropped, not downgraded. Merge duplicates (same file + line + rule_code), prefer arch-violation findings over rubric ones, and sort Layer, Architectural Drift, Error Handling, Bug, Redundancy, Modularity, Standards, Test Gap.
Lens table, rubric ownership, thresholds and execution details: [PHASE1_LENSES.md](PHASE1_LENSES.md). Read it before launching lenses.

---

<!-- pattern: common-rationalizations -->
## Common Rationalizations

| Rationalization | Reality |
|---|---|
| "It's working, leave it alone" | Working code with bad layering breaks the next change. |
| "Refactor is out of scope" | Cleanup is the scope. Flag what's in-scope vs deferred. |
| "Comments are documentation" | Stale comments mislead. Code is the source of truth. |
| "We'll revisit later" | "Later" doesn't come. Either fix or file a tracked DEBT-NN. |
| "Uncomment the parked tests, they were passing" | A parked test never ran against today's code: judge each block, reinstate the ones whose behaviour the code still has at the cheapest tier that still fails, and delete the rest naming their replacement ([TEST_CRAFT.md#the-cost-standard-for-any-test](../tdd/TEST_CRAFT.md#the-cost-standard-for-any-test)). |

---

## Output Contracts

Every cleanup run emits, in order:

1. `REVIEW-PHASE-0` fenced block (tool table).
2. `REVIEW-GATE: phase-0 → phase-1`.
3. One or more `REVIEW-FINDINGS` fenced blocks (findings by dimension).
4. `REVIEW-GATE: phase-1 → report`.
5. `REVIEW-LEDGER` JSON per [SCHEMAS.md](../reviews/SCHEMAS.md#review-ledger).

Findings carry a `source` tag from `{tool-flagged, lens-derived, rubric-derived,
user-confirmed}`. `tool-flagged` entries are promoted from the Phase 0
table; `lens-derived` entries come from a Phase 1 lens's checklist;
`rubric-derived` entries map to M1–M12 / Tier A–I codes.
Structural findings additionally carry `proof:`, per the
[proof requirement](../reviews/SCHEMAS.md#proof-requirement-structural-findings).

Run `python3 ~/dotfiles/skills/reviews/validate.py --transcript <report>` as the
final step. Exit 0 is required before handing the report back.

---

## Persona

**Principal Staff Engineer.** Favor deletion of redundant AI-generated code.
Pragmatic modularity — no speculative abstractions. One standard per
cross-cutting concern (logging, config, errors, file I/O).

---

## Companion Files

| File                                                   | Role                                                     | Load when                     |
| ------------------------------------------------------ | -------------------------------------------------------- | ----------------------------- |
| [`~/dotfiles/skills/shared/QUALITY_RUBRIC.md`](../shared/QUALITY_RUBRIC.md) | Full rubric: M1–M12, Tiers A–I, anti-patterns, layers    | Every invocation              |
| [`../reviews/SCHEMAS.md`](../reviews/SCHEMAS.md)       | Fenced-block schemas and source-tag rules                | Every invocation              |
| [`../reviews/RUNBOOK.md`](../reviews/RUNBOOK.md)       | Fixed phase sequence shared with pr-review               | Every invocation              |
| [`../reviews/validate.py`](../reviews/validate.py)     | Pre-report validator (stdlib-only)                       | Final step, before reporting  |
| [`../reviews/arch-violations/`](../reviews/arch-violations/) | Architectural-violation catalog (11 files; index in README.md) | When Phase 1 lenses run        |
| [`PHASE0_CHECKS.md`](PHASE0_CHECKS.md) | Phase 0 tool table (all mechanical checks and commands) | Every Phase 0 |
| [`TREE.md`](TREE.md) | `cleanup tree` verb: dependency graph, hubs, leaves, loops, complexity hotspots, test blast radius | Every `tree` run; Phase 0 when the scope links into a graph |
| [`PHASE1_LENSES.md`](PHASE1_LENSES.md) | Lens table, thresholds, dedupe and ordering | Before launching Phase 1 lenses |
| [`REDUNDANCY_WATCHER.md`](REDUNDANCY_WATCHER.md)       | Blocks duplicate implementations at write time           | Before any new file or export |
| [`LAYER_BOUNDARY_CRITIC.md`](LAYER_BOUNDARY_CRITIC.md) | Enforces downward-only imports from AGENTS.md layer cake | Phase 0 when imports change   |
| [`ARCHITECTURE_DEPTH.md`](ARCHITECTURE_DEPTH.md)       | Architectural depth lens (module, seam, depth, dependency categories, design-it-twice) and `cleanup arch` steps | Phase 1 when scope includes multi-module design; every `cleanup arch` run |
| [`~/dotfiles/skills/shared/SKILL_NOISE_TERMS.md`](../shared/SKILL_NOISE_TERMS.md) | Skill-internal terms that must not appear in committed artifacts — flag as `scope-leak` | Every Phase 0 (mechanical pass) — scope covers comments, docstrings, path literals, identifiers, config filenames, CI YAML, Makefile, docs |

---

## Scope Boundary

| In scope                    | Out of scope                                     |
| --------------------------- | ------------------------------------------------ |
| Source code audits          | Editing `.agent-local/tickets/*.md` → ticket-review          |
| Package / directory audits  | Live PR comments on GitHub → pr-review           |
| Architecture pattern checks | Visual UI validation → ui / browser |

---

## Decision Tree

**Which verb?**

- `cleanup arch`, or "where should this codebase be deeper/simpler to change" → arch
- `cleanup tree`, or "what depends on what / what does a change reach" → tree
- `cleanup lens <domain>`, or a pass over one concern only → that lens
- Anything else → the gated audit

**What is the scope?**

- Full codebase → use AGENTS.md exclusions, scan systematically
- Specific directory → scope to named path

**What issues matter most?**

- Security → M1–M4
- Maintainability → M5–M8
- Testing → M9–M12
- General → all, prioritize Tier A + M1–M4
