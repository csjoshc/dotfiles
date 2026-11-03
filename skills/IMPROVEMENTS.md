# Improvements

- [ ] Is `todo` really the full entry point, from the first ideation to planning, looking at how to roll things out, integration gates, and reviewing?
- [ ] What changed, and what CANNOT change?
  How would failure manifest and how can we reverse changes?
- [ ] Do I need a "rollout" skill that combines PR create, review, fix, cleanup, and invoking merge (copy command for human merge currently)?
- [ ] Linting - a CLI tool, agent, or both?
- [ ] Should `pr-review` be "adversarial subagent" explicitly noted in its own skill?
- [x] Very minimalist template for PR description.
  Don't have a description longer than the code change!

  ```markdown
  # Why
  What problem does this solve?

  # What changed
  Describe the smallest useful change.
  Call out what was intentionally unchanged.

  # Validation and proof
  Relevant tests pass.
  Existing control behavior preserved.
  UI proof attached where relevant.
  A fresh reviewer agent reviewed the diff.
  ```

- [ ] Integrate "goal" to babysit the `pr-review` skill so 3-4 rounds of back and forth are self-driving from the user's point of view.
  Don't request user approval for "do you want to fix this", "do you want to commit this", or "do this or leave unfixed"?
- [ ] Rely on the `cleanup` skill as the judge for do or not, and only alert the user for big headaches like deleting or moving large amounts at once (10+ files, 1,000+ lines)?
- [x] Rely heavily on validation - captured extensively, but not thrown in our face in the PR description.
  Maybe added as a comment, tracked locally, or in the CI workflow on GitHub.
- [ ] Plan code so AI can easily work on isolated features as "leaf nodes" - tasks or modules highly sandboxed in their potential blast radius - and build in integration feature gating so we can easily test an "on and off" pattern without too many branches or worktrees.
  For example, design new code as "leaf code" loosely coupled to production code.
- [ ] Not writing useless tests.
- [ ] Runtime evidence - logs - don't seem to be integrated much in my skills at all.
- [ ] UI proof?
  We have UI design and TDD, but where can we get UI proof, perhaps with the `browser` skill?
