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
. "$here/lib/fixture.sh"
fixture_init
fixture_copy_repo
fixture_stub_sync
boot=$copy/bootstrap.sh
# The expected link count comes from BASE_LINKS itself, so adding a link does not break the test.
n=$(awk '/^BASE_LINKS=\(/,/^\)/' "$copy/lib/links.sh" | grep -c '^  [^#]')
# WEZTERM_CONFIG_FILE is unset because these tests usually run inside WezTerm, which sets it.
seed_home() {
  mkdir -p "$1/.local/bin"
  cp "$tmp/bin/omp" "$1/.local/bin/omp"
  mkdir -p "$1/.omp/agent"
}
test_path=$tmp/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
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
pinned=$(sed -n 's/^WEZTERM_KNOWN_GOOD=//p' "$copy/lib/status.sh")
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
check "a healthy home reports OMP ok" "$(grep -q '^ok       omp$' <<<"$out"; echo $?)"
check "a healthy home reports the agent harnesses ok" "$(grep -q '^ok       agent harnesses$' <<<"$out"; echo $?)"
check "apps that are not installed are skipped" "$(grep -q '^skip     iterm2 (not installed)$' <<<"$out"; echo $?)"
printf '#!/bin/sh\necho "omp/99.0.0"\n' >"$tmp/omp-new"; chmod +x "$tmp/omp-new"
out=$(HOME=$h PATH=$test_path env -u WEZTERM_CONFIG_FILE bash -c 'cp "$1" "$HOME/.local/bin/omp"; "$2" --status' _ "$tmp/omp-new" "$boot" 2>&1)
check "a newer OMP is still ok" "$(grep -q '^ok       omp$' <<<"$out"; echo $?)"
printf '#!/bin/sh\nexit 127\n' >"$tmp/omp-broken"; chmod +x "$tmp/omp-broken"
out=$(HOME=$h PATH=$test_path env -u WEZTERM_CONFIG_FILE bash -c 'cp "$1" "$HOME/.local/bin/omp"; "$2" --status' _ "$tmp/omp-broken" "$boot" 2>&1); rc=$?
check "an OMP that does not run is DRIFT" "$(grep -q '^DRIFT    omp ' <<<"$out" && grep -q 'omp is missing' <<<"$out"; echo $?)"
check "a missing OMP exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
cp "$tmp/bin/omp" "$h/.local/bin/omp"
status "$h"
check "a guard that blocks is ok" "$(grep -q '^ok       cc-safety-net$' <<<"$out"; echo $?)"
# ~/.local/bin wins over the fixture's working stub, as the npm --prefix install would.
printf '#!/bin/sh\nexit 127\n' >"$h/.local/bin/cc-safety-net"; chmod +x "$h/.local/bin/cc-safety-net"
status "$h"
rm "$h/.local/bin/cc-safety-net"
check "a guard that does not run is DRIFT" "$(grep -q '^DRIFT    cc-safety-net ' <<<"$out" && grep -q 'does not block' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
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

# 9. Each slice of base_status runs alone: silent and 0 when healthy, problem lines and 1 on drift.
slice() { # slice <home> <function>: sets out and rc from one status function
  out=$(HOME=$1 REPO=$copy env -u WEZTERM_CONFIG_FILE bash -c '. "$REPO/lib/common.sh"; . "$REPO/lib/links.sh"; . "$REPO/lib/status.sh"; "$1"' _ "$2" 2>&1); rc=$?
}
h3=$(new_home)
for fn in base_links_status wezterm_shadow_status agents_md_length_status; do
  slice "$h3" "$fn"
  check "$fn: healthy home prints nothing and exits 0" "$([[ -z $out && $rc -eq 0 ]]; echo $?)"
done
rm "$h3/.zshrc"
slice "$h3" base_links_status
check "base_links_status: a missing link is a MISSING line and exits 1" "$(grep -q "^MISSING  $h3/.zshrc" <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
echo 'return {}' >"$h3/.wezterm.lua"
slice "$h3" wezterm_shadow_status
check "wezterm_shadow_status: a home .wezterm.lua is a SHADOW and exits 1" "$(grep -q "^SHADOW   $h3/.wezterm.lua" <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
for i in $(seq 1 120); do echo "- filler $i"; done >>"$copy/agents/AGENTS.md"
slice "$h3" agents_md_length_status
cp "$tmp/AGENTS.orig" "$copy/agents/AGENTS.md"
check "agents_md_length_status: an over-cap file is LONG and exits 1" "$(grep -q '^LONG     ' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"

