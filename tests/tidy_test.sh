#!/usr/bin/env bash
# Tests for git/tidy.sh against a throwaway origin and clone, with no global config or hooks.
set -u
here=$(cd "$(dirname "$0")" && pwd)
tidy=$(dirname "$here")/git/tidy.sh
pass=0
failures=()
check() { if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi; }

tmp=$(cd "$(mktemp -d)" && pwd -P) # git reports resolved paths (/private/var on macOS)
trap 'rm -rf "$tmp"' EXIT
# This repo's git/ignore, not the host's, so .agent-local/ is ignored as on installed machines.
printf '[user]\n\tname = t\n\temail = t@t\n[init]\n\tdefaultBranch = main\n[core]\n\texcludesFile = %s\n' \
  "$(dirname "$here")/git/ignore" >"$tmp/gitconfig"
export GIT_CONFIG_GLOBAL=$tmp/gitconfig GIT_CONFIG_NOSYSTEM=1 GIT_TIDY_FRESH_SECS=0
g() { git -C "$tmp/repo" "$@" >/dev/null 2>&1; }
commit() { echo "$2" >"$1/$2"; git -C "$1" add -A && git -C "$1" commit -qm "$2"; }

# Fake gh: `pr list --head B --state S` prints the heads recorded in prs/S/B, as --jq would.
mkdir -p "$tmp/bin"
cat >"$tmp/bin/gh" <<'EOF'
#!/usr/bin/env bash
head='' state=open
while (($#)); do case $1 in --head) head=$2; shift ;; --state) state=$2; shift ;; esac; shift; done
cat "$(dirname "$0")/../prs/$state/$head" 2>/dev/null || true
EOF
chmod +x "$tmp/bin/gh"
export PATH=$tmp/bin:$PATH
pr() { mkdir -p "$tmp/prs/$1" && git -C "$tmp/repo" rev-parse "$2" >>"$tmp/prs/$1/$2"; } # pr <state> <branch>

git init -q --bare --template= "$tmp/origin.git"
git clone -q --template= "$tmp/origin.git" "$tmp/repo" 2>/dev/null
commit "$tmp/repo" base && g push -u origin main && g remote set-head origin main

# merged: pushed, merged with a merge commit, remote branch deleted.
g worktree add -b merged "$tmp/wt-merged" && commit "$tmp/wt-merged" m && g -C "$tmp/wt-merged" push -u origin merged
g merge --no-ff -m "merge merged" merged && g push origin main && g push origin --delete merged
# squashed: same, but main gets an equivalent patch instead of the commits.
g worktree add -b squashed "$tmp/wt-squash" && commit "$tmp/wt-squash" s && g -C "$tmp/wt-squash" push -u origin squashed
g cherry-pick squashed && g push origin main && g push origin --delete squashed
# fresh: a new worktree with no commits and no upstream, like a session that just started.
g worktree add -b fresh "$tmp/wt-fresh"
# dirty: merged, but with uncommitted work.
g worktree add -b dirty "$tmp/wt-dirty" && commit "$tmp/wt-dirty" d && g -C "$tmp/wt-dirty" push -u origin dirty
g merge --no-ff -m "merge dirty" dirty && g push origin main && echo wip >"$tmp/wt-dirty/wip"
# open: pushed and not merged. stale: a merged branch with no worktree.
g branch open && g -C "$tmp/repo" switch -q open && commit "$tmp/repo" o && g push -u origin open && g switch -q main
pr open open # an open PR at the branch head is not a merge
g branch stale main~1 && g push -u origin stale && g push origin --delete stale
echo stash >"$tmp/repo/base" && g stash push -m parked

out=$(cd "$tmp/repo" && "$tidy" -n 2>&1)
check "dry run names the merged worktree" "$(grep -q "would remove worktree $tmp/wt-merged" <<<"$out"; echo $?)"
check "dry run removes nothing" "$([[ -d $tmp/wt-merged ]]; echo $?)"

out=$(cd "$tmp/repo" && "$tidy" 2>&1)
check "merge-commit worktree removed" "$([[ ! -d $tmp/wt-merged ]] && ! git -C "$tmp/repo" rev-parse -q --verify merged >/dev/null; echo $?)"
check "squash-merged worktree removed" "$([[ ! -d $tmp/wt-squash ]] && ! git -C "$tmp/repo" rev-parse -q --verify squashed >/dev/null; echo $?)"
check "merged branch without a worktree deleted" "$(! git -C "$tmp/repo" rev-parse -q --verify stale >/dev/null; echo $?)"
check "never-pushed worktree kept" "$([[ -d $tmp/wt-fresh ]]; echo $?)"
check "dirty worktree kept and reported" "$([[ -f $tmp/wt-dirty/wip ]] && grep -q "keep $tmp/wt-dirty: uncommitted" <<<"$out"; echo $?)"
check "unmerged branch kept and reported" "$(git -C "$tmp/repo" rev-parse -q --verify open >/dev/null && grep -q "keep branch open: not merged" <<<"$out"; echo $?)"
check "stash listed, never dropped" "$(grep -q "parked" <<<"$out" && git -C "$tmp/repo" stash list | grep -q parked; echo $?)"
check "primary checkout untouched" "$([[ $(git -C "$tmp/repo" branch --show-current) == main ]]; echo $?)"

# A merged worktree with a commit from the last few minutes may still be in use, unless its
# remote branch is gone, which is how a merged PR looks with delete-branch-on-merge.
g worktree add -b recent "$tmp/wt-recent" && commit "$tmp/wt-recent" r && g -C "$tmp/wt-recent" push -u origin recent
g merge --no-ff -m "merge recent" recent && g push origin main
g worktree add -b landed "$tmp/wt-landed" && commit "$tmp/wt-landed" l && g -C "$tmp/wt-landed" push -u origin landed
g merge --no-ff -m "merge landed" landed && g push origin main && g push origin --delete landed
out=$(cd "$tmp/repo" && GIT_TIDY_FRESH_SECS=600 "$tidy" 2>&1)
check "recently committed worktree kept" "$([[ -d $tmp/wt-recent ]] && grep -q "keep $tmp/wt-recent: committed" <<<"$out"; echo $?)"
check "recent worktree with a deleted remote branch removed" "$([[ ! -d $tmp/wt-landed ]]; echo $?)"

# A worktree just cut from origin/main tracks it but has no work of its own: keep it, even once
# main's head commit is older than the freshness window.
g worktree add -b cut "$tmp/wt-cut" origin/main
sleep 2
out=$(cd "$tmp/repo" && GIT_TIDY_FRESH_SECS=1 "$tidy" 2>&1)
check "worktree cut from origin/main kept" "$([[ -d $tmp/wt-cut ]]; echo $?)"
check "worktree cut from origin/main says never pushed" "$(grep -q "keep $tmp/wt-cut: never pushed" <<<"$out"; echo $?)"

# A squash of several commits matches no single patch in main; only a merged PR at this head counts.
g worktree add -b multi "$tmp/wt-multi" && commit "$tmp/wt-multi" m1 && commit "$tmp/wt-multi" m2
g -C "$tmp/wt-multi" push -u origin multi && g merge --squash multi && g commit -m "squash multi" && g push origin main
pr merged multi
# onward: its PR merged, then it got another commit, which still needs a person.
g worktree add -b onward "$tmp/wt-onward" && commit "$tmp/wt-onward" n1 && commit "$tmp/wt-onward" n2
g -C "$tmp/wt-onward" push -u origin onward && g merge --squash onward && g commit -m "squash onward" && g push origin main
pr merged onward && commit "$tmp/wt-onward" n3 && g -C "$tmp/wt-onward" push

# Without a working gh, tidy falls back to the local checks and keeps the multi-commit squash.
mkdir -p "$tmp/noauth" "$tmp/nogh"
printf '#!/usr/bin/env bash\necho "gh auth login" >&2; exit 4\n' >"$tmp/noauth/gh" && chmod +x "$tmp/noauth/gh"
for tool in bash git dirname date grep sed; do ln -s "$(command -v "$tool")" "$tmp/nogh/$tool"; done
out=$(cd "$tmp/repo" && PATH=$tmp/noauth:$PATH "$tidy" 2>&1); rc=$?
check "gh unauthenticated: tidy exits 0" "$rc"
check "gh unauthenticated: multi-commit squash kept" "$([[ -d $tmp/wt-multi ]] && grep -q "keep $tmp/wt-multi: multi not merged" <<<"$out"; echo $?)"
out=$(cd "$tmp/repo" && PATH=$tmp/nogh "$tidy" 2>&1); rc=$?
check "gh missing: tidy exits 0" "$rc"
check "gh missing: multi-commit squash kept" "$([[ -d $tmp/wt-multi ]] && grep -q "keep $tmp/wt-multi: multi not merged" <<<"$out"; echo $?)"
check "gh missing: no command-not-found noise" "$(! grep -q 'not found' <<<"$out"; echo $?)"

out=$(cd "$tmp/repo" && "$tidy" 2>&1)
check "multi-commit squash removed once its PR merged at this head" "$([[ ! -d $tmp/wt-multi ]] && ! git -C "$tmp/repo" rev-parse -q --verify multi >/dev/null; echo $?)"
check "commits after the merged PR head kept" "$([[ -d $tmp/wt-onward ]] && grep -q "keep $tmp/wt-onward: onward not merged" <<<"$out"; echo $?)"

# A session in a worktree that runs `git -C <primary> tidy` still has its shell or harness there;
# removing that worktree would end the session, so it waits for a run from elsewhere.
ln -s "$tidy" "$tmp/bin/git-tidy"
g worktree add -b mine "$tmp/wt-mine" && commit "$tmp/wt-mine" mine && g -C "$tmp/wt-mine" push -u origin mine
g merge --no-ff -m "merge mine" mine && g push origin main && g push origin --delete mine
out=$(cd "$tmp/wt-mine" && git -C "$tmp/repo" tidy 2>&1; :) # `:` keeps this shell as git's parent
check "caller's worktree kept under git -C" "$([[ -d $tmp/wt-mine ]] && grep -q "keep $tmp/wt-mine: you are in it" <<<"$out"; echo $?)"
out=$(cd "$tmp/repo" && "$tidy" 2>&1)
check "caller's worktree removed by a later run from elsewhere" "$([[ ! -d $tmp/wt-mine ]]; echo $?)"

# .agent-local/ state that outlives a branch keeps a merged worktree, even dry; scratch beside it
# (logs, PR-body drafts, the notes link) and empty directories go with the worktree; a real notes
# directory is a copy the vault never got, so it stays.
landed() { # landed <name>: worktree wt-<name> whose branch was pushed, merged, and deleted on origin
  g worktree add -b "$1" "$tmp/wt-$1" && commit "$tmp/wt-$1" "$1" && g -C "$tmp/wt-$1" push -u origin "$1"
  g merge --no-ff -m "merge $1" "$1" && g push origin main && g push origin --delete "$1"
}
put() { mkdir -p "$(dirname "$1")" && echo state >"$1"; }
held() { echo "keep $tmp/wt-$1: .agent-local has $2; move them to $tmp/repo/.agent-local or delete them"; }
for name in handoff memory notes plan tickets pair scratch empty; do landed "$name"; done
put "$tmp/wt-handoff/.agent-local/handoff/h.md"
put "$tmp/wt-memory/.agent-local/memory.md"
put "$tmp/wt-notes/.agent-local/notes/n.md"
put "$tmp/wt-plan/.agent-local/plan/topic/PLAN.md"
put "$tmp/wt-tickets/.agent-local/tickets/001-x.md"
put "$tmp/wt-pair/.agent-local/handoff/h.md" && put "$tmp/wt-pair/.agent-local/memory.md"
put "$tmp/wt-scratch/.agent-local/logs/run.log" && put "$tmp/wt-scratch/.agent-local/pr-body.md"
put "$tmp/vault/n.md" && ln -s "$tmp/vault" "$tmp/wt-scratch/.agent-local/notes"
mkdir -p "$tmp/wt-empty/.agent-local/handoff" "$tmp/wt-empty/.agent-local/plan" "$tmp/wt-empty/.agent-local/tickets/tdd"
out=$(cd "$tmp/repo" && "$tidy" -n 2>&1)
check "dry run reports the keep for durable state" "$(grep -qxF "$(held handoff handoff/)" <<<"$out" \
  && ! grep -q "would remove worktree $tmp/wt-handoff" <<<"$out"; echo $?)"
out=$(cd "$tmp/repo" && "$tidy" 2>&1)
for entry in handoff/ memory.md notes/ plan/ tickets/; do
  name=${entry%/} && name=${name%.md}
  check "merged worktree kept for .agent-local/$entry" "$([[ -d $tmp/wt-$name ]] \
    && grep -qxF "$(held "$name" "$entry")" <<<"$out"; echo $?)"
done
check "merged worktree with two durable entries kept, both named" "$(grep -qxF "$(held pair "handoff/, memory.md")" <<<"$out"; echo $?)"
check "merged worktree with only scratch removed, vault kept" "$([[ ! -d $tmp/wt-scratch && -f $tmp/vault/n.md ]]; echo $?)"
check "merged worktree with empty durable directories removed" "$([[ ! -d $tmp/wt-empty ]]; echo $?)"

# A branch named like a path in the primary (the file "base") once made tidy's git log fatal.
g worktree add -b base "$tmp/wt-base" && commit "$tmp/wt-base" b && g -C "$tmp/wt-base" push -u origin base
out=$(cd "$tmp/repo" && "$tidy" 2>&1)
check "branch named like a file: no fatal" "$(! grep -q 'fatal' <<<"$out"; echo $?)"
check "branch named like a file: kept as not merged" "$(grep -q "keep $tmp/wt-base: base not merged" <<<"$out"; echo $?)"

# origin/HEAD left pointing at a deleted branch (the old default): fall back to origin/main.
g worktree add -b late "$tmp/wt-late" && commit "$tmp/wt-late" late && g -C "$tmp/wt-late" push -u origin late
g merge --no-ff -m "merge late" late && g push origin main && g push origin --delete late
git -C "$tmp/repo" symbolic-ref refs/remotes/origin/HEAD refs/remotes/origin/retired
out=$(cd "$tmp/repo" && "$tidy" 2>&1); rc=$?
check "dangling origin/HEAD: tidy exits 0" "$rc"
check "dangling origin/HEAD: no fatal" "$(! grep -q 'fatal' <<<"$out"; echo $?)"
check "dangling origin/HEAD: merged worktree still removed" "$([[ ! -d $tmp/wt-late ]]; echo $?)"
check "dangling origin/HEAD: says what it used" "$(grep -q 'using origin/main' <<<"$out"; echo $?)"

echo "TIDY TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
