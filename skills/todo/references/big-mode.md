# Big mode

`/todo big <work>` drives the pipeline and keeps the whole plan on one branch.
Every ticket lands there as a commit, so the run ends with one PR and one merge
instead of a merge per `Lands: alone` ticket.

## Changes to Build waves

Only these [auto-driver.md](auto-driver.md) Build waves steps change.

| Step | Default drive | Big mode |
| --- | --- | --- |
| 1. Clean tree, push question | Asks when the plan has a `Lands: alone` ticket or a PR endpoint | Asks only for a PR endpoint. If the drive starts on the default branch, cut its one feature branch in a worktree first |
| 6. Land | A `Lands: alone` ticket is also cherry-picked onto its own branch off `origin/<default>` and opened as its own PR | Each ticket's commit, `Lands: alone` included, is cherry-picked onto the one feature branch and nowhere else |
| 7. Loop | Recommends further coherent splits of the aggregate PR | Reports the aggregate size and proposes no split |

Naming big mode is the user's explicit exception to the review budget in the
[change-quality pass](../../shared/QUALITY_RUBRIC.md#change-quality-pass), so
`pr-create` reports the size without asking for a split either.

## Unchanged

Everything else runs as in a normal drive: tickets, waves, evidence review, the
wave-boundary rebase, the rest of the change-quality pass, endpoints, and push
and merge authorization.
`through PR` opens the one PR; `through merge-ready` stages its one merge command.
