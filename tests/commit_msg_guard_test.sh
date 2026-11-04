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
for line in \
  'Co-authored with Claude' \
  'Co-authored by Claude Code' \
  'Coauthored-by: Claude' \
  'co-written by Codex' \
  'Co-developed-by: Claude <noreply@anthropic.com>' \
  'Co-author: Cursor' \
  '- Co-authored-by: Copilot <noreply@github.com>' \
  'Assisted-by: Claude' \
  'Written by Claude' \
  'Authored by Cursor' \
  'Generated using Claude Code' \
  'Created via Codex' \
  'Made with Cursor' \
  'Generated with the help of Claude'; do
  out=$(commit "$(printf 'feat: add a thing\n\n%s' "$line")"); rc=$?
  check "a trailer or signature variant is blocked: $line" "$(blocked "$rc" "$out"; echo $?)"
done
for line in \
  'Co-authored with Jane Doe' \
  'Co-authored by Jane Doe and Sam Lee' \
  'Co-authored-by Jane Doe <jane@claude.example>' \
  'Co-authored the claude config with Jane' \
  'Assisted by Jane Doe' \
  'Written by hand' \
  'Generated by the compiler' \
  'Generated by the company tooling' \
  'Created by hand to decline requests' \
  'Made without claude' \
  'Written bylaws for claude'; do
  out=$(commit "$(printf 'feat: add a thing\n\n%s' "$line")"); rc=$?
  check "a human co-author or prose passes: $line" "$(allowed "$rc"; echo $?)"
done

git -C "$r" commit -q --allow-empty -m "feat: base"
out=$(git -C "$r" commit -q --allow-empty --amend -F - <<<$'feat: base\n\nCo-Authored-By: Copilot <copilot@github.com>' 2>&1); rc=$?
check "an amend carrying a trailer is blocked" "$(blocked "$rc" "$out"; echo $?)"

check "the template installs an executable commit-msg stub" \
  "$(git -C "$r" ls-files -s >/dev/null; [[ -x $r/.git/hooks/commit-msg ]]; echo $?)"

out=$(commit $'feat: add a thing\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)'); rc=$?
check "an emoji-prefixed generated-with signature is blocked" "$(blocked "$rc" "$out"; echo $?)"

