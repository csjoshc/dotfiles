# Review output schemas

Fenced-block contracts shared by `pr-review` and `cleanup`. A review transcript
that omits any required block, or emits malformed content inside one, fails
`reviews/validate.py`.

`REVIEW-FINDINGS`, `REVIEW-FIXED`, and `REVIEW-LEDGER` bodies are JSON only.
Use arrays for findings and fixes, and an object containing `ledger` for the ledger.
Quote string keys and values, escape embedded quotes and backslashes, and encode newlines inside strings as `\n`.
Comments and trailing commas are invalid; YAML bodies are not accepted.
`REVIEW-PHASE-0` stays a Markdown table and `REVIEW-GATE` stays a single line.

`--skill evidence-review` checks a `/todo` evidence reviewer's message (the output contract in `shared/EVIDENCE_REVIEWER.md`) instead:
one `# VERDICT <id>:` line and `# Evidence Review - <id>` section per ticket,
a per-AC table with no empty Evidence cell, `PASS` rows that quote a `state=` or exit line, and no `VERIFIED` over a `FAIL` or `NO-EVIDENCE` row.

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

Used by `cleanup` only. Emitted before any subjective critique. Every row comes
from a deterministic tool, not LLM judgment.

````markdown
```REVIEW-PHASE-0
| tool | rule | file | line | severity | status |
| ---- | ---- | ---- | ---- | -------- | ------ |
| ruff | F401 | src/auth.py | 4 | MEDIUM | OPEN |
| wc -l | file-size | src/ui/Dashboard.tsx | 847 | HIGH | OPEN |
```
````

Columns:

- `tool` — exact command or linter name (e.g., `ruff`, `eslint`, `ts-prune`).
- `rule` — rule code or short identifier the tool emits.
- `file`, `line` — location.
- `severity` — LOW | MEDIUM | HIGH | CRITICAL.
- `status` — OPEN | RESOLVED | OVERRIDDEN (with justification in the text below the block).
  Only HIGH/CRITICAL rows must leave OPEN before the phase-0 gate.
- LOW/MEDIUM hits may be aggregated: one row per `tool` + `rule`, `file` as a count (e.g. `37 files`), `line` as `-`.

---

## REVIEW-FINDINGS

Used by both skills for rubric- or lens-derived findings. One row per finding;
the block may be split into multiple blocks by category.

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

Use `[]` when there are no findings.
Required fields:

- `id` — stable per run (`F-001`, `F-002`, ...).
- `category` — Bug | Error Handling | Standards | Test Gap | Scope | Layer | Redundancy | Modularity | Operational Hygiene | **Architectural Drift**.
- `lens` or `rubric_code` — the specialist or rubric dimension that produced the finding.
- `file`, `line` - concrete location in changed code (pr-review) or codebase (cleanup); `line` is a JSON integer.
- `rule_code` — for Standards lens, the quoted rule code; `N/A` otherwise.
- `severity` — LOW | MEDIUM | HIGH | CRITICAL.
- `source` — tool-flagged | lens-derived | rubric-derived | user-confirmed. See *Source tags*.
- `checklist_score` — `N/M` matching the lens threshold (pr-review); `N/A` for cleanup rubric findings.
- `status` — VALIDATED | DISMISSED | DEFERRED. In `pr-review`, DEFERRED is pre-existing debt outside the change; name a follow-up in `suggested_fix` when warranted. A fixed finding remains VALIDATED as historical evidence and is identified in `REVIEW-FIXED`; it is not an open finding. In `cleanup`, DEFERRED denotes a finding moved to a follow-up ticket named in `suggested_fix`.
- `evidence` — literal code or behavior quote.
- `proof` — required when `severity: CRITICAL`, `category: Architectural Drift`, **or** (`category: Layer` **and** `severity: HIGH` or `CRITICAL`). See *proof requirement* below.
- `suggested_fix` — concrete remediation. For `category: Architectural Drift` and `category: Layer`, `suggested_fix` must eliminate the quoted evidence pattern — not rename it, relocate it, or wrap it behind a new parameter. A fix that preserves the violation's shape is the five-example failure mode the validator's `structural_findings_have_proof` check does not catch; reviewers must self-enforce.
- `blocking` (pr-review, required on every `VALIDATED` finding) — `yes` | `no`. `yes` only for a
  defect the PR must not merge with: a bug, data loss, a security hole or a broken contract. Style,
  naming, redundancy and refactors are `no`. Only blocking findings start another round.

Optional fields:

- `instances` - non-empty array of `"path:line"` or `"path:start-end"` strings: every place in the
  change where the finding's defect class occurs, so one fix covers them all (pr-review).
- `disposition` - `FIX` | `ESCALATE` | `DEFER` (pr-review, SKILL.md → Fix-first disposition).
- `recheck` - `skipped` (pr-review) when the independent re-check could not run for this finding;
  any skipped re-check caps the ledger's `confidence` at MEDIUM.
- `decidable_at` — `design` | `diff` | `both`. Signals whether the
  violation should have been caught at /challenge Phase 2 (`design`), is
  only visible post-code (`diff`), or both (policy at `design`,
  enforcement at `diff`). Required when `category: Architectural Drift`.

### Proof requirement (structural findings)

