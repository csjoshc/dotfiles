# Ticket guidance

Use this when writing tickets for `/todo` or another workflow that uses its ticket format.
The [ticket contract](../../shared/TICKET_CONTRACT.md) owns the fields, acceptance table, and stage rules.
Follow a different project ticket format when the user or project requests one.
Give each ticket a hyphenated id (`T-1`, `IG-1`): `todo.py` refuses a commit message that names a ticket id as a whole word, so an id that is also an ordinary token (`S3`, `2`) would refuse honest messages.

## Scope and evidence

- State the behavior, affected files and consumers, constraints, and any dependencies.
- Describe observable outcomes and checks that can fail when the behavior is wrong.
- Cover relevant boundary failures and recovery.
- Run every literal shell check of a text AC (`rg`, `grep`, `jq` over wording) against the base when the ticket is written: it must fail there, for the stated reason only.
  Rewrite one that passes, errors, or matches more than the AC means before dispatch; a too-wide AC regex caused the only retry of a 25-ticket drive.
- Where the implementation needs tests, name the test file of the script or module the ticket changes; when two tickets would share a test file but no source file, split it by unit under test rather than serialize them.
- `Files` is complete when the tests that read the changed paths are in it: run the repo's covering-test selector over the planned paths (in `~/dotfiles`, `python3 -B tests/scope.py --paths <paths>`) and add each test file or suite entry it names that the change can break, with `test: true`.
  A builder that finds the file missing stops and returns the ticket; `todo.py stats` counts those as `files-halts`, and they were 8 of the first 9 halts.
  A covering test the ticket must keep green is `VERIFY`; it is `MODIFY` only when the ticket edits it, and new tests go in a test file of the ticket's own.
  Two tickets that write one file cannot build side by side, and a `VERIFY` file never keeps them apart.
  Seed `Files` by running the dispatch validation at write time (`todo.py dispatch <dag> <id> --check` in `~/dotfiles`): it refuses on the same covering-records gaps dispatch would, so the ticket lands complete instead of being amended after every dispatch.
- When a ticket's `Files` touch the base package (`lib/` in `~/dotfiles`) or add a data file that names paths in other folders, give it a coupling AC (`coupling.py --packages --budget <file>` exits 0, ceilings quoted before and after; `coupling.py --against <base>` for the folder measure): the staged coupling hook judges only new loops, so a budget-breaking read otherwise surfaces first at push.
- Record consequential assumptions and applicable documentation updates without repeating the plan.
- Preserve accepted design decisions and use existing project conventions.

## Integration gates

Create a gate when separate integration evidence is needed; a slice does not need one by default.
Plan it as checks at the seams its tickets meet plus one smoke run through the assembled path: one AC row per seam (two callers on one lock, a killed holder, the engine stopped), each able to fail.
Use real services or inputs when they are necessary to prove the behavior.
The full suite runs at most once per PR, before `pr-create` or, where the project's `AGENTS.md` says so, only on the user's request; a gate repeats it only when the suite is itself the integration under test.

Inside a gate's one `## Verify` section, write two bash blocks, each under its own heading:

- `### Evidence`: the checks behind the gate ACs. The gate verdict rests on this block alone.
- `### Cleanup`: removing what those checks created (a canary branch, a scratch PR, a temporary resource). It is never an AC.
  Guard hooks stop an agent from deleting a remote branch and the like, so write such a step as a line for the user, not a command an agent must run.
  The orchestrator lists those lines once, in the [delivery handoff](../../todo/SKILL.md#delivery-handoff), not after every gate round.

## Spikes

Write a spike when a slice cannot be sized until one question is answered: `Type: spike`, a `Time-Box`, read only, ending in a note.
The [ticket contract](../../shared/TICKET_CONTRACT.md#spikes) owns the spike's fields and refusals.

## Vertical slices + task sizing

Split work by coherent behavior, not by layer or file count.
Each slice should be independently verifiable and leave the system in its intended working state.
Keep tests, support changes, and required consumer migrations with the behavior they protect.
Keep feature-specific orchestration with its behavior.
When slices must agree on a decision, name the governing contract even if their files never overlap.
Use the same worked example and keep independent steps local.
Declare real dependencies for parallel work.
A slice that moves or reshapes a list or hub file other slices also edit goes first, and those slices depend on it, so they build on the landed shape.
When tickets that can build in the same wave meet at a name (a Secret, a route, a function, a file path), the ticket they both depend on fixes that name, and one of them carries a check of the meeting.
Without it both pass alone and fail together: a backend ticket guesses the name of the Secret a database ticket creates.

For a change that cannot migrate all consumers in one safe slice, use expand, migrate, then contract.
Name the removal step and verify the intermediate states are safe.
Use size as a review signal, not a reason to split a required migration or its tests.
