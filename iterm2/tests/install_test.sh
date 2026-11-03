#!/usr/bin/env bash
# Tests iterm2/install.sh against a throwaway $HOME. Never writes real iTerm2 prefs.
set -u
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
script=$repo/iterm2/install.sh
pass=0
failures=()
check() {
  if [[ $2 -eq 0 ]]; then pass=$((pass + 1)); else failures+=("$1"); fi
}

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export HOME=$tmp/home STAMP=test ITERM2_SKIP_DEFAULTS=1
mkdir -p "$HOME"
# Record AppleScript instead of sending it, so no test can drive the real iTerm2.
export ITERM2_OSASCRIPT=$tmp/osascript
printf '#!/bin/sh\nprintf "%%s\\n" "$*" >> "%s"\n' "$tmp/osascript.log" >"$ITERM2_OSASCRIPT"
chmod +x "$ITERM2_OSASCRIPT"
launches() { [[ -f $tmp/osascript.log ]] && grep -c "launch API script named" "$tmp/osascript.log" || echo 0; }
# A fake ps lists the iTerm2 app, so the launch checks pass whether or not the real app is open.
export ITERM2_PS=$tmp/ps
printf '#!/bin/sh\necho /Applications/iTerm.app/Contents/MacOS/iTerm2\n' >"$ITERM2_PS"
chmod +x "$ITERM2_PS"
support="$HOME/Library/Application Support/iTerm2"
profile="$support/DynamicProfiles/bootstrap.json"
daemon="$support/Scripts/AutoLaunch/bootstrap.py"
snapshot="$HOME/Library/Application Support/bootstrap/iterm2"
backups="$support/bootstrap-backups"

out=$(DRY=0 "$script" --dry-run)
check "dry-run mentions DynamicProfiles" "$(grep -q DynamicProfiles <<<"$out"; echo $?)"
check "dry-run mentions dimming" "$(grep -q DimInactiveSplitPanes <<<"$out"; echo $?)"
check "dry-run dims whole panes, not only text" "$(grep -q 'DimOnlyText -bool false' <<<"$out"; echo $?)"
check "dry-run dims background windows" "$(grep -q 'DimBackgroundWindows -bool true' <<<"$out"; echo $?)"
check "dry-run mentions GPU renderer" "$(grep -q 'UseMetal -bool true' <<<"$out"; echo $?)"
check "dry-run sets the default profile" "$(grep -q 'Default Bookmark Guid' <<<"$out"; echo $?)"
check "dry-run drops the harsh 0.38 dimming" "$(! grep -q '0\.38' <<<"$out"; echo $?)"
check "dry-run writes nothing" "$([[ ! -e $HOME/Library ]]; echo $?)"

out=$("$script" --check 2>&1); status=$?
check "check fails before install" "$([[ $status -ne 0 ]]; echo $?)"
check "check writes nothing" "$([[ ! -e $HOME/Library ]]; echo $?)"

# A previous install linked AutoLaunch into the checkout; that link dangles on a branch switch.
mkdir -p "$(dirname "$daemon")" "$(dirname "$profile")"
ln -s "$repo/iterm2/agent.py" "$daemon"
echo '{"Profiles": []}' >"$profile"

out=$(bash "$script")
check "profile is valid JSON" "$(python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$profile"; echo $?)"
check "profile name is bootstrap" "$(python3 -c 'import json,sys; d=json.load(open(sys.argv[1])); assert d["Profiles"][0]["Name"]=="bootstrap"' "$profile"; echo $?)"
check "Cmd+Shift+A invokes jump" "$(python3 -c 'import json,sys
d=json.load(open(sys.argv[1]))
keys=d["Profiles"][0]["Keyboard Map"]
assert keys.get("0x41-0x120000")=={"Action":60,"Text":"bootstrap_jump_agent()"}
' "$profile"; echo $?)"
check "replaced profile is backed up outside DynamicProfiles" "$(grep -q '"Profiles": \[\]' "$backups/bootstrap.json.test"; echo $?)"
check "DynamicProfiles holds only the profile" "$([[ $(ls -A "$support/DynamicProfiles") == bootstrap.json ]]; echo $?)"

