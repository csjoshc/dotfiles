#!/usr/bin/env bash
# Tests for bootstrap.sh --status: base link health, WezTerm config shadows and uncommitted edits.
# Runs a committed copy of this repo, so the dirty check does not depend on your working tree,
# against throwaway homes with a no-op brew. Nothing real is touched.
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
mkdir -p "$tmp/bin"
python_bin=$(command -v python3.12 || command -v python3)
ln -s "$python_bin" "$tmp/bin/python3"
printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/brew"
chmod +x "$tmp/bin/brew"
copy=$tmp/repo
rsync -a --exclude .git "$repo/" "$copy/"
# Skill links are sync.py's own suite; a fresh --no-sync home has none, so the audit is a stub here.
printf 'import sys\nsys.exit(0)\n' >"$copy/skills/sync/sync.py"
git -C "$copy" init -q && git -C "$copy" add -A \
  && git -C "$copy" -c user.name=t -c user.email=t@t -c commit.gpgsign=false commit -qm copy
boot=$copy/bootstrap.sh
# The expected link count comes from BASE_LINKS itself, so adding a link does not break the test.
n=$(awk '/^BASE_LINKS=\(/,/^\)/' "$boot" | grep -c '^  [^#]')
# WEZTERM_CONFIG_FILE is unset because these tests usually run inside WezTerm, which sets it.
seed_home() {
  mkdir -p "$1/.local/bin"
  printf '#!/bin/sh\necho "omp/18.12.2"\n' >"$1/.local/bin/omp"
  chmod +x "$1/.local/bin/omp"
  mkdir -p "$1/.omp/agent"
  : >"$1/.omp/agent/config.yml"
}
test_path=$tmp/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
# No installed apps: the iTerm2 and Warp checks read the real app and would judge this machine.
mkdir -p "$tmp/apps"
export BOOTSTRAP_APPS_DIR=$tmp/apps
run() { seed_home "$1"; HOME=$1 PATH=$test_path env -u WEZTERM_CONFIG_FILE "$boot" "${@:2}" 2>&1; }
status() { out=$(run "$1" --status); rc=$?; }
new_home() { local h; h=$(mktemp -d "$tmp/h.XXXX"); seed_home "$h"; run "$h" --no-sync >"$h/install.log"; echo "$h"; }

# 1. A fresh install is all ok, and the end of the run says nothing about links.
h=$(new_home)
status "$h"
check "fresh install: every base link ok" "$(grep -q "^base links ok=$n problems=0$" <<<"$out"; echo $?)"
check "fresh install: exit 0" "$rc"
check "fresh install: no DIRTY on a clean repo" "$(! grep -q '^DIRTY' <<<"$out"; echo $?)"
check "clean run: no link summary at the end" "$(! grep -q '^base links' "$h/install.log"; echo $?)"

if [[ -d /opt/homebrew/opt/gh/bin || -d /usr/local/opt/gh/bin ]]; then
  ln -s "$copy/git/gh-guard.sh" "$tmp/bin/gh"
  status "$h"
  check "the managed gh guard keeps status healthy" "$rc"
  check "the managed gh guard is not a shadow" "$([[ $out != *'SHADOW   gh '* ]]; echo $?)"
  rm "$tmp/bin/gh"
  printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/gh"
  chmod +x "$tmp/bin/gh"
  status "$h"
  check "an unrelated gh still fails status" "$([[ $rc -eq 1 ]]; echo $?)"
  check "an unrelated gh is reported as a shadow" "$([[ $out == *'SHADOW   gh '* ]]; echo $?)"
  rm "$tmp/bin/gh"
else
  echo "SKIP: gh shadow checks require Homebrew gh"
fi

