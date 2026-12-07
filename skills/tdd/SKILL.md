---
name: tdd
description: "Red-green-refactor at agreed seams, including the Prove-It path for bugs, and the health of the suite it grows: speed, tiers, process budgets. Use when building or fixing something test-first, or when a test suite is slow, sprawling or flaky."
---

# Test-Driven Development (TDD) and suite health

## What a good test is

A good test checks behavior through a public interface and survives any refactor that keeps that behavior.
It reads like a spec: "user can checkout with valid cart" names a capability, not a mechanism.
Examples: [TESTS.md](TESTS.md).

## Anti-patterns

- **Implementation-coupled:** mocks internal collaborators, tests private methods, or verifies through a side channel (querying the database instead of the interface). The tell: a refactor with no behavior change breaks it.
- **Tautological:** the expected value is recomputed the way the code computes it (`expect(add(a, b)).toBe(a + b)`), so it passes by construction. Take expected values from an independent source: a known literal, a worked example, the spec.
- **Horizontal slicing:** all tests first, then all code. Bulk tests check imagined behavior and the shape of things, and you commit to test structure before you understand the code. Work in vertical slices: each test is a tracer bullet shaped by what the last cycle taught you.

More: [shared/TEST_ANTI_PATTERNS.md](../shared/TEST_ANTI_PATTERNS.md).

## What a good suite is

Four properties, each checkable in any language:

- **Hermetic, so parallel-safe.** A test writes only inside a temp root it created and reads nothing from the home directory or a global config: no network, no shared ports or sockets, no writes into the checkout.
  Then any order or parallelism gives the same result.
  A test needing a real service is integration: give each worker its own instance or suite.
  Prove it in parallel and in random order; a test that passes only serially has a hidden shared resource.
