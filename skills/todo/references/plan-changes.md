# When the plan changes

A drive's plan changes while it builds: a ticket is found missing, a question needs a spike, a ticket is no longer wanted.

- A ticket found missing is written by spec (or by the orchestrator for a small one), then `python3 ~/dotfiles/skills/todo/scripts/todo.py append <dag> <ticket-file> --reason <text> [--after <id>]` adds it; the table, `Depends-On` and `Stage` are not edited by hand.
- A question that blocks a ticket is a spike: written with `Type: spike` and a `Time-Box`, appended, dispatched on its `spike-templates.md` brief, and answered with a note.
- A ticket that will not be built is retired with `python3 ~/dotfiles/skills/todo/scripts/todo.py cancel <dag> <id> --reason <text> [--with-dependents]`; the reason is the user's or says which finding made it moot.
- A builder's halt on a file outside its `Files` is answered by a re-scope or by an appended ticket, never by a silent edit of another ticket.
- Growth needs no approval here; the delivery handoff prints the growth line.

Refusals change nothing; what resolves each:

- `append`: a ticket that fails the form checks of `dispatch` (`Files`, `Risk`, the three sections, safe paths), or an id the plan already has: fix the ticket file.
- `append`: a dependency that is not in the plan, a cycle, or one that is cancelled or waits on a cancelled ticket (it could never start): fix `Depends-On`, or append that ticket first.
- `append`: a written path that a dispatched, unlanded ticket also writes: put that ticket in `Depends-On`, or wait for it to land.
- `append`: a `Blocks` ticket that is already dispatched, or a gate already passed: rewrite the ticket without that edge.
- `append`: a reason that is empty, has two lines or holds a `|`: one line, no `|`.
- `append`: a feature worktree that is missing, unregistered, not clean or not on `Feature-Branch`: repair it as `status` reports; `cancel` still takes such a plan.
- `append` interrupted: rerun the same command; it finishes the append.
- `append` and `cancel`: a caller inside a recorded worker, `.agent-local/` or `.worktrees/` not ignored, or no finished `Baseline-Log` (the checks `dispatch` runs before it writes): run from the primary checkout, ignore both directories, or let the baseline run finish.
- `cancel`: a ticket in flight: wait for its result line, or once the builder is confirmed gone record `RESULT: <id> BUILD <reason>` for it; a recorded line makes it cancellable.
- `cancel`: a ticket landed or landing: finish `land` for the one landing; a landed ticket stays.
- `cancel`: a live ticket depends on it: cancel that ticket first, or pass `--with-dependents`.
- `cancel`: `--with-dependents` refuses the whole call when one is in flight or landed; a gate is never cancelled this way.