# 10. lib/check.sh is dt's argv face of the same checks: same exit status, same problem lines.
chk=$copy/lib/check.sh
cx() { # cx <home> <name...>: sets out and rc from one check.sh run on a throwaway home
  local h=$1
  shift
  out=$(HOME=$h PATH=$test_path env -u WEZTERM_CONFIG_FILE "$chk" "$@" 2>&1); rc=$?
}
h4=$(new_home)
cx "$h4" base-links
check "check.sh base-links: a clean home prints nothing and exits 0" "$([[ -z $out && $rc -eq 0 ]]; echo $?)"
rm "$h4/.zshrc"
rm "$h4/.config/wezterm/wezterm.lua"; echo 'return {}' >"$h4/.config/wezterm/wezterm.lua"
rm "$h4/.config/starship.toml"; ln -s /nowhere/starship.toml "$h4/.config/starship.toml"
mv "$copy/nvim" "$tmp/nvim.aside"
cx "$h4" base-links
old=$(HOME=$h4 PATH=$test_path env -u WEZTERM_CONFIG_FILE "$boot" --status 2>&1 | grep -E '^(BROKEN|WRONG|REPLACED|MISSING) ')
mv "$tmp/nvim.aside" "$copy/nvim"
check "check.sh base-links matches base_status" "$([[ $rc -eq 1 && -n $old && $out == "$old" ]]; echo $?)"
check "check.sh base-links: one BROKEN, WRONG, REPLACED and MISSING line each" \
  "$([[ $(grep -c '^BROKEN ' <<<"$out") -eq 1 && $(grep -c '^WRONG ' <<<"$out") -eq 1 && $(grep -c '^REPLACED ' <<<"$out") -eq 1 && $(grep -c '^MISSING ' <<<"$out") -eq 1 ]]; echo $?)"

cx "$h4" wezterm-shadow
check "check.sh wezterm-shadow: clean exits 0" "$([[ -z $out && $rc -eq 0 ]]; echo $?)"
echo 'return {}' >"$h4/.wezterm.lua"
cx "$h4" wezterm-shadow
check "check.sh wezterm-shadow: a home .wezterm.lua is a SHADOW" "$(grep -q "^SHADOW   $h4/.wezterm.lua" <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
rm "$h4/.wezterm.lua"
out=$(HOME=$h4 PATH=$test_path WEZTERM_CONFIG_FILE=/elsewhere.lua "$chk" wezterm-shadow 2>&1); rc=$?
check "check.sh wezterm-shadow: a foreign WEZTERM_CONFIG_FILE is a SHADOW" "$(grep -q '^SHADOW   WEZTERM_CONFIG_FILE=/elsewhere.lua' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"

if [[ -d /opt/homebrew/opt/gh/bin || -d /usr/local/opt/gh/bin ]]; then
  cx "$h4" brew-shadow
  check "check.sh brew-shadow: nothing shadowed exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
  printf '#!/bin/sh\nexit 0\n' >"$tmp/bin/gh"
  chmod +x "$tmp/bin/gh"
  cx "$h4" brew-shadow
  rm "$tmp/bin/gh"
  check "check.sh brew-shadow: a shadowing gh exits 1 with a SHADOW line" "$(grep -q '^SHADOW   gh ' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
else
  echo "SKIP: check.sh brew-shadow requires Homebrew gh"
fi

# Drift per name, each seeded the way the old function was tested above.
out=$(WEZTERM_APP=$tmp/bin/wez-other HOME=$h4 PATH=$test_path "$chk" wezterm-build 2>&1); rc=$?
check "check.sh wezterm-build: another build is BUILD and exits 1" "$(grep -q '^BUILD    WezTerm is 20990101' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
out=$(WEZTERM_APP=$tmp/bin/wez-pinned HOME=$h4 PATH=$test_path "$chk" wezterm-build 2>&1); rc=$?
check "check.sh wezterm-build: the pinned build exits 0" "$([[ -z $out && $rc -eq 0 ]]; echo $?)"
cx "$h4" omp
check "check.sh omp: a working omp exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
cp "$tmp/omp-broken" "$h4/.local/bin/omp"
cx "$h4" omp
check "check.sh omp: a broken omp is DRIFT and exits 1" "$(grep -q '^DRIFT    omp is missing' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
cx "$h4" guard
check "check.sh guard: a guard that blocks exits 0" "$([[ -z $out && $rc -eq 0 ]]; echo $?)"
printf '#!/bin/sh\nexit 127\n' >"$h4/.local/bin/cc-safety-net"; chmod +x "$h4/.local/bin/cc-safety-net"
cx "$h4" guard
rm "$h4/.local/bin/cc-safety-net"
# The hint names the installers, never the script that happened to run the check.
check "check.sh guard: a broken guard is DRIFT, names the installers and exits 1" \
  "$([[ $out == 'DRIFT    cc-safety-net is missing or does not block (rerun bootstrap.sh, or bootstrap-wsl.sh in WSL)' && $rc -eq 1 ]]; echo $?)"
