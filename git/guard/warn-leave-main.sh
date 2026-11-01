#!/bin/sh
# post-checkout guard: warn when a repo's primary checkout ends up off main (or master).
# Every session in that directory shares HEAD, and links into it (bootstrap, ~/.skills) go live
# from whatever is checked out. Warns only; post-checkout runs after the switch and cannot block.
[ "${3:-0}" = 1 ] || exit 0
git_dir=$(git rev-parse --path-format=absolute --git-dir 2>/dev/null) || exit 0
# Linked worktrees (git worktree add, treehouse) are where branch work belongs.
[ "$git_dir" = "$(git rev-parse --path-format=absolute --git-common-dir)" ] || exit 0
# A rebase or bisect detaches HEAD on purpose and comes back on its own.
for f in rebase-merge rebase-apply BISECT_LOG; do [ -e "$git_dir/$f" ] && exit 0; done
for b in main master; do
  git show-ref --verify --quiet "refs/heads/$b" && { home=$b; break; }
done
[ -n "${home:-}" ] || exit 0
now=$(git symbolic-ref --quiet --short HEAD || echo "a detached HEAD")
[ "$now" = "$home" ] && exit 0
echo "WARNING [main-guard]: the primary checkout is now on $now, not $home; every session here shares it." >&2
echo "  Unless the user approved this: git switch $home, then git worktree add <path> $now (or treehouse get)." >&2
exit 0
