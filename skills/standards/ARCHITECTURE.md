# Architecture decisions

## Contents

- API Pattern
- Authentication & Authorization
- Data Layer
- Testing Strategy
- Code Organization
- File Size Limits
- Fractal module layout (optional, library-style units)
- Module support set (when co-locating)
- Error handling (pass-through)
- Optional exported-function shape

## API Pattern
- **Default:** REST with JSON responses
- **Endpoint structure:** `/api/{domain}/{action}` or `/api/{resource}/{id}`
- **Error format:** `{error: string, details?: object}`
- **Status codes:** 200 (success), 201 (created), 400 (bad request), 401 (unauthorized), 403 (forbidden), 404 (not found), 409 (conflict), 422 (validation error), 500 (server error)

## Authentication & Authorization
- **Auth mechanism:** JWT via `Authorization: Bearer <token>` header
- **Session storage:** Stateless JWT (no server-side sessions)
- **Role-based access:** `is_admin` role for admin endpoints
- **Rate limiting:** 100 requests/minute per user (adjust per project)

## Data Layer
- **Database:** PostgreSQL (default), SQLAlchemy ORM
- **Migrations:** Alembic (Python) or Prisma (Node)
- **Connection pooling:** Use framework defaults unless performance requires tuning

## Testing Strategy
- **Backend:** pytest (Python) / Vitest (Node)
- **Frontend:** Vitest + React Testing Library
- **E2E:** Playwright (preferred) or Cypress
- **Coverage targets:** 80% line coverage for new code, 70% for refactors
- **Test structure:** Co-develop tests with implementation (TDD where specified)

Before another edge-case regression, name the owning responsibility and supported input space.
Check whether boundary validation or an existing repo, stdlib, platform or upstream implementation removes the special case without dropping supported behavior.
Test observable contracts, not internal structure.
Repeated setup may keep tests readable; duplicated behavior, policy and coverage still need review.

Retire code or tests only when a replacement covers each removed obligation and every consumer has migrated.
Prove preservation and failure detection with independent evidence: expected results from requirements, public contracts, worked examples or established behavior, not the implementation's own calculation.
Reuse effective checks; for consequential behavior, show that a representative scenario or targeted mutation detects a plausible failure.
Preservation checks may pass on both versions; test count and mutant kill rate are not substitutes for this evidence.
Keep unique coverage; expensive tests get a cost tier, not deletion merely for speed.
A gate that finds no entries fails closed unless empty is its documented contract.
Every new gate ships a planted-violation refusal test.
An empty scan is absence of evidence, not evidence of absence, until that test proves the gate can fail.
Stubs dispatch on the same inputs as the real dependency (argv, platform, env).
Every branch a PR claims needs a planted case on both sides (present/absent, refuse/pass).
A test that cannot fail when its branch is deleted does not pin it; mutation-check it before committing when cheap.
Every target a staged hook or gate command names - script, chapter directory, packet, config - must exist in the tree it runs against.
A missing target refuses; it never silently skips, and the pre-commit bundle entries name targets a test asserts exist.
Gate evidence counts only under the gate environment: longrun logs whose first `state=` line names the tree tested, gate config read from the base tree, and caller-env scrubbing in force.
Ambient-environment output, however plausible, is not evidence for a gate verdict.

## Code Organization

Repo-specific paths, budgets and gate commands live in the selected config file, never in packet code other repos copy alone.
A packet may name a path only as config data or a documented generic convention (a test tree, a decisions directory), never a home-absolute or this-repo-only literal.
The bundled `edit_check` and `coupling_bundle` packets carry a test asserting no `/Users/`, `~/dotfiles` or `av/` literal; other packets follow harness-first, folder by folder, with ceilings that only fall.

**Example backend structure:** Adapt to the project; no layout or pure layer is required by default.
```
src/
├── api/
│   ├── routes/      # HTTP endpoint handlers
│   ├── dto/         # Data transfer objects (Pydantic models)
│   └── helpers.py   # Shared helper functions
├── domain/          # Business logic; pure where needed
├── services/        # Orchestration, calls domain + infrastructure
├── config/          # Configuration loading
└── models/          # Database models
```

**Frontend structure:**
```
react-app/src/
├── components/  # Reusable UI components
├── pages/       # Route-level components
├── hooks/       # Custom React hooks
├── stores/      # State management (Zustand, Redux, etc.)
├── api/         # API client functions
└── types/       # TypeScript types
```

## File Size Limits
- **Soft limit:** 300 lines (proactively suggest refactoring)
- **Hard limit:** 500 lines (must refactor before merging)
- **Exceptions:** DTO files, generated code, test fixtures

## Fractal module layout (optional, library-style units)

When a unit is meant to be independently testable (or extractable), co-locate its support set rather than scattering types/mocks across shared buckets:

```
component/
├── interface.*     # owned types + contracts
├── guard.*         # runtime guards (+ guard tests)
├── mocks.*         # canonical factories / doubles for consumers
├── *.test.*        # unit behavior
├── component.*     # implementation
├── provides.*      # public exports (optional barrel)
└── *.integration.* # producer→subject→consumer when at a boundary
```

Prefer this when DI and consumer mocks matter; keep the simpler tree above for thin app code. Details: `tdd/INTERFACE_DESIGN.md`, `tdd/MOCKING.md`.

## Module support set (when co-locating)
For library-style or heavily DI'd units, keep interface/guards/canonical mocks/tests with the source file (see Fractal module layout above and `tdd/INTERFACE_DESIGN.md`). Do not orphan type-only tickets — attach type/guard edits to the first consuming source-file task.

## Error handling (pass-through)
- Prefer explicitly typed errors at boundaries.
- Do not swallow, store-and-forget, or rewrite errors into unrelated types to "keep going."
- Surface the original failure (or a typed wrap that **preserves** cause/context) so it can be fixed.
- One error value ≈ one specific failure mode.

## Optional exported-function shape (TypeScript / strict DI)
For new **exported** functions that must stay testable: split Deps / Params / Payload and return `Success | Error`. Internal helpers exempt; do not mass-convert existing code without a ticket.
