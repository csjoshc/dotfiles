#!/usr/bin/env bash
# Tests for git/guard/warn-leave-main.sh through the template post-checkout stub, in throwaway
# repos with a throwaway $HOME so the real ~/.config/git is never read.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# Either would send `git config --global` past this HOME, into a file other runs share.
unset GIT_CONFIG_GLOBAL XDG_CONFIG_HOME
export HOME=$tmp/home GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME/.config/git"
ln -s "$repo/git/guard/warn-leave-main.sh" "$HOME/.config/git/warn-leave-main"
# The template also installs the ref guard stub, which blocks commits to main without its guard.
ln -s "$repo/git/guard/protect-refs.sh" "$HOME/.config/git/protect-refs"
git config --global user.name t
git config --global user.email t@example.com
git config --global init.templateDir "$repo/git/template"

new_repo() { # new_repo <dir> <initial branch>
  git init -q -b "$2" "$1"
  git -C "$1" commit -q --allow-empty -m init
}
warned() { grep -q 'WARNING \[main-guard\]' <<<"$1"; }
link_points_to() {
  [[ -L $1 ]] || return 1
  [[ $(python3 -c 'import os,sys; p=sys.argv[1]; t=os.readlink(p); print(os.path.abspath(t if os.path.isabs(t) else os.path.join(os.path.realpath(os.path.dirname(p)), t)))' "$1") == \
     $(python3 -c 'import os,sys; print(os.path.abspath(sys.argv[1]))' "$2") ]]
}

r=$tmp/primary; new_repo "$r" main
out=$(git -C "$r" switch -c feat 2>&1)
check "leaving main in the primary checkout warns" "$(warned "$out"; echo $?)"
check "the warning names the branch" "$(grep -q 'now on feat, not main' <<<"$out"; echo $?)"
out=$(git -C "$r" switch main 2>&1)
check "returning to main is silent" "$(! warned "$out"; echo $?)"
out=$(git -C "$r" checkout -q --detach 2>&1)
check "a detached HEAD in the primary checkout warns" "$(warned "$out"; echo $?)"
git -C "$r" switch -q main 2>/dev/null
out=$(git -C "$r" worktree add -q -b wt "$tmp/wt" 2>&1)
check "a linked worktree on a branch is silent" "$(! warned "$out"; echo $?)"
out=$(git -C "$tmp/wt" switch -c wt2 2>&1)
check "switching inside a linked worktree is silent" "$(! warned "$out"; echo $?)"
echo x >"$r/f"; git -C "$r" add f; git -C "$r" commit -qm f; echo y >"$r/f"
out=$(git -C "$r" checkout -- f 2>&1)
check "a file checkout is silent" "$(! warned "$out"; echo $?)"

r=$tmp/master; new_repo "$r" master
out=$(git -C "$r" switch -c feat 2>&1)
check "master counts as home when there is no main" "$(warned "$out"; echo $?)"

r=$tmp/trunk; new_repo "$r" trunk
out=$(git -C "$r" switch -c feat 2>&1)
check "a repo with neither main nor master is silent" "$(! warned "$out"; echo $?)"

rm "$HOME/.config/git/warn-leave-main"
r=$tmp/noguard; new_repo "$r" main
out=$(git -C "$r" switch -c feat 2>&1); rc=$?
check "a missing guard is silent and lets the checkout through" "$([[ $rc -eq 0 ]] && ! warned "$out"; echo $?)"

# Clean install: bootstrap.sh makes the guard links, the agent sets init.templateDir, and a new
# repo then warns. Stub brew, gh and code keep bootstrap off the network (see git_test.py), and
# --no-sync keeps sync.py from cloning pinned skills into this checkout's skills/.vendor.
if [[ $(uname -s) == Darwin ]]; then
mkdir -p "$tmp/bin"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
for b in brew gh code omp; do printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/$b"; chmod +x "$tmp/bin/$b"; done
export HOME=$tmp/fresh
mkdir -p "$HOME/.local/bin"; : >"$HOME/AGENTS.md"
boot() { PATH=$tmp/bin:$PATH "$repo/bootstrap.sh" --no-sync 2>&1; }
boot >/dev/null
for pair in guard/protect-branches.sh:protect-branches guard/protect-refs.sh:protect-refs \
  guard/warn-leave-main.sh:warn-leave-main guard/reject-agent-trailer.sh:reject-agent-trailer \
  template:template; do
  check "bootstrap links ~/.config/git/${pair#*:}" \
    "$(link_points_to "$HOME/.config/git/${pair#*:}" "$repo/git/${pair%%:*}"; echo $?)"
done
out=$(boot)
check "a second bootstrap run leaves the guard links alone" \
  "$(! grep -E '^(link|backup) .*\.config/git/' <<<"$out" >/dev/null; echo $?)"
git config --global init.templateDir "$HOME/.config/git/template"
git config --global user.name t
git config --global user.email t@example.com
r=$tmp/fresh-repo; new_repo "$r" main
out=$(git -C "$r" switch -c x 2>&1)
check "after a clean install, leaving main in a new repo warns" "$(warned "$out"; echo $?)"
else
  # bootstrap.sh exits off macOS; the template hooks still run from the repo's own template.
  echo "SKIP clean install checks: bootstrap.sh is macOS only"
  git config --global init.templateDir "$repo/git/template"
fi

# ref guard: pack-refs --prune (run by gc and maintenance) must pass; a real delete must not.
r=$tmp/refguard; new_repo "$r" main
git -C "$r" pack-refs --all --prune >/dev/null 2>&1; rc=$?
check "pack-refs --prune passes the ref guard" "$rc"
check "pack-refs --prune leaves main in place" "$(git -C "$r" rev-parse -q --verify refs/heads/main >/dev/null; echo $?)"
# A fresh repo, so main is still loose and gc has something to prune.
r3=$tmp/refguard-gc; new_repo "$r3" main
# gc exits 0 even when its pack-refs step fails, so read the output.
out=$(git -C "$r3" gc 2>&1)
check "gc passes the ref guard" "$(! grep -q 'BLOCKED \[ref-guard\]' <<<"$out"; echo $?)"
out=$(git -C "$r" update-ref -d refs/heads/main 2>&1); rc=$?
check "a real delete of a packed main is still blocked" "$([[ $rc -ne 0 ]] && grep -q 'cannot delete main' <<<"$out"; echo $?)"
r2=$tmp/refguard-loose; new_repo "$r2" main
out=$(git -C "$r2" update-ref -d refs/heads/main 2>&1); rc=$?
check "a real delete of a loose main is still blocked" "$([[ $rc -ne 0 ]] && grep -q 'cannot delete main' <<<"$out"; echo $?)"

echo "MAIN GUARD TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
