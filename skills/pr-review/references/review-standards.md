# review-standards

Coding standards for `pr-review`; each rule has a code to cite in review comments.

This is the review-time surface of the standards whose home is [`../../STANDARDS.md`](../../STANDARDS.md) (see its Authority map).
The topic files there are the source of truth: docstring rules (DC) track [`standards/DOCSTRINGS.md`](../../standards/DOCSTRINGS.md); testing and code organization (TS) track [`standards/ARCHITECTURE.md`](../../standards/ARCHITECTURE.md); module shape tracks [`standards/MODULARITY.md`](../../standards/MODULARITY.md).
Change the home topic file first, then the matching code here.

## Contents

- 1. Function Declarations (FN)
- 2. Data Access (DA)
- 3. Runtime & Language (RT)
- 4. Logging (LG)
- 5. Testing (TS)
- 6. Documentation (DC)
- 7. Code Hygiene (HY)
- 8. Naming Conventions (NM)
- 9. React & Frontend (FE)
- 10. Display & Formatting (DD)
- 11. Type Definition Files (TD)

---

## 1. Function Declarations (FN)

**FN-001 — Functions must match interface definitions**
Every new function in an implementation file has a matching signature in the corresponding type/interface/header definition file.

**FN-002 — No orphan top-level functions**
Functions are methods of a class, type or module, not standalone functions at file scope, except in type definition files or scripts.

**FN-003 — Destructure complex parameters early**
A function receiving an options/config/spec object destructures it on the first line after the signature.

**FN-004 — Avoid redundant data fetches**
Flag functions that query the same source more than once in one body.

**FN-005 — Spec/options parameter conventions**

- The options/spec parameter is last and named `spec` or `options`
- Spec types end in `Spec`; result types end in `Result`
- Untyped options carry docstrings describing fields, types and defaults

---

## 2. Data Access (DA)

**DA-001 — No unbounded queries**
Database or API fetch calls never use unlimited result sets.

**DA-002 — UI-driven limits**
Functions supplying UI grids/tables take the requested count from the UI, never a hard-coded limit.

**DA-003 — Externalize lookup tables when branches grow**
Mapping logic with more than three case branches over stable data (runtime × role × alias → ref, model_id → endpoint, error_code → message) lives in a structured data file (`.json` / `.yaml` / `.toml`), not in inline `case` statements, `match` blocks or dict literals in shell / Python / TS source.

The data file is the operator-visible surface: edits land there without touching dispatch logic, the schema lints independently, and diffs read cleanly in review.
Loaders fail loudly on a missing key, with the available-keys hint.

Bad:

```bash
catalog_source() {
  case "$1,$2,$3" in
    runtime-a,chat,model-x)         echo "registry-a/model-x:Q3_K_M" ;;
    runtime-b,chat,model-x)         echo "model-x:small" ;;
    # … 6 more cases
  esac
}
```

Good: `config/llm-catalog.json` holds the rows; the script reads it via `python3 -c 'json.load(...)'` and fails with "available aliases for <runtime>/<role>: …" on a miss.

---

## 3. Runtime & Language (RT)

**RT-001 — Target runtime compatibility**
Code matches the project's target runtime compatibility.

**RT-002 — Arrow functions for callbacks**
Arrow functions for callbacks unless the framework requires `this`.

**RT-003 — Avoid regular expressions**
If the project prohibits regex for security reasons, no regex at all.

**RT-004 — No hardcoded env-specific or cycle-coupled paths in production code**
String literals used as filesystem paths, artifact directories or proof roots in production code (not tests) come from environment variables or constructor arguments with a stable default, never from inline cycle slugs, gate IDs or ticket-named directories.

The failure mode is path rot: a `proof/gate-7-cycle/` constant works for one cycle and goes wrong, or merely confusing, once the gate is renamed or the ticket closes.
Test fixtures inside `tests/` are exempt: there the path *is* the test scope.

Bad:

```ts
const PROOF_DIR = "../proof/gate-7-cycle";
mkdirSync(PROOF_DIR, { recursive: true });
```

Good:

```ts
const PROOF_DIR = process.env.PROOF_DIR ?? "../proof/stack-smoke";
mkdirSync(PROOF_DIR, { recursive: true });
```

