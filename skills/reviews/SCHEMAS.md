# Review output schemas

Fenced-block contracts shared by `pr-review` and `cleanup`. A transcript that omits
a required block, or emits malformed content inside one, fails `reviews/validate.py`.

`REVIEW-FINDINGS`, `REVIEW-FIXED` and `REVIEW-LEDGER` bodies are JSON only: arrays for
findings and fixes, an object containing `ledger` for the ledger. Quote keys and values,
escape quotes and backslashes, encode newlines as `\n`. Comments, trailing commas and
YAML bodies are invalid. `REVIEW-PHASE-0` stays a Markdown table; `REVIEW-GATE` stays
one line.

`--skill evidence-review` checks a `/todo` evidence reviewer's message against
`shared/EVIDENCE_REVIEWER.md` instead: one `# VERDICT <id>:` line and
`# Evidence Review - <id>` section per ticket, a per-AC table with no empty Evidence
cell, `PASS` rows quoting a `state=` or exit line, and no `VERIFIED` over a `FAIL` or
`NO-EVIDENCE` row.

## Contents

- REVIEW-PHASE-0
- REVIEW-FINDINGS
- REVIEW-FIXED
- REVIEW-LEDGER
- REVIEW-GATE
- Source tags
- Severity levels
- Required block order

---

## REVIEW-PHASE-0

Used by `cleanup` only, before subjective critique; every row comes from a deterministic tool.

````markdown
```REVIEW-PHASE-0
| tool | rule | file | line | severity | status |
| ---- | ---- | ---- | ---- | -------- | ------ |
| ruff | F401 | src/auth.py | 4 | MEDIUM | OPEN |
| wc -l | file-size | src/ui/Dashboard.tsx | 847 | HIGH | OPEN |
```
````

Columns: `tool` (exact command or linter), `rule` (code), `file`, `line`, `severity`
(LOW | MEDIUM | HIGH | CRITICAL) and `status` (OPEN | RESOLVED | OVERRIDDEN, with an
override justified below the block). Only HIGH/CRITICAL rows must leave OPEN before the
phase-0 gate. LOW/MEDIUM hits may aggregate one row per `tool` + `rule`, `file` as a
count and `line` as `-`.

---

## REVIEW-FINDINGS

One row per rubric- or lens-derived finding; the block may split by category.

````markdown
```REVIEW-FINDINGS
[
  {
    "id": "F-001",
    "category": "Bug",
    "lens": "bug-hunter",
    "file": "src/api/user.py",
    "line": 142,
    "rule_code": "N/A",
    "severity": "CRITICAL",
    "source": "lens-derived",
    "checklist_score": "4/5",
    "status": "VALIDATED",
    "blocking": "yes",
    "evidence": "response.json()[\"user\"] dereferenced without checking status_code",
    "proof": "curl -X GET /users/0 returns 404; code path hits line 142 unconditionally",
    "suggested_fix": "guard with `if response.ok:` before `.json()`"
  }
]
```
````

Use `[]` with no findings. Required fields:

- `id` — stable per run (`F-001`, ...).
- `category` — Bug | Error Handling | Standards | Test Gap | Scope | Layer | Redundancy | Modularity | Operational Hygiene | Architectural Drift.
- `lens` or `rubric_code` — the specialist or rubric dimension that produced it.
- `file`, `line` — concrete location in changed code (pr-review) or codebase
  (cleanup); `line` is a JSON integer.
- `rule_code` — the Standards lens's quoted code; `N/A` otherwise.
- `severity` — LOW | MEDIUM | HIGH | CRITICAL.
- `source` — tool-flagged | lens-derived | rubric-derived | user-confirmed.
- `checklist_score` — `N/M` matching the lens threshold; `N/A` for cleanup.
- `status` — VALIDATED | DISMISSED | DEFERRED. In pr-review, DEFERRED is pre-existing
  debt outside the change, with a follow-up in `suggested_fix` when warranted; a fixed
  finding stays VALIDATED as historical evidence and is listed in `REVIEW-FIXED`. In
  cleanup, DEFERRED means a finding moved to a follow-up ticket.
- `evidence` — literal code or behavior quote.
- `proof` — see the proof requirement below.
- `suggested_fix` — concrete remediation. For Architectural Drift and Layer it must
  eliminate the quoted evidence pattern, not rename, relocate or wrap it.
- `blocking` (pr-review, every VALIDATED finding) — `yes` only for a defect the PR must
  not merge with: a bug, data loss, a security hole or a broken contract. Style, naming,
  redundancy and refactors are `no`. Only blocking findings start another round.

Optional: `instances` (every `path:line` where the class occurs), `disposition`
(FIX | ESCALATE | DEFER), `recheck: skipped` when the independent re-check could not
run (caps confidence at MEDIUM), and `decidable_at` (design | diff | both, required for
Architectural Drift).

### Proof requirement (structural findings)

`proof:` is required for CRITICAL, Architectural Drift, and Layer at HIGH/CRITICAL. Proof is one of:

