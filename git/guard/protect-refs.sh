#!/bin/sh
# reference-transaction guard: a protected local branch may only move to a commit its remote
# already has, so unreviewed local work (merge, commit, reset, update-ref) cannot land on it.
# A pull after a reviewed merge passes; no remote-tracking ref (new or remote-less repo) passes.
# A branch another worktree has checked out (or is rebasing) moves only from that worktree;
# git checks that for checkout and `branch -f`, but not for update-ref, reset or scripts.
[ "$1" = prepared ] || { cat >/dev/null; exit 0; }
policy="$HOME/.config/git/branch-policy"
if [ ! -r "$policy" ]; then
  echo "BLOCKED [ref-guard]: shared branch policy is missing or unreadable. Reconcile bootstrap's Git guards." >&2
  exit 1
fi
. "$policy" && command -v is_protected_branch >/dev/null || exit 1
zero=0000000000000000000000000000000000000000
tab=$(printf '\t')
nl='
'
input=$(cat)
status=0

# "<branch><TAB><worktree>" for each branch a worktree other than this one holds, the way git's
# own checks read them: HEAD, or the branch a stopped rebase will write back.
held_elsewhere() {
  for dir in "$common" "$common"/worktrees/*; do
    [ -f "$dir/HEAD" ] && [ "$dir" != "$here" ] || continue
    if [ "$dir" = "$common" ]; then
      [ "$bare" = false ] || continue
      wt=${common%/.git}
    else
      # A last line with no newline makes read fail; skipping it would unfence that worktree.
      wt=; { read -r wt || [ -n "$wt" ]; } 2>/dev/null <"$dir/gitdir" || continue
      wt=${wt%/.git}
    fi
    for f in "$dir/HEAD" "$dir/rebase-merge/head-name" "$dir/rebase-apply/head-name"; do
      [ -f "$f" ] || continue
      ref=; read -r ref <"$f"
      ref=${ref#ref: }
      case "$ref" in refs/heads/*) printf '%s\t%s\n' "${ref#refs/heads/}" "$wt" ;; esac
    done
  done
}

# A linked worktree's branch update looks at the primary checkout, where no one should work, so
# changes there are likely another session's stray writes. It warns and never blocks.
check_primary() {
  [ "$here" != "$common" ] && [ "$bare" = false ] || return 0
  primary=${common%/.git}
  read -r head <"$common/HEAD"
  case "$head" in "ref: refs/heads/"*) on=${head#ref: refs/heads/} ;; *) on="a detached HEAD" ;; esac
  for want in main master; do
    git rev-parse -q --verify "refs/heads/$want" >/dev/null || continue
    case "$on" in main|master) ;; *) echo "WARNING [primary-check]: $primary is on $on, not $want; tell the user." >&2 ;; esac
    break
  done
  # Hook-time GIT_DIR and GIT_INDEX_FILE point at this worktree; no locks, so a user working in
  # the primary never hits index.lock.
  changes=$(unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE GIT_PREFIX GIT_COMMON_DIR
            GIT_OPTIONAL_LOCKS=0 git -C "$primary" status --porcelain 2>/dev/null) || return 0
  [ -n "$changes" ] || return 0
  echo "WARNING [primary-check]: $primary has uncommitted changes ($(printf '%s\n' "$changes" | wc -l | tr -d ' ')), maybe another session's stray writes; tell the user, don't clean them up:" >&2
  printf '%s\n' "$changes" | head -5 | sed 's/^/  /' >&2
}

held=
case "$input" in
  *" refs/heads/"*)
    if ! dirs=$(git rev-parse --path-format=absolute --git-common-dir --absolute-git-dir); then
      echo "BLOCKED [ref-guard]: could not find this repository's git directories." >&2
      exit 1
    fi
    common=${dirs%"$nl"*}
    here=${dirs#*"$nl"}
    # Only from a linked worktree does it matter whether the primary is a checkout.
    bare=false
    if [ "$here" != "$common" ] && [ "$(git config --bool core.bare)" = true ]; then bare=true; fi
    held=$(held_elsewhere)
    ;;
esac

while read -r old new ref; do
  case "$ref" in refs/heads/*) ;; *) continue ;; esac
  b=${ref#refs/heads/}
  if [ "$new" = "$zero" ]; then
    # pack-refs --prune (gc, maintenance) removes the loose file of a ref that packed-refs
    # already holds. Git reports that as a delete but never locks packed-refs for it; a real
    # delete always does, so the lock tells them apart.
    if [ ! -e "$common/packed-refs.lock" ] && grep -qx "$old $ref" "$common/packed-refs" 2>/dev/null; then
      continue
    fi
  fi
  holder=$nl$held
  case "$holder" in
    *"$nl$b$tab"*) holder=${holder#*"$nl$b$tab"}; holder=${holder%%"$nl"*} ;;
    *) holder= ;;
  esac
  # pack-refs writes every ref into packed-refs at the value it already has; that moves nothing.
  if [ -n "$holder" ] && [ "$new" != "$(git rev-parse -q --verify "$ref")" ]; then
    echo "BLOCKED [ref-guard]: $b is checked out in $holder; change it from that worktree." >&2
    status=1
    continue
  fi
  is_protected_branch "$b" || continue
  if [ "$new" = "$zero" ]; then
    echo "BLOCKED [ref-guard]: cannot delete $b locally." >&2; status=1; continue
  fi
  remotes=$(git for-each-ref --format='%(objectname)' "refs/remotes/*/$b")
  [ -n "$remotes" ] || continue
  ok=false
  for r in $remotes; do
    if [ "$r" = "$new" ] || git merge-base --is-ancestor "$new" "$r" 2>/dev/null; then ok=true; break; fi
  done
  [ "$ok" = true ] && continue
  echo "BLOCKED [ref-guard]: $b may only move to a commit its remote already has. Open a PR and pull after it merges. If a merge was left half done, run: git merge --abort" >&2
  status=1
done <<EOF
$input
EOF
[ "$status" = 0 ] && [ -n "${common:-}" ] && check_primary
exit "$status"
