#!/usr/bin/env bash
# git tidy: remove worktrees and branches whose work already reached origin's default branch,
# and list what needs a person (uncommitted work, unmerged branches, stashes). Drops nothing else.
# Usage: git tidy [-n]   (-n shows what would be removed)
set -euo pipefail
dry=0
[[ ${1:-} == -n ]] && dry=1
# A commit this recent may belong to a live session, unless its remote branch was deleted on merge.
fresh=${GIT_TIDY_FRESH_SECS:-600}

primary=$(dirname "$(git rev-parse --path-format=absolute --git-common-dir)")
# Where this process and its parents run: after `git -C <primary> tidy` or `cd <primary>`, the
# caller's shell or agent harness is still in its worktree, and removing it would end that session.
caller_cwds() {
  local pid=$PPID pids=$PPID
  while read -r pid < <(ps -o ppid= -p "$pid" 2>/dev/null) && ((pid > 1)); do pids+=" $pid"; done
  pwd -P
  if [[ -d /proc/self ]]; then
    for pid in $pids; do readlink "/proc/$pid/cwd" 2>/dev/null || true; done
  else # one lsof for all of them: each call takes about 0.1 s on macOS
    lsof -a -d cwd -Fn -p "${pids// /,}" 2>/dev/null | sed -n 's/^n//p' || true
  fi
}
cwds=$(caller_cwds)
git fetch -q --prune origin 2>/dev/null || echo "tidy: fetch failed, using cached remote refs" >&2
((dry)) || git worktree prune
base=$(git symbolic-ref -q --short refs/remotes/origin/HEAD || echo origin/main)
# origin/HEAD outlives a deleted default branch; a dangling base would fail every merged check.
if ! git rev-parse -q --verify "$base" >/dev/null; then
  echo "tidy: $base no longer exists, using origin/main (repair: git remote set-head origin -a)" >&2
  base=origin/main
fi
now=$(date +%s)

# Merged means every commit is in base, or has an equivalent patch there (squash of one commit),
# or GitHub merged a PR whose head is this exact commit (squash of several).
# Only branches that were pushed count: a never-pushed branch with no commits is a new session.
# A branch cut from base tracks it, which is not a push of its own.
pushed() {
  git config --get "branch.$1.remote" >/dev/null \
    && [[ $(git for-each-ref --format='%(upstream:short)' "refs/heads/$1") != "$base" ]]
}
# No gh, no auth or no network reads as not merged, so the local checks decide.
pr_merged() {
  local head oids
  head=$(git rev-parse -q --verify "refs/heads/$1") || return 1
  oids=$(gh pr list --head "$1" --state merged --json headRefOid --jq '.[].headRefOid' 2>/dev/null) || return 1
  grep -qxF "$head" <<<"$oids"
}
merged() {
  pushed "$1" || return 1
  git merge-base --is-ancestor "$1" "$base" || ! git cherry "$base" "$1" | grep -q '^+' || pr_merged "$1"
}
in_use() { # in_use <worktree path>
  local d
  while IFS= read -r d; do [[ $d == "$1" || $d == "$1"/* ]] && return 0; done <<<"$cwds"
  return 1
}
# .agent-local entries that outlive the branch belong in the primary; scratch beside them may go.
durable() { # durable <worktree path>: prints those entries that hold a file, or fails
  local entry names=''
  # notes/ counts only as a real directory, a second copy the vault never got; the link is skipped.
  for entry in handoff/ memory.md notes/ plan/ tickets/; do
    # -type f skips links: removing one (notes, a linked entry) loses nothing.
    [[ -n $(find "$1/.agent-local/${entry%/}" -type f -print -quit 2>/dev/null) ]] && names+="${names:+, }$entry"
  done
  [[ -n $names ]] && echo "$names"
}
drop() { # drop <worktree|branch> <path|name>
  if ((dry)); then echo "would remove $1 $2"; return; fi
  if [[ $1 == worktree ]]; then git worktree remove "$2"; else git branch -q -D "$2"; fi && echo "removed $1 $2"
}

path='' branch=''
while IFS= read -r line; do
  case $line in
    "worktree "*) path=${line#worktree } branch='' ;;
    "branch refs/heads/"*) branch=${line#branch refs/heads/} ;;
    '')
      [[ -z $path || $path == "$primary" ]] && continue
      if in_use "$path"; then echo "keep $path: you are in it (this shell or a parent process)"
      elif [[ $path == */.treehouse/* ]]; then echo "keep $path: treehouse worktree, use treehouse prune"
      elif [[ -z $branch ]]; then echo "keep $path: detached HEAD, check by hand"
      elif [[ -n $(git -C "$path" status --porcelain) ]]; then echo "keep $path: uncommitted work"
      elif [[ $(git for-each-ref --format='%(upstream:track)' "refs/heads/$branch") != '[gone]' ]] \
        && (( now - $(git log -1 --format=%ct "refs/heads/$branch") < fresh )); then
        echo "keep $path: committed in the last $((fresh / 60)) min"
      elif held=$(durable "$path"); then
        echo "keep $path: .agent-local has $held; move them to $primary/.agent-local or delete them"
      elif merged "$branch"; then
        drop worktree "$path" && drop branch "$branch"
      elif ! pushed "$branch"; then echo "keep $path: never pushed"
      else echo "keep $path: $branch not merged into $base"; fi
      path='' ;;
  esac
done < <(git worktree list --porcelain; echo)

default=${base#origin/}
for branch in $(git for-each-ref --format='%(if)%(worktreepath)%(then)%(else)%(refname:short)%(end)' refs/heads); do
  [[ $branch == "$default" ]] && continue
  if merged "$branch"; then drop branch "$branch"
  elif ! pushed "$branch"; then echo "keep branch $branch: never pushed"
  else echo "keep branch $branch: not merged into $base"; fi
done

git stash list --format='stash %gd (%cr): %gs' | sed 's/^/keep /'