The default names the test scope, not the gate that birthed it, and the env var lets CI or orchestration override per cycle without editing source.

Also flag runtime-specific tokens baked into config filenames that should be runtime-agnostic, such as `agent.local-<vendor>.yaml` for a config whose only vendor-specific content is the current default `base_url`.
Rename to `agent.local.yaml` and let `LLM_RUNTIME` / `LLM_BASE_URL` carry the runtime distinction.

---

## 4. Logging (LG)

**LG-001 — Use the project logger**
Backend logging uses the designated project logger.

**LG-002 — Frontend logging**
Frontend components use the project's logging utility.

---

## 5. Testing (TS)

**TS-001 — Test coverage required**
Each new public/exported function has a corresponding test.

**TS-002 — Test file organization**
Project naming and location conventions for tests.

**TS-003 — Test data isolation**
Every test creates isolated data and avoids shared mutable state.

**TS-004 — Happy path + error path**
Both happy-path and error/edge-case tests.

**TS-005 — Specific assertions**
Assert count plus specific values, or error type/message.

**TS-006 — Cleanup after tests**
Tests clean up created data.

**TS-007 — No mock types**
Real project types, not invented mock/stub types.

**TS-008 — Test structure conventions (JavaScript / Jasmine)**

- One `describe`, one `beforeAll`, one `afterAll` per file
- Setup in `beforeAll`
- Store context on `this.ctx`
- Register/unregister spies correctly
- Wait for async queues after mutations

**TS-009 — Test structure conventions (Python / pytest)**

- Plain `def test_*` functions
- Module-level bootstrap fixture
- `try / finally` cleanup
- Descriptive plain `assert` messages

---

## 6. Documentation (DC)

**DC-001 — Docstring formatting**
Docstrings render descriptions cleanly in tooling.

**DC-002 — Parameter documentation style**
`@param` and `@return` descriptions are sentence fragments, first word capitalized, ending with a period.

**DC-003 — Untyped parameters**
Untyped parameters document expected fields, types and defaults.

**DC-004 — Docstrings explain *why*, not just label**
A docstring that references an internal artifact (ADR ID, design doc, spec, ticket) also explains the *rationale*: what the code does differently and why.
The label alone is unreadable to anyone without the artifact open.

ADR labels: `ADR-XXX` is a doc *filename* identifier, not a source-comment identifier.
Either drop the label and explain the rationale, or pair it with a stable pointer (`docs/ADR-XXX.md`) plus a one-sentence summary, so a cold reader need not chase the link.

Bad, label-drop:

```python
"""ADR-CHAT-1: ``POST /v1/chat`` returns ``text/event-stream``."""
```

The signature already shows the endpoint shape; the docstring adds a token the reader does not know.

Good, rationale-first:

```python
"""Single SSE chat endpoint.

``POST /v1/chat`` emits the locked event-name set
``{text, tool_start, tool_end, done}``. The prior trio (`/v1/chat` JSON,
`/v1/chat/full` JSON, `/v1/chat/stream` SSE) was collapsed into this one
route so the SPA has a single stable target and the SSE framing is
exhaustive.
"""
```

The reader now understands *why* without the ADR open.

Coverage: public surfaces (any exported function/class/module).
Internal helpers may be terser, but no bare label drops either.

---

## 7. Code Hygiene (HY)

**HY-001 — No dev-workstream artifact references in source comments.**

Source comments on a PR targeting `main` never reference internal development labels.
Forbidden patterns (case-insensitive):

- Ticket numbers: `ticket \d+`, `tickets \d+(-\d+)?`, "per ticket", "this ticket"
- Acceptance criteria: `AC-\d+`, `AC \d+`, `AC\d+`
- Gate IDs: `\d+G\d*`, `\d+A\d*`, `\(\d+G\)`, "demo gate"
- Slice IDs: `Slice \d+`, `slice-\d+`, `slice_\d+`
- Anti-pattern codes: `AP-\d+`
- Ticket-file paths: `\.agent-local/tickets/[^ )"]+`

