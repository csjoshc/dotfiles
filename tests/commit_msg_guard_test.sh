#!/usr/bin/env bash
# Tests for git/guard/reject-agent-trailer.sh through the template commit-msg stub and gh-guard.sh
# (PR text), in throwaway repos with a throwaway $HOME so the real ~/.config/git is never read.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
pass=0
failures=()

check() { # check <name> <condition exit status>
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}
# DrvFS can report executable files even when a fresh POSIX checkout would not.
for executable in git/guard/reject-agent-trailer.sh git/template/hooks/commit-msg tests/commit_msg_guard_test.sh; do
  mode=$(git -C "$repo" ls-files --stage -- "$executable")
  check "$executable has an executable Git mode" "$([[ $mode == '100755 '* ]]; echo $?)"
done
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
# Either would send `git config --global` past this HOME, into a file other runs share.
unset GIT_CONFIG_GLOBAL XDG_CONFIG_HOME
export HOME=$tmp/home GIT_CONFIG_NOSYSTEM=1
mkdir -p "$HOME/.config/git"
ln -s "$repo/git/guard/reject-agent-trailer.sh" "$HOME/.config/git/reject-agent-trailer"
# The template also installs the ref guard stub, which blocks commits on main without its guard.
ln -s "$repo/git/guard/protect-refs.sh" "$HOME/.config/git/protect-refs"
git config --global user.name t
git config --global user.email t@example.com
git config --global init.templateDir "$repo/git/template"

# On a feature branch: the ref guard only blocks main, master and dev, and --no-verify would skip
# this very hook.
r=$tmp/repo
git init -q -b feat "$r"
commit() { git -C "$r" commit -q --allow-empty -F - <<<"$1" 2>&1; }
blocked() { [[ $1 -ne 0 ]] && grep -q 'BLOCKED \[commit-msg\]' <<<"$2"; }
allowed() { [[ $1 -eq 0 ]]; }

out=$(commit $'feat: add a thing\n\nCo-Authored-By: Codebuff <noreply@codebuff.com>'); rc=$?
check "an agent co-author trailer is blocked" "$(blocked "$rc" "$out"; echo $?)"
out=$(commit $'feat: add a thing\n\nco-authored-by: claude <noreply@anthropic.com>'); rc=$?
check "a lowercase co-author trailer is blocked" "$(blocked "$rc" "$out"; echo $?)"
out=$(commit $'feat: add a thing\n\nGenerated with Codebuff 🤖'); rc=$?
check "a generated-with signature is blocked" "$(blocked "$rc" "$out"; echo $?)"
out=$(commit $'feat: add a thing\n\nCo-Authored-By: Jane Doe <jane@example.com>'); rc=$?
check "a human co-author passes" "$(allowed "$rc"; echo $?)"
for identity in \
  'Jane Thompson <jane@example.com>' \
  'Jane Doe <jane@company.com>' \
  'Claudette Doe <jane@example.com>' \
  'Claudeberg Doe <jane@example.com>' \
  'Jane Codexson <jane@example.com>' \
  'Devinson Doe <jane@example.com>' \
  'Jane Doe <mycodex@example.com>' \
  'Jane Doe <jane+claudette@example.com>' \
  'Jane Doe <jane_codexson@example.com>' \
  'Jane Doe <jane@claude.example>' \
  'Jane Doe <jane@openai.com>' \
  'Jane Doe <jane@codebuff.com>' \
  'Jane Doe <jane@my-codex-company.com>'; do
  out=$(commit "$(printf 'feat: add a thing\n\nCo-Authored-By: %s' "$identity")"); rc=$?
  check "a human co-author containing an agent substring passes: $identity" "$(allowed "$rc"; echo $?)"
done
for identity in \
  'Claude Code <noreply@example.com>' \
  'GitHub Copilot <noreply@example.com>' \
  'Review (CoDeX) <noreply@example.com>' \
  'Jane Doe <claude@example.com>' \
  'Jane Doe <claude+reviews@example.com>' \
  'Jane Doe <team.codex@example.com>' \
  'Jane Doe <copilot-bot@example.com>' \
  'Jane Doe <build_openai@example.com>'; do
  out=$(commit "$(printf 'feat: add a thing\n\nCo-Authored-By: %s' "$identity")"); rc=$?
  check "an agent token in the name or email local part is blocked: $identity" \
    "$(blocked "$rc" "$out"; echo $?)"
done
out=$(commit $'feat: add a thing\n\nCo-Authored-By: Codex <bot@example.com>\nCo-Authored-By: Jane Doe <jane@company.com>'); rc=$?
check "a later human co-author does not hide an agent" "$(blocked "$rc" "$out"; echo $?)"
out=$(commit $'feat: document the claude config\n\nNo trailer here, just prose about claude.'); rc=$?
check "an agent name in prose passes" "$(allowed "$rc"; echo $?)"
out=$(commit $'feat: add a thing\n\n# Co-Authored-By: Claude <noreply@anthropic.com>'); rc=$?
check "a commented-out trailer passes" "$(allowed "$rc"; echo $?)"

