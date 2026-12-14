# Review runbook

Fixed phase sequence that both `pr-review` and `cleanup` follow; only the content
inside each phase is model-generated.

## Contents

- Phase sequence
- Gate criteria
- Skill-specific deviations
- Validator invocation

---

## Phase sequence

```
phase-0 ──► phase-1 ──► report ──► post
mechanical  lens or     ledger     gh api
tools       rubric      + gate     (pr-review only)
   │           │           │           │
REVIEW-     REVIEW-     REVIEW-     validator
PHASE-0     FINDINGS    LEDGER      exit 0
   │           │           │           │
REVIEW-GATE REVIEW-GATE REVIEW-GATE  (pr-review only)
phase-0→1   phase-1→report report→post
```

### Phase 0 — mechanical pass

- **cleanup**: run the deterministic tool matrix (ruff, eslint, vulture, ts-prune,
  madge, jscpd, etc.) and emit `REVIEW-PHASE-0`; every row is `tool-flagged`.
- **pr-review**: run pre-flight `gh` and deterministic checks (build/typecheck,
  project lint, layer-boundary-critic if imports changed); findings are carried
  into lens review as `tool-flagged`.

Exit gate: `REVIEW-GATE: phase-0 → phase-1`, `Proceeding: no` while any HIGH or
CRITICAL row is OPEN; LOW/MEDIUM rows are reported, not gated.

### Phase 1 — lens or rubric application

- **cleanup**: apply rubric dimensions (M1–M12, Tier A–I); source tag `rubric-derived`.
- **pr-review**: launch the 7 specialist lenses with N-of-M checklist thresholds;
  source tag `lens-derived`.

Both skills validate each candidate finding (re-verify every YES criterion
independently) before admitting it. pr-review also runs the independent re-check in
`review-operations.md` → Local mode: a subagent on a different model, or fresh
context with no view of this session, re-derives each verdict and verifies proof
targets. An `OVERRULE` is recorded; a skipped re-check caps confidence at MEDIUM.

Exit gate: `REVIEW-GATE: phase-1 → report`, with `validation_pass: met`.

### Disposition (pr-review only)

Apply FIX, DEFER or ESCALATE per `pr-review` before reporting; record fixes in
`REVIEW-FIXED`, where a fixed VALIDATED row is historical evidence, not open. `cleanup`
reports without dispositions. pr-review re-reviews fixes in at most three rounds, each
on the delta only; the ledger records `round` and `reviewed_sha`.

### Report — ledger emission

Emit `REVIEW-LEDGER` JSON per [SCHEMAS.md](SCHEMAS.md#review-ledger). Compute counts
mechanically from the `REVIEW-FINDINGS` arrays and apply the schema's confidence rules.

### Post (pr-review only)

Only unresolved findings the user asked to post reach this phase. Before any `gh api` call, validate the
assembled transcript with the recipe in
`pr-review/references/review-operations.md` → Pre-post validation; post only on exit
0, then emit the final `REVIEW-GATE: report → post`.

---

## Gate criteria

| Gate | Must verify | Fails if |
| --- | --- | --- |
| phase-0 → phase-1 | No OPEN HIGH/CRITICAL rows in REVIEW-PHASE-0 | Any OPEN HIGH/CRITICAL without override |
| phase-1 → report | Every finding validated independently | Any VALIDATED without evidence |
| report → post | Validator exit 0 | Ledger malformed, missing proof, wrong block order |

---

## Skill-specific deviations

- `pr-review` skips the standalone `REVIEW-PHASE-0` block; pre-flight tool output is
  folded into lens findings with `source: tool-flagged`.
- `cleanup` skips `report → post` and ends at `phase-1 → report`; its default audit
  still emits the `REVIEW-LEDGER`, and `cleanup coherence` keeps its teach-back offer.
- `pr-review` skips `report → post` whenever nothing is posted (local or read-only remote); validate with `--local`.

---

## Validator invocation

Use the one recipe in `pr-review/references/review-operations.md` → Pre-post validation
(`--skill pr-review --repo <root>`, plus `--local` or `--prior` from round two). Exit 0
accepts; 1 prints a diagnostic per failed check. It never edits the transcript.
