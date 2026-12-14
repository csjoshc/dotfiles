---
name: pr-create
description: "Opens a GitHub PR from local changes: branch prep, a concise body, and accessible validation evidence. Use when asked to create, open or submit a PR."
---

# Create PR

Creates a GitHub PR from local changes with proper git hygiene, descriptive branch naming,
and evidence-based descriptions (UI recordings for frontend, test logs for backend).

## Workflow

```
Phase 0: Pre-flight gates (verify, full suite with pr-review self-check)
Phase 1: Git Preparation
Phase 2: Commit & Push
Phase 3: Evidence Collection (conditional)
Phase 4: Create PR with rich description
```

## Safety Rules

- NEVER force-push to main/master
- NEVER commit .env, credentials, or secret files
- NEVER skip the secrets check (Phase 1.5)
- NEVER bare `git push --force`; a rewritten pushed branch (amend, rebase) goes up with `--force-with-lease`
- NEVER leave evidence files (.evidence/) in the final branch HEAD — always remove them after capturing the commit SHA
- Always verify `git status` shows clean after commit before pushing

## Phase 0: Pre-flight gates

Before any git work, run the enforcement skills that prevent shipping
false completions or scope-creep PRs.

```
Checklist:
- [ ] 0.1 Run `verify` on the current session's claims. Capture feasible
        missing evidence and surface remaining gaps as warnings in the PR.
- [ ] 0.2 Run the project's full suite at most once per PR, per
        `../shared/LONG_RUNNING_CHECKS.md`. Start it in the background
        through `longrun.sh` as the first action once the diff is final,
        before the self-review and before drafting the body.
        Skip the start when a finished log for this tree already exists
        (the integration gate's, or an earlier start).
        In a repo with a pre-push gate, run what the gate names instead:
        the pushed tree needs its own finished log of that run, so a review
        fix after the start means a new run, and a docs-only diff runs too.
        In `~/dotfiles` the `push-gate` hook wants no stale test-impact
        unit for the pushed commit (`test-impact run`, which
        `tests/run.sh --fast` runs scoped; a commit that changes `av/web/src/` also
        needs a passing board-UI-tests log); the full `tests/run.sh --strict` run waits
        for the user to ask for it before the merge.
        Without a gate, three shortcuts apply: reuse a log that differs
        only by review fixes whose covering suites you reran; a docs-only
        change (files no suite reads) runs none; a change only to files one
        suite tests runs that suite instead.
        Push only after the run finishes.
- [ ] 0.3 While it runs, self-review the pending diff with the harness's
        built-in code review if it has one; otherwise run `pr-review --local`
        (no posting). Keep it read-only (findings, no fixes) so the tree
        under test stays fixed; fix or acknowledge findings once both
        finish. If `/todo` started this review with the plan's last gate,
        reuse it.
        This self-review grants no fix/push/post opt-in; later fixes follow the
        fix-or-acknowledge step above and the follow-up rules below.
- [ ] 0.4 Inspect the evidence planned under the shared contract.
        Reuse results that still apply; for missing or weak consequential
        evidence, use a targeted failure scenario or `tdd/MUTATION.md`.
        Do not add a mutation pass for every touched function.
- [ ] 0.5 If the changed files introduce a new boundary mock, run
        `tdd/MOCK_CONTRACT.md`. Report missing contract evidence.
```

Before choosing the reviewer in 0.3, apply the completion and review-budget checks in the [change-quality pass](../shared/CHANGE_QUALITY_PASS.md) to the aggregate proposed PR.
Reuse current scope evidence from `verify`, but include earlier commits and all pending files against the intended PR target.
Run one substantive review, not both built-in review and `pr-review`.
After fixes, recheck affected changes and rerun the suites covering them; a
material scope or design change can require another substantive review.
Once the 0.2 run has finished, only a correctness bug or a security finding
blocks the push, overriding `pr-review`'s fix loop; file every other finding
as a local follow-up ticket, described in the PR body without its id. Local readiness does not establish remote
CI or merge readiness until the current revision is pushed.

These gates are cheap relative to opening and re-opening a PR. Skipping
them costs far more in review cycles than it saves now.

<!-- pattern: evidence-gate -->
### Evidence gate (Phase 0 mandatory)

Before opening a PR, collect feasible evidence for the applicable checks below. Summarize outcomes and any failures or gaps in the PR body; include evidence inline or link to accessible detailed evidence. A rollup does not replace the underlying proof. Missing evidence is a warning, not a PR creation blocker.

- [ ] Test output (command + last 20 lines, exit 0)
- [ ] Screenshot or recording (UI changes only)
- [ ] curl response (API changes only)
- [ ] Reproduction test (bug fixes only — must fail on `main`, pass on branch)
- [ ] Landed check (stacked PRs: merged into an intermediate branch shows MERGED but is not on the default branch; verify the merge commit is its ancestor before recording landed)

A claim of "fixed" without evidence remains unverified. Call the Skill tool with `verify`.

**Production-bound PRs** (ship to production directly or behind a flag) also need the pre-launch checklist and a rollback plan in the PR body: [PRODUCTION_CHECKLIST.md](PRODUCTION_CHECKLIST.md). Skip for purely internal changes.

## Phase 1: Git Preparation