git -C "$r" commit -q --allow-empty -m "feat: base"
out=$(git -C "$r" commit -q --allow-empty --amend -F - <<<$'feat: base\n\nCo-Authored-By: Copilot <copilot@github.com>' 2>&1); rc=$?
check "an amend carrying a trailer is blocked" "$(blocked "$rc" "$out"; echo $?)"

check "the template installs an executable commit-msg stub" \
  "$(git -C "$r" ls-files -s >/dev/null; [[ -x $r/.git/hooks/commit-msg ]]; echo $?)"

out=$(commit $'feat: add a thing\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)'); rc=$?
check "an emoji-prefixed generated-with signature is blocked" "$(blocked "$rc" "$out"; echo $?)"

# gh-guard.sh checks PR text with the same guard; a fake gh records that it was reached.
mkdir -p "$tmp/fakebin"
printf '#!/bin/sh\necho REAL-GH "$@"\ncat >/dev/null\n' >"$tmp/fakebin/gh"; chmod +x "$tmp/fakebin/gh"
gh_guard() { PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" "$@" </dev/null 2>&1; }
pr_blocked() { [[ $1 -ne 0 ]] && grep -q 'BLOCKED \[pr-body\]' <<<"$2" && ! grep -q REAL-GH <<<"$2"; }
sig=$'## Summary\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)'
out=$(gh_guard pr create --title t --body "$sig"); rc=$?
check "pr create --body with a signature is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
out=$(gh_guard pr create --body="$sig"); rc=$?
check "pr create --body= with a signature is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
out=$(gh_guard pr edit 5 -b "$sig"); rc=$?
check "pr edit -b with a signature is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
out=$(gh_guard pr comment 5 --body "Co-Authored-By: Claude <noreply@anthropic.com>"); rc=$?
check "pr comment with a co-author line is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
printf '%s\n' "$sig" >"$tmp/body.md"
out=$(gh_guard pr create --body-file "$tmp/body.md"); rc=$?
check "pr create --body-file with a signature is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
out=$(PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" pr create -F - <<<"$sig" 2>&1); rc=$?
check "pr create -F - with a signature is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
out=$(gh_guard pr create --title t --body $'## Summary\n\nDocuments the claude config.'); rc=$?
check "a clean PR body reaches gh" "$([[ $rc -eq 0 ]] && grep -q REAL-GH <<<"$out"; echo $?)"
out=$(PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" pr create -F - <<<"clean" 2>&1); rc=$?
check "a clean stdin body is passed through to gh" "$([[ $rc -eq 0 ]] && grep -q REAL-GH <<<"$out"; echo $?)"
out=$(gh_guard pr view 5); rc=$?
check "other gh commands are untouched" "$([[ $rc -eq 0 ]] && grep -q REAL-GH <<<"$out"; echo $?)"

rm "$HOME/.config/git/reject-agent-trailer"
out=$(gh_guard pr create --body "$sig"); rc=$?
check "a missing guard warns and lets the PR through" \
  "$([[ $rc -eq 0 ]] && grep -q 'WARNING \[gh-guard\]' <<<"$out"; echo $?)"
out=$(commit $'feat: add a thing\n\nCo-Authored-By: Codebuff <noreply@codebuff.com>'); rc=$?
check "a missing guard warns and lets the commit through" \
  "$([[ $rc -eq 0 ]] && grep -q 'WARNING \[commit-msg\]' <<<"$out"; echo $?)"

# Clean install: bootstrap.sh makes the guard link, and a new repo then blocks a trailer.
# --no-sync keeps sync.py from cloning pinned skills into this checkout's skills/.vendor.
if [[ $(uname -s) == Darwin ]]; then
mkdir -p "$tmp/bin"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
for b in brew gh code omp; do printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/$b"; chmod +x "$tmp/bin/$b"; done
export HOME=$tmp/fresh
mkdir -p "$HOME/.local/bin"; : >"$HOME/AGENTS.md"
PATH=$tmp/bin:$PATH "$repo/bootstrap.sh" --no-sync >/dev/null 2>&1
check "bootstrap links ~/.config/git/reject-agent-trailer" \
  "$([[ -x $HOME/.config/git/reject-agent-trailer ]]; echo $?)"
git config --global init.templateDir "$HOME/.config/git/template"
git config --global user.name t
git config --global user.email t@example.com
r=$tmp/fresh-repo
git init -q -b feat "$r"
out=$(git -C "$r" commit -q --allow-empty -F - <<<$'feat: base\n\nCo-Authored-By: Codebuff <noreply@codebuff.com>' 2>&1); rc=$?
check "after a clean install, a new repo blocks a trailer" "$(blocked "$rc" "$out"; echo $?)"
else
  echo "SKIP clean install checks: bootstrap.sh is macOS only"
fi

echo "COMMIT-MSG GUARD TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