A finding must carry a `proof:` field when any of:

- `severity: CRITICAL` (any category)
- `category: Architectural Drift` (any severity)
- `category: Layer` with `severity: HIGH` or `CRITICAL`

Proof is one of:

- a path inside the reviewed repo, verifiable on disk: when the validator is
  run with `--repo <root>`, every path-shaped token in `proof:` must exist
  under the root and a `path::NAME` token must name something present in that
  file; proofs citing no on-disk artifact (CI URLs, log excerpts) cannot be
  verified offline and earn a note, never an error,
- a failing test name with file path,
- a log/transcript snippet with a timestamp and file/line,
- a linked CI job URL,
- for `category: Layer`: a concrete import edge, cycle, or layer-map excerpt that makes the violation reproducible — e.g. `madge --circular src/` output showing the forbidden edge.

For a fixed finding, independently verify and retain the original proof before
the fix. If its paths or symbols no longer exist, retain that historical proof
in `evidence` and use a timestamped verification log excerpt for `proof`, with
no deleted path tokens. Record the fix and its verification in `REVIEW-FIXED`.
The final `--repo` check then validates any paths that still appear in `proof`;
it does not independently verify log excerpts or historical evidence.

Narrative prose alone is not proof. The validator blocks posting
without it. The Layer-HIGH extension covers ARCH-DEP-UP,
ARCH-DEP-CYCLE, ARCH-DEP-LEAK, ARCH-DEP-IO-IN-PURE, and
ARCH-BND-EAGER-INIT — the architectural claims that benefit most
from reproducible evidence.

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

`fixed_findings_resolve` in `validate.py` rejects a row that breaks any of these.
A transcript with no fixes has no `REVIEW-FIXED` block.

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

Rules:

- `phase` is `phase-0`, `phase-1`, or `report`; `confidence` is LOW, MEDIUM, or HIGH.
- `round` and `reviewed_sha` are required for `pr-review`, not `cleanup`. `round` is a JSON
  integer from 1 to 3 (`pr-review` SKILL.md, Converge); `reviewed_sha` is the 7-40 character hex
  `HEAD` when the round started, before its own fixes. The next round diffs from it, and
  `validate.py --prior <previous transcript>` checks that `round` is one more and the sha moved.
- Counts are JSON integers; `plan_present` is a JSON boolean (`true` or `false`).
- `findings_total` counts rows across all findings arrays; `validated`, `dismissed`, and `deferred` count their respective statuses.
- `findings_total == validated + dismissed + deferred`.
- `confidence: HIGH` only if `phase == report`, validator exits 0, **and**
  `plan_present: true`. Without a linked plan, confidence ceiling is MEDIUM
  because architectural-drift findings cannot be fully assessed.
- Use MEDIUM when the validator passes with warnings; LOW when it fails.
- `critical` counts CRITICAL-severity validated findings; all must carry
  `proof:`.
- `plan_present: true` means the PR body, linked tickets, or branch
  contained a plan/PRD artifact that the lenses could compare against.
  `plan_present: false` is legitimate but blocks HIGH confidence.

---

## REVIEW-GATE

Single-line audit trail at every phase transition.

```
REVIEW-GATE: <from> → <to>. Criteria: [<c1>: met|not met — why]; [<c2>: ...]. Proceeding: yes|no.
```

Required transitions:

- `phase-0 → phase-1` (cleanup only; pr-review's pre-flight is a direct gate to lens phase).
- `phase-1 → report` (both skills).
- `report → post` (pr-review PR mode only; Criteria must include `validator exit 0`).

`Proceeding: yes` with any unresolved Phase 0 row = malformed, blocks the
validator.

---

## Source tags

Every finding carries exactly one source tag:

| Source | Origin | Dismissal rule |
| --- | --- | --- |
| `tool-flagged` | Deterministic tool (ruff, eslint, madge, etc.) | Dismiss only with `status: DISMISSED` + written override |
| `lens-derived` | pr-review specialist lens | Dismiss only if checklist_score below threshold |
| `rubric-derived` | cleanup rubric dimension (M1–M12, Tier A–I) | Dismiss only with evidence the rubric does not apply |
| `user-confirmed` | User flagged/confirmed in session | Not dismissible without user retraction |

---

## Severity levels

| Level | Meaning | Extra requirement |
| --- | --- | --- |
| LOW | Nit, style, minor | — |
| MEDIUM | Real issue, non-urgent | — |
| HIGH | Likely-broken or standards violation with impact | `proof:` field required for `category: Layer` or `category: Architectural Drift` |
| CRITICAL | Security, data loss, production outage risk | `proof:` field required (any category) |

---

## Required block order

Every review transcript ends with, in order:

1. `REVIEW-PHASE-0` (cleanup only).
2. `REVIEW-GATE: phase-0 → phase-1` (cleanup only).
3. One or more `REVIEW-FINDINGS` blocks.
4. `REVIEW-GATE: phase-1 → report`.
5. `REVIEW-FIXED` (pr-review, only when findings were fixed).
6. `REVIEW-LEDGER`.
7. `REVIEW-GATE: report → post` (pr-review PR mode only, immediately before `gh api`).

Any deviation trips `reviews/validate.py`.
