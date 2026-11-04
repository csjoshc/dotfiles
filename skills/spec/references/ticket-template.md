# Ticket guidance

Use this when writing tickets for `/todo` or another workflow that uses its ticket format.
The [ticket contract](../../shared/TICKET_CONTRACT.md) owns the fields, acceptance table, and stage rules.
Follow a different project ticket format when the user or project requests one.

## Scope and evidence

- State the behavior, affected files and consumers, constraints, and any dependencies.
- Describe observable outcomes and checks that can fail when the behavior is wrong.
- Cover relevant boundary failures and recovery.
- Where the implementation needs tests, name the test file of the script or module the ticket changes; when two tickets would share a test file but no source file, split it by unit under test rather than serialize them.
- Record consequential assumptions and applicable documentation updates without repeating the plan.
- Preserve accepted design decisions and use existing project conventions.

## Vertical slices + task sizing

Split work by coherent behavior, not by layer or file count.
Each slice should be independently verifiable and leave the system in its intended working state.
Keep tests, support changes, and required consumer migrations with the behavior they protect.
Order slices by real dependencies and declare those dependencies for parallel work.
Copy `Lands: alone | with-plan` from the task sequence; when spec slices the work itself, a slice that moves or reshapes a list or hub file other slices also edit is `alone` and goes first.

For a change that cannot migrate all consumers in one safe slice, use expand, migrate, then contract.
Name the removal step and verify the intermediate states are safe.
Use size as a review signal, not a reason to split a required migration or its tests.
