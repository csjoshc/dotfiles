#!/usr/bin/env bash
# Check dt's shared status primitives against disposable homes and command fixtures.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(dirname "$here")
pass=0
failures=()
check() { if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi; }
. "$here/lib/fixture.sh"
fixture_init
fixture_copy_repo
fixture_stub_sync
test_path=$tmp/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin
new_home() {
  local h
  h=$(mktemp -d "$tmp/h.XXXX")
  mkdir -p "$h/.local/bin" "$h/.omp/agent"
  cp "$tmp/bin/omp" "$h/.local/bin/omp"
  HOME=$h REPO=$copy PATH=$test_path bash -c '
    DRY=0 STAMP=test
    . "$REPO/lib/common.sh"
    . "$REPO/lib/links.sh"
    for ((i=0; i<${#BASE_LINKS[@]}; i+=2)); do
      link_to "$(abs_src "${BASE_LINKS[i]}")" "${BASE_LINKS[i+1]}" backup
    done
    guard_rules_sync' >/dev/null
  echo "$h"
}
cp "$copy/agents/AGENTS.md" "$tmp/AGENTS.orig"
printf '#!/bin/sh\necho "wezterm 20990101-000000-deadbeef"\n' >"$tmp/bin/wez-other"
pinned=$(sed -n 's/^WEZTERM_KNOWN_GOOD=//p' "$copy/lib/status.sh")
printf '#!/bin/sh\necho "wezterm %s"\n' "$pinned" >"$tmp/bin/wez-pinned"
printf '#!/bin/sh\nexit 127\n' >"$tmp/omp-broken"
chmod +x "$tmp/bin/wez-other" "$tmp/bin/wez-pinned" "$tmp/omp-broken"

# Each command returns a status and keeps the problem details for dt to render.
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
mv "$tmp/nvim.aside" "$copy/nvim"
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