```
Checklist:
- [ ] 1.1 Run `git status` and `git log --oneline -5` to assess state
- [ ] 1.2 Determine current branch and divergence from remote
- [ ] 1.3 If on main with uncommitted or unpushed changes → create feature branch
- [ ] 1.4 If already on feature branch → continue on it
- [ ] 1.5 Verify no secrets in staged files (.env, credentials, tokens)
- [ ] 1.6 Verify account, destination and transport (GIT_PREP.md#portable-github-authentication)
```

Branch name: `<type>/<short-description>`, lowercase with hyphens, max 50 chars, derived from the actual diff.
Branch-from-main commands and naming examples: [GIT_PREP.md](GIT_PREP.md).

## Phase 2: Commit & Push

```
Checklist:
- [ ] 2.1 Stage all relevant files (exclude secrets, build artifacts)
- [ ] 2.2 Write commit message from diff analysis (why, not what)
- [ ] 2.3 Commit using HEREDOC format
- [ ] 2.4 Once the 0.2 run has finished, push the feature branch through the verified transport.
        A pre-push hook failure is yours to fix; the fix changes the tree, so 0.2 runs again before the next push
```

Commit message: `type(scope): summary` under 72 chars, body explains why. Types: `feat`, `fix`, `refactor`, `style`, `docs`, `test`, `chore`.
HEREDOC commit and push commands: [GIT_PREP.md](GIT_PREP.md).

## Phase 3: Evidence Collection

> **Evidence files (screenshots, recordings, test logs) must NOT persist in the final
> branch HEAD.** Use a reviewer-accessible attachment or artifact; see EVIDENCE_UI.md.

Determine the change type by analyzing the diff:

```
UI changes? → 3A (recording)
Backend changes? → 3B (test logs)
Both? → Do both 3A and 3B
Deleted or renamed a package, symbol, route or config? → also 3C
```

- **3A UI evidence:** capture the relevant default and interaction states, and themes when applicable; use a recording for complex flows when useful. Report unavailable proof as a warning. Procedure: [EVIDENCE_UI.md](EVIDENCE_UI.md).
- **3B backend evidence:** run relevant tests and capture results when feasible (long runs per [LONG_RUNNING_CHECKS.md](../shared/LONG_RUNNING_CHECKS.md)). Keep detailed logs accessible to reviewers, inline or by link; do not commit them at the branch tip. Report gaps as warnings. Commands per stack: [EVIDENCE_BACKEND.md](EVIDENCE_BACKEND.md).
- **3C cross-reference scrub** when a package, public symbol, endpoint or config file is deleted: grep docs, diagrams, CI filters, manifests for the old name; every hit is removed, updated or escalated, and the PR states `Cross-reference scrub: ran for <NAME>; N hits, all resolved.` Commands: [DOC_XREF_SCRUB.md](DOC_XREF_SCRUB.md).

## Phase 4: Create PR

```
Checklist:
- [ ] 4.1 Analyze ALL commits on the branch (not just latest)
- [ ] 4.2 Draft PR title and body
- [ ] 4.3 Create PR using gh cli
- [ ] 4.4 Attach or link any separate evidence and verify reviewer access before marking ready
- [ ] 4.5 Return the PR URL
```

Title: `<type>(<scope>): <summary>`.
Use the compact body and evidence guidance in [PR_BODY.md](PR_BODY.md).
For a batch of open pull requests, `dt merge-queue plan` validates them together on one integration branch; it prints the ordered merge commands and never runs one ([CI_CD.md](../tdd/CI_CD.md#merge-queue)).
Keep production rollback and consequential risks visible in the body.
Once the pull request exists for a `/todo` drive's branch, run `python3 ~/dotfiles/skills/todo/scripts/todo.py link <dag> <number>`, so the board shows it on the plan.

## Conditional Paths

> Collect feasible evidence for UI and backend changes; disclose gaps.

**Trivial change (< 5 lines, single file, no functional change):**
- [ ] Skip Phase 3 only if truly trivial (typo fix, comment, whitespace)
- [ ] Note in PR: "Trivial change — no visual/test evidence needed"

**No test suite available:**
- [ ] Note in PR: "No automated tests — manual verification required."
- [ ] Still describe what was tested manually

**No running dev server for UI evidence:**
- [ ] Start dev server: `npm run dev` or `python -m flask run`
- [ ] If unable to start: note in PR what browser steps reviewer should follow
- [ ] Report the missing visual evidence and blocker as a warning

**Draft PR requested:**
Add `--draft` flag to `gh pr create`.

## Companion files

Read only when the situation matches:

- [GIT_PREP.md](GIT_PREP.md): creating the branch, writing the commit, pushing
- [EVIDENCE_UI.md](EVIDENCE_UI.md): the PR touches UI; also the ephemeral commit recipe for any evidence
- [EVIDENCE_BACKEND.md](EVIDENCE_BACKEND.md): the PR touches backend code
- [DOC_XREF_SCRUB.md](DOC_XREF_SCRUB.md): the PR deletes or renames a package, symbol, route or config
- [PRODUCTION_CHECKLIST.md](PRODUCTION_CHECKLIST.md): the PR ships to production
- [PR_BODY.md](PR_BODY.md): drafting the PR body and linking detailed evidence
