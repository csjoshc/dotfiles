---
tags: [agents, local-state]
---
# .agent-local

`.agent-local/` holds local agent state in each checkout and is ignored by git.
Only the primary checkout's copy lasts; a worktree's copy dies with the worktree.

## Durable paths

These outlive a branch and are never pruned.
`git tidy` keeps the same set when it removes a worktree.

- `handoff/` holds notes passed between sessions.
- `memory.md` holds facts about the repo for agents.
- `notes/` is a link to the notes vault; it is never followed.
- `plan/` holds plans and their reports.
- `tickets/` holds tickets and their test-first records.

## Scratch

Everything below is safe to delete once it is old.

- `*.log` files, with their `.exit` and `.pid` files, are run output.
- `tmp/`, `snapshots/` and `recovery/` hold throwaway files; the folders stay and their entries go.
- `pr*.md`, `*-squash-body.md` and `pr-bodies/` are pull request text drafts.
- `c3-omp-*` and `herdr-*` folders are experiment output.

## Everything else

`logs/` is managed by `longrun.sh` and the push gate reads it, so the prune leaves it alone.
`archive/beads/` holds exports of the tracker: the board hands one over before each `bd prune` of old closed tasks, and `bd import <file>` brings the beads of one back.
Any other entry is reported as unclassified and never removed.
Decide those by hand, or add a rule to `utils/tools/agent_local_prune.py`.

## Prune

The dry run deletes nothing and defaults to the primary checkout's `.agent-local`.

```sh
python3 utils/tools/agent_local_prune.py
python3 utils/tools/agent_local_prune.py --days 30
```

It prints each entry it would remove with its age, then the unclassified entries and a summary.
Read the list, then add `--apply` to remove exactly those entries.
`--apply` refuses a path outside the target or reached through a symlink, and exits 1 if it refused any.
It skips an entry touched since the listing.
Flags are in the [CLI reference](../utils/tools/generated/cli/agent-local-prune.md).