- **Checked like production code.** Tests live in a language the repo lints and type-checks, under the same gates, with a runner that reports each test by name.
  A counting gate gets the same proof: [TEST_CRAFT.md](TEST_CRAFT.md#suite-gates-and-ratchets).
  A hand-rolled `grep -q` harness turns a typo, unset variable or missing tool into a silent pass or one opaque failure.
- **Selectable.** Each test runs alone by path and name; setup lives in fixtures, never an earlier test, so the loop runs only what a change touches.
  A changed-files mode reruns the tests whose inputs changed; take the inputs from what each test read when it last passed (`test-impact`), not from a hand-kept map of paths to tests, which drifts and goes wide.
  Time the loop on a source edit, not a test-only edit: under such a map a broad `git/*` cover sent a one-file `git/tidy.py` edit to every shell suite and the 166 s skills run (https://github.com/csjoshc/dotfiles/pull/118).
- **Fast, budgeted in the processes a test starts.** Wall time is process starts, not CPU, so reviews count them.
  Figures: [TEST_CRAFT.md](TEST_CRAFT.md#fast-suites); levers by test type: [FAST.md](FAST.md).

Judgment and hybrid rules are dispositioned in the [Gate map](TEST_CRAFT.md#gate-map).

## A slow or sprawling suite

Apply the [testing strategy](../standards/ARCHITECTURE.md#testing-strategy) before retiring coverage, then take levers from [FAST.md](FAST.md) and figures from [TEST_CRAFT.md](TEST_CRAFT.md#fast-suites).

## Rules of the loop

- **Plan evidence first.** Apply the [testing strategy](../standards/ARCHITECTURE.md#testing-strategy) before adding a regression; use ticket ACs or the inline brief.
- **Red before green.** For changed behavior, write the failing test first, then only enough code to pass it, with no speculative features.
- **Prove the red.** Before claiming a cycle done, run `python3 ~/dotfiles/skills/tdd/scripts/red_first.py --worktree`.
  It fails any added or changed test that still passes on base code; `--help` has every shape (Python built in;
  vitest, jest and others via `--cmd ... {junit} {checks}`), the verdicts, and how to fix a flag. Read it once.
  Red-first distinguishes versions, not whether expectations are correct.
  Intentional preservation checks use the supported characterization exemption; do not weaken them to force a failure.
  For changed behavior, fix the assertion rather than exempting it; `WEAK` must be tightened or justified in the PR.
- **One slice at a time.** One seam, one test, one minimal implementation per cycle.
- **Run the cheap tier on every edit.** Mark the tests that start no process (`pure` here), not the costly ones, and keep a guard that fails a marked test when it starts one ([CI_CD.md](CI_CD.md#the-cheap-tier)).
- **Check local code quality.** Apply the [change-quality pass](../shared/CHANGE_QUALITY_PASS.md) before implementation, at the first green slice, and on the final diff; these are scope checkpoints, not full audits.
- **Refactor only on green**, as its own phase after the slices pass, running tests after each step.

## Test paths, dry-run, commits

- **Write the test to its permanent path immediately.** Never use `tests/tickets/` (deprecated staging area). The ticket's AC→Test table names the path; otherwise follow the repo's existing test layout.
- **Dry-run is not completion proof.** Tests default to non-dry-run; see [DRY_RUN.md](DRY_RUN.md).
- **Commit only when the user asks**, at proven call-stack boundaries; see [COMMIT_DISCIPLINE.md](COMMIT_DISCIPLINE.md).

Fallback layout when the repo has no convention (project AGENTS.md wins):

| Test type | Permanent committed path |
|---|---|
| Dockerfile / Helm / nginx / CI workflow regression | `tests/infra/test_<artifact>.py` |
| Documentation consistency | `tests/docs/test_<topic>.py` |
| Package unit/integration | `packages/<pkg>/tests/test_<module>.py` |
| E2E | `tests/e2e/` |

## Workflow

Phase detail, discovery halt and bug-fix procedure: [WORKFLOW.md](WORKFLOW.md). Read it before Phase 1.

Pick the path first:

- **Bug fix** - skip to the Prove-It steps below. No TOQ.
- **No ticket** (ad-hoc feature or change) - skip Phase 0. List up to 5 behaviors to test, in order, in chat; start once the user confirms (or right away if they already said go). Nothing is written to `.agent-local/tickets/`.
- **Ticket build** (a `.agent-local/tickets/*.md` is in scope) - run every phase below.

0. **Scoping (ticket builds).** Load [SCOPING.md](SCOPING.md); it produces the ranked Test Obligation Queue (TOQ) at `.agent-local/tickets/tdd/toq-<ticket-id>.yaml`. Signals are deterministic; the model only ranks and shapes. Reuse a fresh TOQ.
1. **Planning.** Present the TOQ (or the inline list) and have the user confirm, reprioritize or reject entries. A `/todo` builder proceeds unconfirmed. Caps: top 5 unit, 3 integration, 1 e2e per ticket; the rest is deferred, not discarded.
2. **Tracer bullet.** Take the top TOQ entry, write ONE test for its `done_when`, make it pass.
3. **Incremental loop.** One TOQ entry at a time, in score order. While iterating, run only `TOQ[i].target` plus its `existing_tests`; before Stage COMPLETE, run the ticket's Verify commands and the suites covering its files, never the full suite (that runs at most once per PR).
4. **Refactor** after all tests pass, running tests after each step. Candidates: [REFACTORING.md](REFACTORING.md).

A check over 30 s follows [LONG_RUNNING_CHECKS.md](../shared/LONG_RUNNING_CHECKS.md).

One coherent behavior per cycle, including its declared implementation and support files.
Pause for unexpected scope or contract expansion, not merely a second file; see the discovery halt in [WORKFLOW.md](WORKFLOW.md).

**Bug fixes:** write a test that reproduces the bug through the public interface. It MUST fail first; a passing reproduction is not a reproduction. Then fix, re-run, run the relevant suite. Steps: [WORKFLOW.md](WORKFLOW.md) (Prove-It pattern).

<!-- pattern: common-rationalizations -->
## Common Rationalizations

| Rationalization | Reality |
|---|---|
| "I'll add the test after the code works" | You won't. And tests written after the fact test implementation, not behavior. |
| "This change is too small to test" | Small changes accumulate. The test documents the expected behavior. |
| "Manual testing covered it" | Manual coverage doesn't persist. Tomorrow's change might break it silently. |
| "Mocking the DB is enough" | Mocked tests pass while real migrations fail. Integration > confidence. |

## Companion files

Read only when the situation matches:

- [SCOPING.md](SCOPING.md): Phase 0 for ticket builds, builds the TOQ
- [WORKFLOW.md](WORKFLOW.md): phase detail, coherent cycles, discovery halt, bug fixes
- [TESTS.md](TESTS.md): good/bad examples, red flags, naming, frontend and async/streaming patterns
- [TEST_CRAFT.md](TEST_CRAFT.md): FIRST, flaky tests, smells, coverage, doubles, integration/e2e, black-box techniques, pyramid
- [FAST.md](FAST.md): the pattern menu, then cost levers by test type
- [INTERFACE_DESIGN.md](INTERFACE_DESIGN.md): testable surfaces, interaction specs, Deps/Params/Payload, fractal companions
- [MOCKING.md](MOCKING.md) / [MOCK_CONTRACT.md](MOCK_CONTRACT.md): boundary mocks and canonical doubles; MOCK_CONTRACT is required when the red-step test introduces an external boundary mock
- [MUTATION.md](MUTATION.md): targeted checks when test sensitivity needs evidence
- [REFACTORING.md](REFACTORING.md): the refactor step after green
- [CI_CD.md](CI_CD.md): running tests locally or in CI
- [DRY_RUN.md](DRY_RUN.md): a test or run uses dry-run mode
- [COMMIT_DISCIPLINE.md](COMMIT_DISCIPLINE.md): committing finished work

Good-test, anti-pattern and loop rules adapted from mattpocock/skills (MIT).
