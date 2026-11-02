#!/usr/bin/env bash
# Tests for skills/brew-drift: a fake brew over synthetic fixtures; nothing real is read or touched.
set -u
here=$(cd "$(dirname "$0")" && pwd)
script=$(dirname "$here")/skills/brew-drift/scripts/brew-drift.sh
pass=0
failures=()
check() { if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
mkdir -p "$tmp/bin" "$tmp/repo"
cat >"$tmp/repo/Brewfile" <<'B'
brew "git"
brew "acme/tap/widget"
cask "obsidian"
B
printf 'Optional: `brew install foo bar`.\nApps: `brew install --cask baz`.\n' >"$tmp/repo/BOM.md"
# The fake brew serves FAKE_LEAVES, FAKE_FORMULAE and FAKE_CASKS, one name per line.
cat >"$tmp/bin/brew" <<'B'
#!/bin/sh
case "$*" in
  "leaves --installed-on-request") printf '%s' "$FAKE_LEAVES" ;;
  "list --formula") printf '%s' "$FAKE_FORMULAE" ;;
  "list --cask") printf '%s' "$FAKE_CASKS" ;;
  *) echo "unexpected brew call: $*" >&2; exit 99 ;;
esac
B
chmod +x "$tmp/bin/brew"
audit() { # audit <leaves> <formulae> <casks>
  out=$(PATH=$tmp/bin:$PATH DOTFILES_REPO=$tmp/repo FAKE_LEAVES=$1 FAKE_FORMULAE=$2 FAKE_CASKS=$3 "$script" 2>&1); rc=$?
}

audit $'git\nwidget\nfoo\n' $'git\nwidget\nfoo\nlibdep\n' $'obsidian\nbaz\n'
check "clean machine exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
check "clean machine says clean" "$([[ $out == "brew-drift: clean" ]]; echo $?)"

audit $'git\nwidget\nnvm\n' $'git\nwidget\nnvm\n' $'obsidian\nslack\n'
check "drift exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
check "hand-installed formula is UNDECLARED" "$(grep -qx 'UNDECLARED nvm' <<<"$out"; echo $?)"
check "hand-installed cask is UNDECLARED" "$(grep -qx 'UNDECLARED slack' <<<"$out"; echo $?)"
check "declared items are not reported" "$(! grep -q 'git\|widget\|obsidian' <<<"$out"; echo $?)"

audit $'git\n' $'git\n' $'obsidian\n'
check "uninstalled Brewfile formula exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
check "tap-prefixed Brewfile entry is MISSING by short name" "$(grep -qx 'MISSING    widget' <<<"$out"; echo $?)"

# A declared formula that something depends on leaves `leaves` but is still installed.
audit $'widget\n' $'git\nwidget\n' $'obsidian\n'
check "declared dependency-only formula is not MISSING" "$(! grep -q 'MISSING' <<<"$out" && [[ $rc -eq 0 ]]; echo $?)"

out=$(PATH=/usr/bin:/bin DOTFILES_REPO=$tmp/repo "$script" 2>&1); rc=$?
check "no brew exits 2" "$([[ $rc -eq 2 ]]; echo $?)"

echo "BREW DRIFT TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