# 1b. The WezTerm build pin: a different build is named and fails, the pinned one and a missing
# app are silent. WEZTERM_APP points --status at a stub binary.
printf '#!/bin/sh\necho "wezterm 20990101-000000-deadbeef"\n' >"$tmp/bin/wez-other"
chmod +x "$tmp/bin/wez-other"
pinned=$(sed -n 's/^WEZTERM_KNOWN_GOOD=//p' "$boot")
printf '#!/bin/sh\necho "wezterm %s"\n' "$pinned" >"$tmp/bin/wez-pinned"
chmod +x "$tmp/bin/wez-pinned"
out=$(WEZTERM_APP=$tmp/bin/wez-other run "$h" --status); rc=$?
check "another WezTerm build is BUILD" "$(grep -q "^BUILD    WezTerm is 20990101-000000-deadbeef, the config was checked on $pinned" <<<"$out"; echo $?)"
check "another build exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
out=$(WEZTERM_APP=$tmp/bin/wez-pinned run "$h" --status); rc=$?
check "the pinned build prints nothing" "$(! grep -q '^BUILD' <<<"$out" && [[ $rc -eq 0 ]]; echo $?)"
out=$(WEZTERM_APP=$tmp/bin/no-such-wezterm run "$h" --status); rc=$?
check "no WezTerm app prints nothing" "$(! grep -q '^BUILD' <<<"$out" && [[ $rc -eq 0 ]]; echo $?)"
out=$(WEZTERM_APP=$tmp/bin/wez-other run "$h" --no-sync --wezterm --dry-run)
check "an opted-in install run names the build too" "$(grep -q '^BUILD' <<<"$out"; echo $?)"
out=$(WEZTERM_APP=$tmp/bin/wez-other run "$h" --no-sync --dry-run)
check "without --wezterm the build is not checked at install" "$(! grep -q '^BUILD' <<<"$out"; echo $?)"

# 2. Each way a link can go wrong is named and fails the status.
cfg=$h/.config/wezterm/wezterm.lua
rm "$cfg"; echo 'return {}' >"$cfg"
status "$h"
check "a real file over the link is REPLACED" "$(grep -q "^REPLACED $cfg" <<<"$out"; echo $?)"
check "REPLACED exits 1" "$(( rc == 1 ? 0 : 1 ))"
rm "$cfg"; ln -s /nowhere/wezterm.lua "$cfg"
status "$h"
check "a link elsewhere is WRONG" "$(grep -q "^WRONG    $cfg -> /nowhere/wezterm.lua" <<<"$out"; echo $?)"
rm "$cfg"
status "$h"
check "a removed link is MISSING" "$(grep -q "^MISSING  $cfg" <<<"$out"; echo $?)"
check "one problem is counted once" "$(grep -q "^base links ok=$((n - 1)) problems=1$" <<<"$out"; echo $?)"
mv "$copy/wezterm/lib" "$tmp/lib.aside"
status "$h"
check "a link whose source is gone is BROKEN" "$(grep -q "^BROKEN   $h/.config/wezterm/lib" <<<"$out"; echo $?)"
mv "$tmp/lib.aside" "$copy/wezterm/lib"

# 3. A full run repairs the links (keeping the stray file as a backup).
echo 'return {}' >"$cfg"
run "$h" --no-sync >/dev/null
status "$h"
check "a re-run repairs a replaced link" "$(grep -q "^base links ok=$n problems=0$" <<<"$out"; echo $?)"
check "the replaced file is kept as a backup" "$(ls "$cfg".pre-bootstrap.* >/dev/null 2>&1; echo $?)"

# 4. Anything that makes WezTerm read another config is a SHADOW.
echo 'return {}' >"$h/.wezterm.lua"
status "$h"
check "a home .wezterm.lua is a SHADOW" "$(grep -q "^SHADOW   $h/.wezterm.lua" <<<"$out"; echo $?)"
check "SHADOW exits 1" "$(( rc == 1 ? 0 : 1 ))"
out=$(run "$h" --no-sync)
check "the end of a full run reports the SHADOW" "$(grep -q '^SHADOW' <<<"$out"; echo $?)"
rm "$h/.wezterm.lua"
out=$(HOME=$h PATH=$test_path WEZTERM_CONFIG_FILE=/elsewhere.lua "$boot" --status 2>&1)
check "a foreign WEZTERM_CONFIG_FILE is a SHADOW" "$(grep -q '^SHADOW   WEZTERM_CONFIG_FILE=/elsewhere.lua' <<<"$out"; echo $?)"
out=$(HOME=$h PATH=$test_path WEZTERM_CONFIG_FILE=$cfg "$boot" --status 2>&1); rc=$?
check "WEZTERM_CONFIG_FILE at the linked file is fine" "$(! grep -q '^SHADOW' <<<"$out" && [[ $rc -eq 0 ]]; echo $?)"

