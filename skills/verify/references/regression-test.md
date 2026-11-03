# Regression test procedure (bug fixes)

Read when the diff is described as a fix.

1. Check out the pre-fix state in a separate worktree, never `git stash` (the stash is shared by every worktree of the repo, so another session can pop it):
   `pre=$(mktemp -d) && git worktree add --detach "$pre" HEAD~1`, then copy the new test file(s) into `$pre`.
2. Run the new test(s) in `$pre`. They MUST fail. If they pass on the broken state, the test does not exercise the bug.
3. Run them again on HEAD. They MUST pass. Then `git worktree remove "$pre"`.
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
