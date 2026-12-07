---
name: verify
description: "Checks completion claims against tests, UI proof and runtime evidence. Use when reporting completion or opening a PR."
---

# verify

Catches false completion claims before they reach the user.
Every "done" must be backed by machine-checkable evidence.
If evidence is missing, qualify the claim and report the gap; missing proof does not block a PR.

## When to invoke

Always, before:

- Reporting "task complete" to the user
- Running `pr-create`
- Closing out a `spec` cycle or a `/todo` ticket
- Preparing validation evidence for a PR
- Checking off an AC

Skip only for documentation-only edits (`.md`, `.txt`).
Rename- or move-only diffs may skip behavior tests but still need the source-scope and referrer checks below.

## Evidence requirements

Determine the change type by reading the diff, then apply the matching row.
For source changes, also check the author's final account and evidence against the [shared contract](../shared/CHANGE_QUALITY_PASS.md), using the full pending diff including untracked source.
Reuse a current pass for the same diff and scope; this is not a second full code review.
An unresolved material scope expansion or an incomplete migration is a gap.
Separate verified implementation claims from review readiness under the contract's review budget.

Evidence from a long-running command is its log and exit code per [LONG_RUNNING_CHECKS.md](../shared/LONG_RUNNING_CHECKS.md), not the author's summary.
Reuse or re-run it by the rule in [EVIDENCE_REVIEWER.md](../shared/EVIDENCE_REVIEWER.md#2-ac-by-ac-verification) step 2.

### The one safety fact

Name the single fact the change's safety depends on, in one sentence.
Prove it by running the real code, not by citing the line it lives on; rank the proof by [these levels](references/safety-fact.md), and say where it stopped.
A fact that stops at a citation is unproven: add it to the gap table.

For a bug fix or new behavior, show a check that fails without the change and passes with it; the procedure is in [references/regression-test.md](references/regression-test.md).
For preservation or refactoring, unchanged outcomes on both versions are expected.

| Change type | Required evidence | Format |
|---|---|---|
| Bug fix | Regression test that fails on `HEAD~1`, passes on `HEAD`; `red_first.py --base HEAD~1` PASS where tests run | `pytest`/`jest` output, both runs, or the red_first JSON verdict |
| New feature | At least one test per AC, all passing; `red_first.py` PASS or justified WEAK where tests run | Test runner output, AC→test table, red_first JSON verdict |
| Refactor | Suites covering the changed files pass; no behavior diff | Test runner output + `git diff --stat` |
| UI change | Inspected screenshot of the relevant state | Image + URL + viewport size + claim supported |
| API change | Curl/httpie against running server | Request + full response, incl. status |
| Infra / config | Command output proving the change works | Shell output |
| Perf improvement | Before/after measurement | Two numbered runs, units, environment |
| Docstring / inline-doc addition | Content explains *why*, not just labels an artifact (ADR/ticket ID alone fails) | Excerpt of the new docstring + a one-line "what a cold reader learns" summary |
| Package / module deletion | Cross-reference scrub ran clean (or remaining hits explicitly resolved) | `git grep` output showing zero residual mentions across docs, diagrams, CI, helm, manifests |
| Rename or move (file / config / endpoint) | All referrers updated, including registry comments and skill prose | `git grep -l <old-name or path>` output empty, OR each remaining hit is justified or dated under `docs/decisions/` |

## Workflow

1. **Classify.** List every success claim in your last message: "done", "fixed", "works", "ready", and implicit ones ("I've added X"). Map each to a row above.
2. **Locate evidence.** For each claim, name the artifact: the test output or screenshot path in this session, the response in the transcript, or the test in the diff. Evidence you cannot point to is missing.
3. **Gap check.** For every claim without evidence, and every unresolved source-scope gap, add a row:

   ```markdown
   | Claim | Required evidence | Gap |
   |-------|-------------------|-----|
   | "Fixed null crash in parseConfig" | Regression test | No test named `test_parseConfig_null*` in diff |
   | "Added dark mode toggle" | Screenshot at URL | No PNG found, no URL mentioned |
   ```

4. **Report.** An empty table passes: delete `CLAIM_UNVERIFIED.md` if it exists and proceed.
   Otherwise try to collect feasible evidence, then write remaining gaps to `CLAIM_UNVERIFIED.md` at the repo root and add it to `$(git rev-parse --git-path info/exclude)` so it is never committed:

   ```markdown
   ## CLAIM UNVERIFIED — proceeding with user caution

   <gap table>

   Options:
   1. Generate the missing evidence now (recommended)
   2. Downgrade the claim ("attempted" / "likely works" / "needs verification")
   ```

Report remaining gaps as warnings in the final response and PR validation section.
Do not present an unverified claim as verified or block PR creation over missing evidence.
When runtime behavior is not established by tests or a response, capture a relevant log or trace if feasible; identify the scenario and run, and remove private data before sharing.

### Marker lifecycle

- **Evidence produced:** re-run this skill; a clean pass deletes the marker.
- **Claim downgraded:** retain the gap until it is evidenced or no longer relevant.

## Common Rationalizations

| Rationalization | Reality |
|---|---|
| "It compiled, so it works" | Type-check is not a behavior test. Run the thing. |
| "It worked locally" | Reproduction evidence (command + output) or it didn't happen. |

## Hard rules

- Distinguish implemented work from behavior that remains unverified.
- Never fabricate evidence: missing test output is missing, so do not invent "`5 passed`" lines.
- "Looks right" and "should work" are not evidence. Observation beats reasoning.

## Output contract

Emit exactly one of:

1. `VERIFIED: N claims, all evidenced.` + one-line summary per claim.
2. `CLAIM_UNVERIFIED.md` written, table of gaps, recommended next action.

Other skills read the same gap table: `pr-review` (Spec-Traceability lens), `pr-fix` (re-runs verify per comment), `onboard/WORKFLOW_GATES.md` (phase transitions).
