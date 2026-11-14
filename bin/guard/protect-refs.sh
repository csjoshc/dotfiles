#!/bin/sh
# reference-transaction guard: a protected local branch may only move to a commit its remote
# already has, so unreviewed local work (merge, commit, reset, update-ref) cannot land on it.
# A pull after a reviewed merge passes; no remote-tracking ref (new or remote-less repo) passes.
# A branch another worktree has checked out (or is rebasing) moves only from that worktree;
# git checks that for checkout and `branch -f`, but not for update-ref, reset or scripts.
[ "$1" = prepared ] || { cat >/dev/null; exit 0; }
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

protected() { case "$1" in main|master|dev) return 0 ;; esac; return 1; }

# True when one of the remote tips in $2 already holds commit $1.
reviewed() {
  for r in $2; do
    if [ "$r" = "$1" ] || git merge-base --is-ancestor "$1" "$r" 2>/dev/null; then return 0; fi
  done
  return 1
}

# The commits a pull will merge: the FETCH_HEAD lines (on stdin) not marked not-for-merge.
# A function, because macOS /bin/sh (bash 3.2) cannot parse a case inside $(...).
fetched_for_merge() {
  while IFS= read -r line; do
    case "$line" in *"${tab}not-for-merge${tab}"*) ;; *) printf '%s\n' "${line%%"$tab"*}" ;; esac
  done
}

# git merge and git pull write ORIG_HEAD before they touch the working tree, so unreviewed work is
# refused here with the tree intact. The branch check below only fires after a fast-forward has
# rewritten the files (with no MERGE_HEAD to abort), and never for a merge that stops on a conflict.
merging_unreviewed() {
  on=$(git symbolic-ref -q --short HEAD) || return 1
  protected "$on" || return 1
  remotes=$(git for-each-ref --format='%(objectname)' "refs/remotes/*/$on")
  [ -n "$remotes" ] || return 1
  gitdir=$(git rev-parse --absolute-git-dir) || return 1
  # A rebase writes ORIG_HEAD after it has moved the tree; refusing it here would strand it.
  [ -d "$gitdir/rebase-merge" ] || [ -d "$gitdir/rebase-apply" ] && return 1
  case "$GIT_REFLOG_ACTION" in
    merge\ *) incoming=${GIT_REFLOG_ACTION#merge } ;;
    *) incoming=$(fetched_for_merge 2>/dev/null <"$gitdir/FETCH_HEAD") ;;
  esac
  set -f  # a merge target may be any revision expression, and its characters must not glob
  for name in $incoming; do
    commit=$(git rev-parse -q --verify "$name^{commit}") || continue
    reviewed "$commit" "$remotes" && continue
    echo "BLOCKED [ref-guard]: $on may only take commits its remote already has, and $name is not one. Nothing was changed. Open a PR and pull after it merges." >&2
    return 0
  done
  set +f
  return 1
}

# The abort for what the refused command left half done in this worktree, if anything.
undo_hint() {
  if [ -e "$here/MERGE_HEAD" ]; then echo " Undo the half-done merge: git merge --abort"
  elif [ -e "$here/CHERRY_PICK_HEAD" ]; then echo " Undo the half-done cherry-pick: git cherry-pick --abort"
  elif [ -e "$here/REVERT_HEAD" ]; then echo " Undo the half-done revert: git revert --abort"
  elif [ -e "$here/rebase-apply/applying" ]; then echo " Undo the half-done am: git am --abort"
  elif [ -d "$here/rebase-merge" ] || [ -d "$here/rebase-apply" ]; then echo " Undo the half-done rebase: git rebase --abort"
  fi
}

case "$nl$input$nl" in
  *" ORIG_HEAD$nl"*)
    case "${GIT_REFLOG_ACTION-}" in
      merge\ *|pull|pull\ *) merging_unreviewed && exit 1 ;;
    esac ;;
esac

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
  protected "$b" || continue
  if [ "$new" = "$zero" ]; then
    echo "BLOCKED [ref-guard]: cannot delete $b locally." >&2; status=1; continue
  fi
  remotes=$(git for-each-ref --format='%(objectname)' "refs/remotes/*/$b")
  [ -n "$remotes" ] || continue
  reviewed "$new" "$remotes" && continue
  echo "BLOCKED [ref-guard]: $b may only move to a commit its remote already has. Open a PR and pull after it merges.$(undo_hint)" >&2
  status=1
done <<EOF
$input
EOF
[ "$status" = 0 ] && [ -n "${common:-}" ] && check_primary
exit "$status"