These labels are temporary local artifacts that point nowhere from a public branch; they rot as soon as the slice ships.
When the rationale is load-bearing (a divergence from a core package, template or legacy implementation), replace the artifact reference with a stable pointer: an ADR path under `docs/`, an RFC URL, or a spec filename.
The remaining prose must pass `/caveman` (no fluff) and `/stop-slop` (no AI tells).

**Scope:** source-code files only (`.ts`, `.tsx`, `.js`, `.mjs`, `.py`, `.go`, `.rs`, `.java`, `.kt` and similar).
Comments include line comments, block comments, docstrings and JSDoc.

**Excluded (these legitimately reference the dev workstream):**

- `docs/ADR-*.md` and other ADR / RFC files under `docs/`
- Files under `.agent-local/tickets/`, `.agent-local/plan/`, `.agent-local/handoff/`: never committed.
  One in a PR diff is itself a HIGH finding (tracked-but-ignored pre-flight check in `review-operations.md`).
- Filenames or path-string literals containing `ADR-` or `RFC-` (`docs/ADR-divergence-slice-3.md` is a stable pointer, not an artifact)
- Test data fixtures and golden files

**Example violations:**

```python
# BAD: ticket reference in comment
"""Audit logger tests (ticket 250 / ADR-AUDIT-1)."""

# GOOD: stable ADR pointer only
"""Audit logger tests (see ``docs/ADR-AUDIT-1.md``)."""
```

```typescript
// BAD: AC code in comment
// Each row above has a vitest case asserting the error class (AC-2).

// GOOD: rationale only, no AC tag
// Each row is exercised by a forced-failure case in tests/flight-client.test.ts.
```

**HY-002 — Bundle cohesion**
Flag an options or spec bag that groups fields no single call site uses together.
Bundling unrelated fields only to shorten a signature or lower a count is metric gaming.
Exception: the grouping is the shape callers actually pass, so every field belongs together at a real call site.

**HY-003 — Metric-only moves**
Flag a move that changes only the path string or folder shape without moving the knowledge.
The test is whether knowledge moved, per the blast-radius standard in [TEST_CRAFT.md](../../tdd/TEST_CRAFT.md) (Blast radius).
Renaming, nesting or reshaping folders with the same readers and the same knowledge in place does not count as progress.

**HY-004 — Honest non-claims**
A change that moves structure without moving readers or the measure must say so in its PR.
Do not claim a fall the change did not produce.
A claimed fall carries the before and after numbers, per the suite-gates standard in [TEST_CRAFT.md](../../tdd/TEST_CRAFT.md#suite-gates-and-ratchets) (Suite gates and ratchets).

---

## 8. Naming Conventions (NM)

**NM-001 — Type/class names**
CamelCase with initial capital.

**NM-002 — Field/method names**
camelCase with initial lowercase.

**NM-003 — Acronyms as words**
Spell acronyms as words.

**NM-004 — No redundant prefixes**
Never repeat the type name in a field name.

**NM-005 — Verb conventions**

- `create` = persistent state
- `make` = in-memory instance
- `to` / `from` = conversion
- `as` = casting
- `is` = predicate methods
- `for` = lookup methods

**NM-006 — Singular vs plural**
Singular for one value, plural for collections.

---

## 9. React & Frontend (FE)

**FE-001 — One component per file**
Each React component lives in its own file.

**FE-002 — Styling**
Colocated SCSS, no inline styles, consolidated duplicate classes.

**FE-003 — Icons**
The project icon library, not inline SVG or HTML entities.

**FE-004 — Hooks and memoization**
Minimize hooks; explain why `useCallback` or `useMemo` is needed.

**FE-005 — Component documentation**
Comment interfaces, hooks and non-obvious logic blocks.

---

## 10. Display & Formatting (DD)

**DD-001 — Decimal rounding**
User-facing decimal metrics round to 2 decimal places in the backend unless another format is explicitly required.

---

## 11. Type Definition Files (TD)

**TD-001** — 2-space indentation, no tabs  
**TD-002** — Wrap lines at 120 characters  
**TD-003** — One blank line between declarations  
**TD-004** — Non-private types and fields need `/**` docs  
**TD-005** — Provide `finalVersion` and replacement with `@deprecated`  
**TD-006** — Prefer lambdas over loop blocks; lambda params last  
**TD-007** — Prefer member methods over static methods when the first arg is an instance