- a path inside the reviewed repo, verifiable on disk: with `--repo <root>` every
  path-shaped token must exist under the root, and `path::NAME` must name something in
  that file. Proofs with no on-disk artifact (CI URLs, log excerpts) earn a note, never
  an error,
- a failing test name with file path,
- a log snippet with a timestamp and file/line, or a linked CI job URL,
- for Layer: a concrete import edge, cycle or layer-map excerpt, as in `madge --circular`
  output showing the forbidden edge.

For a fixed finding, retain the original proof before the fix. If its paths no longer
exist, keep it in `evidence` and use a timestamped verification excerpt for `proof`,
with no deleted path tokens. The final `--repo` check validates paths that still appear.

Narrative prose alone is not proof, and the validator blocks posting without it. The
Layer-HIGH extension covers ARCH-DEP-UP, ARCH-DEP-CYCLE, ARCH-DEP-LEAK,
ARCH-DEP-IO-IN-PURE and ARCH-BND-EAGER-INIT.

---

## REVIEW-FIXED

Used by `pr-review` only, when a disposition fixed findings. One row per fixed finding.

````markdown
```REVIEW-FIXED
[
  {
    "id": "F-001",
    "commit": "4d06a86",
    "verification": "example run under zsh, bash and sh reports exit=3; pre-commit and the skills suite exit 0"
  }
]
```
````

- `id` names a `REVIEW-FINDINGS` row with `status: VALIDATED`, listed once.
- `verification` says what was run on the fixed code and what it showed.
- `commit` is optional: a fix can stay uncommitted under a no-commit instruction.

`fixed_findings_resolve` rejects a row that breaks these rules. A transcript with no
fixes has no `REVIEW-FIXED` block.

---

## REVIEW-LEDGER

JSON object, emitted once at the end of every review response.

````markdown
```REVIEW-LEDGER
{
  "ledger": {
    "phase": "report",
    "findings_total": 12,
    "validated": 9,
    "dismissed": 2,
    "deferred": 1,
    "critical": 1,
    "confidence": "HIGH",
    "plan_present": true,
    "round": 1,
    "reviewed_sha": "4d06a86"
  }
}
```
````

Rules: `phase` is phase-0, phase-1 or report; `confidence` is LOW, MEDIUM or HIGH.
- `round` (1–3) and `reviewed_sha` (7–40 hex) are required for pr-review, not cleanup.
  `reviewed_sha` is `HEAD` when the round started, before its own fixes; the next round
  diffs from it, and `--prior` checks `round` rose by one and the sha moved.
- Counts are JSON integers; `plan_present` is a JSON boolean.
- `findings_total == validated + dismissed + deferred`.
- `confidence: HIGH` only if `phase == report`, the validator exits 0 and
  `plan_present: true`; without a linked plan the ceiling is MEDIUM. Use MEDIUM when the
  validator passes with warnings, LOW when it fails.
- `critical` counts CRITICAL validated findings; all carry `proof:`.
- `plan_present: true` means the PR body, linked tickets or branch held a plan/PRD
  artifact the lenses could compare against; `false` is legitimate but blocks HIGH.

---

## REVIEW-GATE

Single-line audit trail at every phase transition.

```
REVIEW-GATE: <from> → <to>. Criteria: [<c1>: met|not met — why]; [<c2>: ...]. Proceeding: yes|no.
```

Required: `phase-0 → phase-1` (cleanup only), `phase-1 → report` (both), and
`report → post` (pr-review only when posting was asked for, criteria including `validator exit 0`).
`Proceeding: yes` with an unresolved phase-0 row is malformed and blocks the validator.

---

## Source tags

Every finding carries exactly one:

| Source | Origin | Dismissal rule |
| --- | --- | --- |
| `tool-flagged` | Deterministic tool (ruff, eslint, madge, etc.) | `status: DISMISSED` + written override |
| `lens-derived` | pr-review specialist lens | only if `checklist_score` is below threshold |
| `rubric-derived` | cleanup rubric dimension (M1–M12, Tier A–I) | only with evidence the rubric does not apply |
| `user-confirmed` | user flagged/confirmed in session | not dismissible without user retraction |

---

## Severity levels

| Level | Meaning | Extra requirement |
| --- | --- | --- |
| LOW | Nit, style, minor | — |
| MEDIUM | Real issue, non-urgent | — |
| HIGH | Likely-broken or standards violation with impact | `proof:` for Layer and Architectural Drift |
| CRITICAL | Security, data loss, production outage risk | `proof:` for any category |

---

## Required block order

1. `REVIEW-PHASE-0` (cleanup only).
2. `REVIEW-GATE: phase-0 → phase-1` (cleanup only).
3. One or more `REVIEW-FINDINGS` blocks.
4. `REVIEW-GATE: phase-1 → report`.
5. `REVIEW-FIXED` (pr-review, only when findings were fixed).
6. `REVIEW-LEDGER`.
7. `REVIEW-GATE: report → post` (pr-review, only when posting was asked for, immediately before `gh api`).

Any deviation trips `reviews/validate.py`.