# gh-guard.sh checks PR text with the same guard; a fake gh records that it was reached.
mkdir -p "$tmp/fakebin"
printf '#!/bin/sh\necho REAL-GH "$@"\necho STDIN "$(cat)"\n' >"$tmp/fakebin/gh"; chmod +x "$tmp/fakebin/gh"
gh_guard() { PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" "$@" </dev/null 2>&1; }
pr_blocked() { [[ $1 -ne 0 ]] && grep -q 'BLOCKED \[gh-text\]' <<<"$2" && ! grep -q REAL-GH <<<"$2"; }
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
out=$(gh_guard issue list --search "Generated with Claude"); rc=$?
check "a search that names an agent is untouched" "$([[ $rc -eq 0 ]] && grep -q REAL-GH <<<"$out"; echo $?)"

# gh issue and gh release post free text too.
gh_blocked() { # gh_blocked <name> <gh args...>
  local name=$1; shift
  out=$(gh_guard "$@"); rc=$?
  check "$name" "$(pr_blocked "$rc" "$out"; echo $?)"
}
gh_passes() { # gh_passes <name> <gh args...>
  local name=$1; shift
  out=$(gh_guard "$@"); rc=$?
  check "$name" "$([[ $rc -eq 0 ]] && grep -q REAL-GH <<<"$out"; echo $?)"
}
gh_blocked "issue create --body with a signature is blocked" issue create --title t --body "$sig"
gh_blocked "issue comment -b with a signature is blocked" issue comment 5 -b "$sig"
gh_blocked "issue edit --body-file with a signature is blocked" issue edit 5 --body-file "$tmp/body.md"
gh_blocked "release create --notes with a signature is blocked" release create v1 --notes "$sig"
gh_blocked "release create -n with a signature is blocked" release create v1 -n "$sig"
gh_blocked "release edit --notes-file with a signature is blocked" release edit v1 --notes-file "$tmp/body.md"
gh_blocked "release create -F with a signature is blocked" release create v1 -F "$tmp/body.md"
gh_blocked "release create -F<file> with a signature is blocked" release create v1 "-F$tmp/body.md"
gh_blocked "release create with a co-authored-with line is blocked" release create v1 --notes "Co-authored with Claude"
gh_passes "a clean issue body reaches gh" issue create --title t --body "Documents the claude config."
gh_passes "clean release notes reach gh" release create v1 --notes "Fixes a crash."
gh_passes "a human co-author in release notes reaches gh" release create v1 --notes "Co-authored with Jane Doe"
gh_passes "release list is untouched" release list

# gh api carries text in fields and --input; a commit message goes in message=.
msg=$'feat: add a thing\n\nCo-Authored-By: Claude <noreply@anthropic.com>'
json='{"message":"feat: add a thing\n\nCo-Authored-By: Claude <noreply@anthropic.com>"}'
printf '%s\n' "$json" >"$tmp/input.json"
printf 'message=%s\n' "$msg" >"$tmp/field.txt"
gh_blocked "api -f message= with a trailer is blocked" api -X PUT repos/o/r/contents/f -f message="$msg" -f content=eA==
gh_blocked "api --raw-field= with a trailer is blocked" api repos/o/r/contents/f --raw-field="message=$msg"
gh_blocked "api -F message=@file with a trailer is blocked" api repos/o/r/contents/f -F message=@"$tmp/body.md"
gh_blocked "api -fmessage= with a trailer is blocked" api repos/o/r/contents/f "-fmessage=$msg"
gh_blocked "api flags before the endpoint are read" api -X POST -f body="$sig" repos/o/r/issues/5/comments
gh_blocked "api --input file with a JSON trailer is blocked" api -X PUT repos/o/r/contents/f --input "$tmp/input.json"
gh_blocked "api --input=file with a JSON trailer is blocked" api -X PUT repos/o/r/contents/f "--input=$tmp/input.json"
gh_blocked "api GraphQL body with a signature is blocked" api graphql -f query='mutation { addComment(input: {subjectId: "X", body: "Generated with Claude Code"}) { clientMutationId } }'
gh_blocked "api GraphQL body with an escaped newline is blocked" api graphql -f query='mutation { addComment(input: {subjectId: "X", body: "Done.\n\nCo-authored with Claude"}) { clientMutationId } }'
out=$(PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" api -X PUT repos/o/r/contents/f --input - <<<"$json" 2>&1); rc=$?
check "api --input - with a JSON trailer is blocked" "$(pr_blocked "$rc" "$out"; echo $?)"
gh_passes "a clean api field reaches gh" api repos/o/r/issues/5/comments -f body="Documents the claude config."
gh_passes "a human co-author in an api message reaches gh" api repos/o/r/contents/f -f message=$'feat: x\n\nCo-Authored-By: Jane Doe <jane@example.com>'
gh_passes "a GraphQL query reaches gh" api graphql -f query='query { viewer { login } }'
gh_passes "a bare api GET reaches gh" api user
out=$(PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" api -X POST repos/o/r/issues --input - <<<'{"body":"clean"}' 2>&1); rc=$?
check "a clean api --input - body is passed through to gh" \
  "$([[ $rc -eq 0 ]] && grep -q 'STDIN {"body":"clean"}' <<<"$out"; echo $?)"
# The stdin copy must not let a merge skip its confirmation.
out=$(PATH=$tmp/fakebin:$PATH "$repo/git/gh-guard.sh" api -X PUT repos/o/r/pulls/5/merge --input - <<<'{}' 2>&1); rc=$?
check "an api merge with stdin input still needs the terminal confirmation" \
  "$([[ $rc -ne 0 ]] && grep -q 'BLOCKED \[gh-guard\]: cannot merge' <<<"$out" && ! grep -q REAL-GH <<<"$out"; echo $?)"

# Text that cannot be read cannot be checked, so it blocks.
unreadable() { # unreadable <name> <gh args...>
  local name=$1; shift
  out=$(gh_guard "$@"); rc=$?
  check "$name" "$([[ $rc -ne 0 ]] && grep -q 'BLOCKED \[gh-guard\]: cannot read' <<<"$out" && ! grep -q REAL-GH <<<"$out"; echo $?)"
}
unreadable "pr create --body-file with a missing file is blocked" pr create --body-file "$tmp/missing.md"
unreadable "pr create -F with a missing file is blocked" pr create -F "$tmp/missing.md"
unreadable "issue comment --body-file= with a missing file is blocked" issue comment 5 "--body-file=$tmp/missing.md"
unreadable "release create --notes-file with a missing file is blocked" release create v1 --notes-file "$tmp/missing.md"
unreadable "api --input with a missing file is blocked" api -X POST repos/o/r/issues --input "$tmp/missing.json"
unreadable "api -F key=@file with a missing file is blocked" api -X POST repos/o/r/issues -F body=@"$tmp/missing.md"
if [[ $(id -u) -ne 0 ]]; then
  : >"$tmp/locked.md"; chmod 000 "$tmp/locked.md"
  unreadable "pr create --body-file with an unreadable file is blocked" pr create --body-file "$tmp/locked.md"
fi
gh_passes "a literal @ in an api -f value is not a file" api repos/o/r/issues/5/comments -f body="@dependabot rebase"

rm "$HOME/.config/git/reject-agent-trailer"
out=$(gh_guard pr create --body "$sig"); rc=$?
check "a missing guard warns and lets the PR through" \
  "$([[ $rc -eq 0 ]] && grep -q 'WARNING \[gh-guard\]' <<<"$out"; echo $?)"
out=$(gh_guard api repos/o/r/issues/5/comments -f body="$sig"); rc=$?
check "a missing guard warns and lets an api body through" \
  "$([[ $rc -eq 0 ]] && grep -q 'WARNING \[gh-guard\]' <<<"$out" && grep -q REAL-GH <<<"$out"; echo $?)"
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