# 5. Uncommitted edits are reported but do not fail the status: editing live config is normal.
echo '-- edit' >>"$copy/wezterm/wezterm.lua"
status "$h"
check "an uncommitted edit is DIRTY" "$(grep -q "^DIRTY    1 uncommitted path(s) in $copy" <<<"$out"; echo $?)"
check "DIRTY alone exits 0" "$rc"

# 6. A dry run makes no links, so it does not report them missing.
h2=$(mktemp -d "$tmp/h.XXXX")
out=$(run "$h2" --no-sync --dry-run)
check "a dry run prints no MISSING" "$(! grep -q '^MISSING' <<<"$out"; echo $?)"

# 7. The global memory file loads in every session, so status warns once it passes its cap.
# The home file is a link, so the filler lands in the repo copy; restore it after.
check "the shipped AGENTS.md is under its cap" "$(run "$h" --status | grep -q '^LONG'; [[ $? -ne 0 ]]; echo $?)"
cp "$copy/agents/AGENTS.md" "$tmp/AGENTS.orig"
for i in $(seq 1 120); do echo "- filler $i"; done >>"$h/AGENTS.md"
status "$h"
cp "$tmp/AGENTS.orig" "$copy/agents/AGENTS.md"
check "an AGENTS.md over 100 lines is LONG" "$(grep -qE "^LONG     $copy/agents/AGENTS.md has [0-9]+ lines \(cap 100\)" <<<"$out"; echo $?)"
check "LONG alone exits 0" "$rc"

# 8. Component checks: each prints one line, and its drift fails the status.
status "$h"
check "a healthy home reports the OMP pin ok" "$(grep -q '^ok       omp$' <<<"$out"; echo $?)"
check "a healthy home reports the agent harnesses ok" "$(grep -q '^ok       agent harnesses$' <<<"$out"; echo $?)"
check "apps that are not installed are skipped" "$(grep -q '^skip     iterm2 (not installed)$' <<<"$out"; echo $?)"
printf '#!/bin/sh\necho "omp/18.14.0"\n' >"$tmp/omp-new"; chmod +x "$tmp/omp-new"
out=$(HOME=$h PATH=$test_path env -u WEZTERM_CONFIG_FILE bash -c 'cp "$1" "$HOME/.local/bin/omp"; "$2" --status' _ "$tmp/omp-new" "$boot" 2>&1); rc=$?
check "a drifted OMP pin is DRIFT" "$(grep -q '^DRIFT    omp' <<<"$out" && grep -q 'omp/18.14.0, want omp/18.12.2' <<<"$out"; echo $?)"
check "a drifted OMP pin exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
python3 - "$h/.claude/settings.json" <<'PY2'
import json, sys
d = json.load(open(sys.argv[1])); d["permissions"]["deny"] = []
json.dump(d, open(sys.argv[1], "w"))
PY2
status "$h"
check "a removed secret-store deny is reported under the harness line" "$(grep -q '^DRIFT    agent harnesses' <<<"$out" && grep -q 'MISSING  claude.deny' <<<"$out"; echo $?)"
check "harness drift exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
run "$h" --no-sync >/dev/null
status "$h"
check "a full run restores the harness keys" "$(grep -q '^ok       agent harnesses$' <<<"$out" && [[ $rc -eq 0 ]]; echo $?)"

echo "STATUS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
