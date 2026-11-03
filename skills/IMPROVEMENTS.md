# Improvements

- [x] Is `todo` really the full entry point, from the first ideation to planning, looking at how to roll things out, integration gates, and reviewing?
  Yes: it orchestrates challenge → spec → build, then hands off through the `pr-create` endpoint; each phase stays owned by its own skill.
- [ ] What changed, and what CANNOT change?
  How would failure manifest and how can we reverse changes?
- [x] Do I need a "rollout" skill that combines PR create, review, fix, cleanup, and invoking merge (copy command for human merge currently)?
  No: `/todo through merge-ready` routes and stages the merge command; a second orchestrator would duplicate `pr-create`, `pr-review` and `pr-fix`.
- [ ] Linting - a CLI tool, agent, or both?
- [x] Should `pr-review` be "adversarial subagent" explicitly noted in its own skill?
  Yes: named in its `description` and opening paragraph; the mechanism (independent re-check on a different model) already existed in step 6 and `reviews/RUNBOOK.md`.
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

- [x] Continue review and fixes toward readiness within the harness budget, without routine approval prompts.
- [x] Use the quality rubric selectively; escalate consequential decisions rather than size alone.
- [x] Rely heavily on validation - captured extensively, but not thrown in our face in the PR description.
  Maybe added as a comment, tracked locally, or in the CI workflow on GitHub.
- [x] Plan code so AI can easily work on isolated features as "leaf nodes" - tasks or modules highly sandboxed in their potential blast radius - and build in integration feature gating so we can easily test an "on and off" pattern without too many branches or worktrees.
  For example, design new code as "leaf code" loosely coupled to production code.
  Landed as: `leaf node` and `blast radius` in `standards/MODULARITY.md`, a boundaries-lens question in `challenge`, a leaf-placement rule in `spec`, and flag discipline in `shared/TICKET_CONTRACT.md#feature-gates` and `tdd/references/slicing.md`.
- [ ] Not writing useless tests.
- [ ] Runtime evidence - logs - don't seem to be integrated much in my skills at all.
- [ ] UI proof?
  We have UI design and TDD, but where can we get UI proof, perhaps with the `browser` skill?
