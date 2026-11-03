# Regression test procedure (bug fixes)

Read when the diff is described as a fix.

1. Keep the primary checkout on main and use a `treehouse get` lease or a separate worktree under its ignored `.worktrees/` directory.
   From the primary checkout, set `pre=.worktrees/regression-<slug>` and run `git worktree add --detach "$pre" <pre-fix-ref>`, then copy the regression test file(s) into `$pre`.
   Choose the actual pre-fix ref; use `HEAD~1` only when that commit is the broken state.
   Never use `git stash`, which is shared by every worktree.
2. Run the regression test(s) in `$pre`.
   They MUST fail.
   If they pass on the broken state, the test does not exercise the bug.
3. Run them again on the fixed branch.
   They MUST pass.
   From the primary checkout, run `git worktree remove "$pre"` after preserving any evidence needed from that worktree.
4. Record both outputs as before and after evidence, inline or in reviewer-accessible material linked from the PR body.

`python3 ~/dotfiles/skills/tdd/scripts/red_first.py --base HEAD~1` automates the same check; `--help` lists the characterization exemptions.
A `WEAK` verdict means base failed only on a missing name; say so and show the check would catch a wrong implementation.

## The seam

The test must sit at a correct seam: one that exercises the real bug pattern as it occurs at the call site.
A seam too shallow to reproduce the bug (one caller when the bug needs several, a unit test that skips the triggering chain) gives false confidence.

If no correct seam exists, that is the finding.
Record it as a gap row and in the PR body: the fix is unverified because the architecture blocks a regression test, and name the seam that would be needed.
The user can ship it with `override: <reason>`; the missing seam is a candidate for `cleanup` or a follow-up ticket.
If a correct seam exists and no new test is in the diff, the fix is not verified.

(Seam rule adapted from Matt Pocock's `diagnosing-bugs` skill, MIT.)
