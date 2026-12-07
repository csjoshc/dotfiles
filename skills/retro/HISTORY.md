# Mistake classes in a repo's history

How `retro` finds a class of repeated mistake and proves it before proposing a check.

## A class counts twice

A class is one kind of mistake, not one incident: the same wrong call, the same forgotten consumer, the same list someone had to sync by hand.
It counts once two instances appear, in any of these:

- A fix to a mistake an earlier commit made, including a revert (`git log --grep=Revert`).
- The same review comment on separate merged PRs.
- A code comment explaining a workaround or an ordering rule ("must stay in this order", "do not move").
- A PR body that is a repair ("forgot", "still", "again", "actually").
- Repeated commits to one file for the same reason.

## Gather

Read the local checkout first; the refs are already there, but fetch when they may be stale.
`<ref>` is the one the user named, else the default branch; `<date>` is 90 days ago unless they name one.

    git log <ref> --oneline --since=<date> --grep=Revert
    git log <ref> --oneline --since=<date> -- <path>      # a path under suspicion
    git log <ref> --name-only --since=<date> | grep -v '^$' | sort | uniq -c | sort -rn | head -30
    git log <ref> -p --since=<date> -- <file>             # the workaround comments
    gh pr list --state merged --limit 100 --json number,title,body  # the cap: page with gh api for older ones
    gh pr view <n> --comments

Stop when each class has two named instances, or the top paths by touch count are read.
Done when every class carries a commit SHA or PR number and a one-line quote.

## Judge

Take the fix ladder in [SKILL.md](SKILL.md) ("Where each fix goes"), 1 first, and name the level in the finding.

A class that only happens under deadline pressure is a scope problem; say so instead of adding a check.

## Prove on the bad commit

A check is proven when it fails on the commit that made the mistake:

    git worktree add --detach .worktrees/retro-red <bad-sha>
    <the new check>                  # expect red
    git worktree remove --force .worktrees/retro-red  # forced: the check may leave files behind

A check that passes on the bad commit catches nothing, whatever it does on a pattern written afterwards.

## Guards

- Two instances make a class; one is a single finding, reported and left alone.
- A configured check that misses the instance is the finding: read the existing config before proposing another ([SKILL.md](SKILL.md)).
- A ratchet fails on new instances and leaves the backlog for later changes rather than blocking this one ([SKILL.md](SKILL.md), level 2).
- Keep the proof in the finding. A class whose red run was never shown is unproven: report it and ask the user to accept it as Deferred, rather than marking it Checked.
