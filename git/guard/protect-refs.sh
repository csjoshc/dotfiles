#!/bin/sh
# reference-transaction guard: a protected local branch may only move to a commit its remote
# already has, so unreviewed local work (merge, commit, reset, update-ref) cannot land on it.
# A pull after a reviewed merge passes; no remote-tracking ref (new or remote-less repo) passes.
[ "$1" = prepared ] || { cat >/dev/null; exit 0; }
zero=0000000000000000000000000000000000000000
status=0
while read -r old new ref; do
  case "$ref" in
    refs/heads/main|refs/heads/master|refs/heads/dev) ;;
    *) continue ;;
  esac
  b=${ref#refs/heads/}
  if [ "$new" = "$zero" ]; then
    # pack-refs --prune (gc, maintenance) removes the loose file of a ref that packed-refs
    # already holds. Git reports that as a delete but never locks packed-refs for it; a real
    # delete always does, so the lock tells them apart.
    common=$(git rev-parse --git-common-dir)
    if [ ! -e "$common/packed-refs.lock" ] && grep -qx "$old $ref" "$common/packed-refs" 2>/dev/null; then
      continue
    fi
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
done
exit "$status"