check "AutoLaunch is a regular file, not a link" "$([[ -f $daemon && ! -L $daemon ]]; echo $?)"
check "AutoLaunch holds only the shim" "$([[ $(ls -A "$support/Scripts/AutoLaunch") == bootstrap.py ]]; echo $?)"
check "shim runs the snapshot" "$(grep -qF "$snapshot/agent.py" "$daemon"; echo $?)"
same=0
for src in "$repo/iterm2/agent.py" "$repo"/iterm2/lib/*.py; do
  cmp -s "$src" "$snapshot/${src#"$repo/iterm2/"}" || same=1
done
check "snapshot matches the repo" "$same"
check "shim starts without the iTerm2 API" "$(cd "$tmp" && python3 -I "$daemon"; echo $?)"
check "missing runtime is reported" "$(grep -q 'Install Python Runtime' <<<"$out"; echo $?)"

sums() { shasum "$profile" "$daemon" "$snapshot/agent.py" "$snapshot/lib/agent.py" "$snapshot/lib/iterm_profile.py"; }
before=$(sums)
out=$(bash "$script")
check "second run is idempotent" "$([[ $(sums) == "$before" ]]; echo $?)"
check "second run reports no writes" "$(! grep -Eq '^(write|backup)' <<<"$out"; echo $?)"

out=$("$script" --check 2>&1); status=$?
check "check passes after install" "$status"
check "check warns about the runtime" "$(grep -q '^WARN.*runtime' <<<"$out"; echo $?)"

check "no runtime, no daemon launch" "$([[ $(launches) == 0 ]]; echo $?)"

# iTerm2 3.7 keeps a uv-managed runtime and runs scripts through ~/.config/iterm2/AppSupport.
mkdir -p "$support/uv/venvs/3.12/bin"
# `true` lists no processes: iTerm2 is closed, so AutoLaunch starts the daemon later.
out=$(ITERM2_PS=true bash "$script")
check "with iTerm2 closed, the daemon is not launched" "$(grep -q 'daemon starts with iTerm2' <<<"$out" && [[ $(launches) == 0 ]]; echo $?)"
out=$(bash "$script")
check "uv runtime is not reported missing" "$(! grep -q 'Install Python Runtime' <<<"$out"; echo $?)"
check "a stopped daemon is started without a click" "$(grep -qF "launch API script named \"$daemon\"" "$tmp/osascript.log"; echo $?)"
mkdir -p "$HOME/.config/iterm2" && ln -s "$support" "$HOME/.config/iterm2/AppSupport"
# Started outside this shell's job table so its expected kill prints no job notice.
fake_daemon=$(python3 -I -c 'import time; time.sleep(30)' "$HOME/.config/iterm2/AppSupport/Scripts/AutoLaunch/bootstrap.py" >/dev/null 2>&1 & echo $!)
out=$("$script" --check 2>&1)
check "check sees a daemon started through the AppSupport link" "$(grep -q '^ok.*daemon running' <<<"$out"; echo $?)"
check "check sees the uv runtime" "$(grep -q '^ok.*Python runtime' <<<"$out"; echo $?)"
before=$(launches)
bash "$script" >/dev/null
check "an up-to-date running daemon is left alone" "$([[ $(launches) == "$before" ]] && kill -0 "$fake_daemon"; echo $?)"
echo "# old" >>"$snapshot/agent.py"
out=$(bash "$script" 2>&1)
sleep 0.2
check "an updated daemon replaces the running one" "$(! kill -0 "$fake_daemon" 2>/dev/null; echo $?)"
check "and the new one is launched" "$([[ $(launches) -gt $before ]]; echo $?)"
kill "$fake_daemon" 2>/dev/null || true
rm -rf "$support/uv"

mkdir -p "$support/iterm2env-3.10.4"
out=$(bash "$script")
check "present runtime is not reported" "$(! grep -q 'Install Python Runtime' <<<"$out"; echo $?)"

echo "# drift" >>"$snapshot/agent.py"
out=$("$script" --check 2>&1); status=$?
check "check fails on snapshot drift" "$([[ $status -ne 0 ]]; echo $?)"
check "check does not repair drift" "$(grep -q '^# drift' "$snapshot/agent.py"; echo $?)"

echo "ITERM2 INSTALL TEST: $pass passed, ${#failures[@]} failed"
for f in ${failures[@]+"${failures[@]}"}; do echo "  FAIL $f"; done
[[ ${#failures[@]} -eq 0 ]]
