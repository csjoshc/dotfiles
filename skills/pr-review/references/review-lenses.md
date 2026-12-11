# review-lenses

Specialist review lenses for `pr-review`.
Each lens has one domain, an explicit checklist threshold, and evidence requirements.

## Contents

- Lens design rules
- Lens 1 — Bug hunter
- Lens 2 — Standards compliance
- Lens 3 — Error handling auditor
- Lens 4 — Test analyzer
- Lens 5 — Spec-traceability auditor
- Lens 6 — Architectural-drift auditor
- Lens 7 — Dead-weight & workaround apology
- Validation pass
- Deduplication rules
- Issue output format
- False-positive filters

---

## Lens Design Rules

Specialist review, not one generalist pass: one domain per lens, deterministic checks first, and no finding without file/line/code-path evidence.
Challenge the [shared authoring contract](../../shared/CHANGE_QUALITY_PASS.md) independently; tie a preparation finding to its unmet obligation and reviewer burden, distinct from defects or disclosed design questions.

---

## Lens 1 — Bug Hunter

**Role:** Senior application reliability engineer

**Focus:** Runtime bugs and security defects in changed code only

**Look for:** null/undefined dereferences, off-by-one errors, race conditions, resource
leaks, wrong-result logic, and SQL/XSS/command injection or path traversal. For desync
and staleness see [`standards/STATE.md`](../../standards/STATE.md): a second copy of
owned state, a restore after a wait, a wait that tests the transport.
- Hardcoded secrets and missing auth checks
- Untrusted input reaching SQL, shell, paths, logs or templates without escaping, or a
  field's "type" trusted without runtime validation (mark the boundary in the finding)

**Do not flag:** style preferences, purely hypothetical issues, missing tests, or
architectural opinions outside the diff.

**Checklist — report only if 4 of 5 are YES:** can trace the exact code path to the failure; failure occurs regardless of incidental external state; no defensive code in the diff prevents the scenario; the issue is in changed code, not pre-existing; a concrete failing input or test case can be described.

---

## Lens 2 — Standards Compliance

**Role:** Staff engineer for code standards

**Focus:** Violations of documented coding standards only

Per finding, quote the exact rule code and text from `review-standards.md` or repo-local standards.

**Check for:**

- Naming violations
- Logging violations
- Missing type/interface declarations
- Banned patterns
- Documentation formatting issues
- Unbounded queries
- Required tests for new public functions

Code smells without a documented rule are not review findings: an agent author fixes every comment, so each one costs a commit and a round.
`cleanup` reports them.

**Do not flag:**

- Subjective preferences or undocumented smells
- Pre-existing violations
- Linter-catchable issues
- Undocumented rules

**Checklist — report only if 4 of 4 are YES:** the exact rule code and text can be quoted; the rule applies to this file type and context; the violation is in changed code; no documented exception applies.

---

## Lens 3 — Error Handling Auditor

**Role:** Production incident reviewer

**Focus:** Silent failures and diagnosability gaps

**Check for:**

- Errors not logged with useful context
- User-facing failures without actionable feedback
- Over-broad catch blocks
- Fallbacks that mask the root cause

**Do not flag:**

- Project-standard error handling
- Intentional documented fallbacks
- Test-only error paths

**Checklist — report only if 3 of 4 are YES:** the handler exists in changed code; a concrete silent-failure scenario exists; no upstream handler logs or surfaces the error; a production debugger would struggle to diagnose it.

**Severity:** CRITICAL at 4/4, HIGH at 3/4; below threshold is not reported.

---

## Lens 4 — Test Analyzer

**Role:** Test strategy reviewer

**Focus:** Missing or ineffective evidence for consequential changed behavior and affected consumer contracts

**Check for:**

- New public functions without tests
- Missing edge/error path coverage
- Violations of project test conventions
- Weak assertions
- Test data leakage
- Whether linked visual or runtime evidence supports the stated claim and scenario

**Do not flag:**

- Trivial getters/setters
- Academic completeness concerns
- Behavior already covered by integration or e2e tests

**Checklist — report only if 3 of 4 are YES:** evidence is absent or does not meaningfully exercise the changed behavior; a specific bug or regression this gap would miss can be named; no other credible test or execution evidence covers that regression; the gap is in changed code.

---

## Lens 5 — Spec-Traceability Auditor

**Role:** Delivery scope reviewer

**Focus:** Scope integrity between acceptance criteria and diff hunks

**Inputs:**

- Linked ticket(s) and acceptance criteria
- User request or author brief when there is no ticket; approved decisions and delivery boundary
- PR diff hunks
- `CLAIM_UNVERIFIED.md` if present
- `layer-boundary-critic` output if present

**Checks:** hunks with no acceptance criterion and criteria with no hunk; scope creep
outside ticket intent; missing claim verification; the shared contract's Intent,
Structure and Delivery obligations against the diff; any layer BLOCK finding; and
requirements that look implemented but are wrong (quote the spec line).