stub defaults 'echo 0'
cx "$h4" defaults
check "check.sh defaults: all keys false exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
stub defaults 'echo 1'
cx "$h4" defaults
rm "$tmp/bin/defaults"
check "check.sh defaults: a key that is not false is DRIFT and exits 1" "$(grep -q '^DRIFT    defaults -g ' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
export_packs=$tmp/packs.d
mkdir -p "$export_packs"
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_PACKS_DIR=$export_packs "$chk" packs 2>&1); rc=$?
check "check.sh packs: no packs exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
ln -s "$tmp/no-such-pack" "$export_packs/50-gone"
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_PACKS_DIR=$export_packs "$chk" packs 2>&1); rc=$?
check "check.sh packs: a pack folder that is gone is MISSING and exits 1" "$(grep -q 'MISSING' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
export_vaults=$tmp/vaults.d
mkdir -p "$export_vaults"
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_VAULTS_DIR=$export_vaults "$chk" vaults 2>&1); rc=$?
check "check.sh vaults: no vaults exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
ln -s "$tmp/no-such-vault" "$export_vaults/gone"
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_VAULTS_DIR=$export_vaults "$chk" vaults 2>&1); rc=$?
check "check.sh vaults: a vault folder that is gone is MISSING and exits 1" "$(grep -q 'MISSING' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
mkdir -p "$tmp/vault-src/.obsidian"
rm "$export_vaults/gone"; ln -s "$tmp/vault-src" "$export_vaults/src"
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_VAULTS_DIR=$export_vaults "$chk" vaults 2>&1); rc=$?
check "check.sh vaults: shared files that are absent count as missing=N and exit 1" "$(grep -q 'missing=[1-9]' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"
cx "$h4" agents-md-length
check "check.sh agents-md-length: under the cap exits 0" "$([[ -z $out && $rc -eq 0 ]]; echo $?)"
for i in $(seq 1 120); do echo "- filler $i"; done >>"$copy/agents/AGENTS.md"
cx "$h4" agents-md-length
cp "$tmp/AGENTS.orig" "$copy/agents/AGENTS.md"
check "check.sh agents-md-length: an over-cap file is LONG and exits 1" "$(grep -q '^LONG     ' <<<"$out" && [[ $rc -eq 1 ]]; echo $?)"

# Predicates: app honors BOOTSTRAP_APPS_DIR, login-home is false in a throwaway home.
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_APPS_DIR=$tmp/apps "$chk" app iTerm.app 2>&1); rc=$?
check "check.sh app: an absent bundle exits 1" "$([[ $rc -eq 1 ]]; echo $?)"
mkdir -p "$tmp/apps/iTerm.app"
out=$(HOME=$h4 PATH=$test_path BOOTSTRAP_APPS_DIR=$tmp/apps "$chk" app iTerm.app 2>&1); rc=$?
rmdir "$tmp/apps/iTerm.app"
check "check.sh app: a present bundle exits 0" "$([[ $rc -eq 0 ]]; echo $?)"
cx "$h4" app
check "check.sh app: no bundle name is a usage error" "$([[ $rc -eq 2 ]]; echo $?)"
cx "$h4" login-home
check "check.sh login-home: a throwaway home is not the login home" "$([[ $rc -eq 1 ]]; echo $?)"

# Unknown or missing name: usage on stderr, exit 2.
cx "$h4" no-such-check
check "check.sh unknown name exits 2 with a usage line" "$(grep -q '^usage: ' <<<"$out" && [[ $rc -eq 2 ]]; echo $?)"
cx "$h4"
check "check.sh with no name exits 2" "$([[ $rc -eq 2 ]]; echo $?)"
# It only sources and dispatches: no status function of its own.
check "check.sh defines no *_status body" "$([[ $(grep -c '_status()' "$chk") -eq 0 ]]; echo $?)"

echo "STATUS TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL: $f"; done
[[ ${#failures[@]} -eq 0 ]]