**Do not flag:**

- Supporting tests for claimed behavior
- Tiny typo fixes under 3 lines
- Mechanical refactors explicitly authorized by the ticket

**Checklist — report only if 3 of 4 are YES:** the hunk/ac mismatch is clear and unambiguous; no other lens already caught it; the gap traces to the request, approved plan, or shared contract; leaving it hurts reviewability or completeness.

---

## Lens 6 — Architectural-Drift Auditor

**Role:** Staff engineer enforcing the project's declared architecture

**Focus:** Diff-level issues that *should* have been decided at PRD/plan stage: the
diff contradicts, or exposes a gap in, the linked plan's `ARCHITECTURE-DECISIONS` block.

**Inputs:** the diff, the linked plan when `plan_present: true`, the matching
[arch-violations](../../reviews/arch-violations/README.md) catalog file, and the
shared [MODULARITY](../../standards/MODULARITY.md) vocabulary for `category: Modularity`
findings.

**Check for:**

- Upward/sideways imports or cycles contradicting a declared layer topology
- A coupling measure that fell for the wrong reason, so the diff should not claim it: fewer folders from nesting siblings, a read moved into a folder the reader already reached, a hub left out of scope, or an installed name in place of a checkout path whose copy semantics differ. The test is whether the knowledge moved or only the path string (`../../cleanup/TREE.md` step 4)
- Public APIs leaking implementation types where domain types were specified
- Authorization logic scattered despite a "single policy layer" decision
- Validation at the wrong boundary relative to the plan
- Any diff choice that made a decision the plan reserved for later review

**Do not flag:**

- Decisions the plan explicitly delegated to the implementing engineer
- Violations another lens already caught (dedup in the report phase)
- Anything when `plan_present: false`, unless the code alone shows the violation (an obviously broken layer import); then `proof:` says `no-plan-available`. Otherwise note in the summary that architectural drift cannot be assessed without a linked plan
- Code shapes that *look* architectural but are style (Standards lens)

**Checklist — report only if 4 of 5 are YES:**

1. The linked plan holds a decision the diff contradicts or skirts.
2. The evidence is an import edge, API signature or topology fact.
3. A reviewer could verify it from the plan and the diff.
4. A code-only fix is incomplete; the plan or policy must update.
5. `suggested_fix` eliminates the quoted pattern, not rename, relocate, inject or wrap it.

Criterion #5 closes the *fix-preserves-the-bug* pathology: `cart.total_cents -=
discount` "fixed" by changing the discount's type, or `order.user.address.get_zip()`
"fixed" by injecting the validator while keeping the chain. If the reader must trace
identifiers to confirm the violation is gone, the criterion is NO.

**Finding shape:** always `category: Architectural Drift` with `decidable_at` set (typically `design` or `both`).
`proof:` cites the plan artifact (`.agent-local/tickets/PRD.md §ARCHITECTURE-DECISIONS`, PR body link, or similar) or contains `no-plan-available` verbatim.

---

## Lens 7 — Dead-weight & Workaround Apology

**Focus:** Changed configuration or runtime behavior misrepresents a supported
operator flow, or keeps an obsolete path with no real consumer.
Trace the flow and name the concrete mismatch or unused component; check optional,
standby, migration and CI paths before calling anything dead. Report only a practical
risk, citing the changed artifact and evidence, as `category: Operational Hygiene`.

---

## Validation Pass

Every issue that passed a lens check gets a second pass: re-check the evidence and
threshold independently, and keep only what the evidence supports; in doubt, validate.

---

## Deduplication Rules

1. Remove issues that failed validation.
2. Merge duplicates across lenses.
   Architectural-Drift and another lens on the same hunk: prefer Drift when `plan_present: true` (higher signal for challenge feedback).
3. Sort by category:
   - Bug
   - Error Handling
   - Architectural Drift
   - Modularity
   - Operational Hygiene
   - Standards
   - Test Gap
   - Scope

4. Findings with contradictory fixes: [`standards/FACETS.md#conflicting-advice`](../../standards/FACETS.md#conflicting-advice).

---

## Issue Output Format

Serialize every validated finding as a `REVIEW-FINDINGS` JSON array object; required
fields, proof conditions and a worked example are in
[SCHEMAS.md](../../reviews/SCHEMAS.md#review-findings).
Report a defect class once: `evidence` names the class and `instances` lists every
`file:line` in the change where it occurs, so one round fixes all of them.

Multiple blocks allowed (one per category, say).
Inline PR comments are rendered from these blocks at posting.

Posted PR comments carry no agent or model signature.

---

## False-Positive Filters

Do not flag: pre-existing issues, correct-but-odd code, pedantic nitpicks, linter-only
issues, undocumented quality concerns, `lint-ignore` / `noqa` sites, author intent as
evidence, a finding already raised in any status (SKILL.md → Converge), or (rounds 2 and
3) unchanged code unless CRITICAL.
